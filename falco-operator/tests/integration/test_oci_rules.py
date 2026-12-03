#!/usr/bin/env python3

# Copyright 2025 Canonical Ltd.
# See LICENSE file for licensing details.

"""Integration tests for fetching Falco rules from an authenticated OCI registry."""

import logging
import shlex
import time
import uuid
from pathlib import Path

import jubilant

from .helpers import (
    RULE_UPDATE_TIMEOUT,
    RULES_FILE_NAME,
    RULES_V1_MARKER,
    RULES_V2_MARKER,
    Deployment,
    OciRegistry,
    _installed_rule_files,
    _rules_dir,
    _wait_for_rule,
)

logger = logging.getLogger(__name__)


def _wait_for_rule_event(juju: jubilant.Juju, unit: str, marker: str) -> None:
    """Verify the installed rule captures a process, not just that Falco started."""
    deadline = time.monotonic() + juju.wait_timeout
    last_output = ""
    while time.monotonic() < deadline:
        try:
            result = juju.exec(
                "/usr/bin/true; journalctl -u falco --since '1 minute ago' --no-pager -o cat "
                f"--grep={shlex.quote(marker)} || true",
                unit=unit,
            )
        except (jubilant.CLIError, jubilant.TaskError) as error:
            last_output = str(error)
        else:
            if marker in result.stdout:
                return
            last_output = result.stdout
        time.sleep(10)

    raise AssertionError(
        f"Rule marker {marker!r} was not observed on {unit} within "
        f"{juju.wait_timeout} seconds. Last falco journal output:\n{last_output}"
    )


def test_wrong_credentials_are_rejected(
    deployment: Deployment,
    juju: jubilant.Juju,
    registry: OciRegistry,
    v1_rules: Path,
) -> None:
    """Invalid registry credentials block the charm and install no rules."""
    rules_dir = _rules_dir(juju, deployment.unit)
    secret = juju.add_secret(
        f"falco-oci-rules-wrong-{uuid.uuid4().hex[:8]}",
        {
            "username": registry.username,
            "password": f"wrong-{registry.password}",
            "oci-ref": registry.oci_ref,
        },
        info="OCI rules integration test - incorrect credentials",
    )
    juju.grant_secret(secret, deployment.falco_app)
    juju.config(deployment.falco_app, {"custom-rules-secret": str(secret)})
    status = juju.wait(
        lambda status: jubilant.all_blocked(status, deployment.falco_app),
        timeout=juju.wait_timeout,
        error=jubilant.any_error,
    )
    blocked_units = status.get_units(deployment.falco_app)
    assert blocked_units, "No Falco units found after configuring the wrong secret"
    for blocked_unit in blocked_units.values():
        assert blocked_unit.workload_status.message == "Failed to fetch OCI rules"
    assert not _installed_rule_files(juju, deployment.unit, rules_dir), (
        "Rules were installed despite the registry rejecting the credentials"
    )


def test_valid_credentials_install_rules(
    deployment: Deployment,
    juju: jubilant.Juju,
    v1_installed: Path,
) -> None:
    """Valid credentials install the rules and return the charm to active."""
    rules_dir = _rules_dir(juju, deployment.unit)
    status = juju.wait(
        lambda status: jubilant.all_active(status, deployment.principal_app, deployment.falco_app),
        timeout=juju.wait_timeout,
        error=jubilant.any_error,
    )
    assert status.apps[deployment.falco_app].app_status.current == "active"
    v1_content = _wait_for_rule(
        juju, deployment.unit, rules_dir, RULES_V1_MARKER, timeout=juju.wait_timeout
    )
    assert RULES_V1_MARKER in v1_content
    assert (
        juju.exec("systemctl is-active falcoctl-rules-follow", unit=deployment.unit).stdout.strip()
        == "active"
    )
    _wait_for_rule_event(juju, deployment.unit, RULES_V1_MARKER)


def test_artifact_updates_are_followed(
    deployment: Deployment,
    juju: jubilant.Juju,
    v2_rules: Path,
) -> None:
    """A new artifact is followed without changing charm configuration."""
    rules_dir = _rules_dir(juju, deployment.unit)
    v2_content = _wait_for_rule(
        juju, deployment.unit, rules_dir, RULES_V2_MARKER, timeout=RULE_UPDATE_TIMEOUT
    )
    assert RULES_V1_MARKER not in v2_content
    assert (
        juju.exec("systemctl is-active falcoctl-rules-follow", unit=deployment.unit).stdout.strip()
        == "active"
    )
    _wait_for_rule_event(juju, deployment.unit, RULES_V2_MARKER)


def test_recovers_after_network_outage(
    deployment: Deployment,
    juju: jubilant.Juju,
    registry: OciRegistry,
    v2_rules: Path,
    correct_secret,
) -> None:
    """A network outage blocks the charm, and update-status recovers it."""
    juju.model_config({"update-status-hook-interval": "1m"})
    rules_dir = _rules_dir(juju, deployment.unit)
    rule_file = Path(rules_dir) / RULES_FILE_NAME
    juju.exec(
        f"iptables -A OUTPUT -d {registry.host} -p tcp --dport {registry.port} -j DROP",
        unit=deployment.unit,
    )
    try:
        juju.exec(f"rm -f {shlex.quote(str(rule_file))}", unit=deployment.unit)
        status = juju.wait(
            lambda status: (
                status.get_units(deployment.falco_app)[deployment.unit].workload_status.current
                == "blocked"
            ),
            timeout=juju.wait_timeout,
            error=jubilant.any_error,
        )
        blocked_unit = status.get_units(deployment.falco_app)[deployment.unit]
        assert blocked_unit.workload_status.message == "Failed to fetch OCI rules"
        assert not _installed_rule_files(juju, deployment.unit, rules_dir), (
            "Rules were installed while the registry was unreachable"
        )
    finally:
        juju.exec(
            f"iptables -D OUTPUT -d {registry.host} -p tcp --dport {registry.port} -j DROP",
            unit=deployment.unit,
        )

    juju.wait(
        lambda status: jubilant.all_active(status, deployment.principal_app, deployment.falco_app),
        timeout=juju.wait_timeout,
        error=jubilant.any_error,
    )
    recovered_content = _wait_for_rule(
        juju, deployment.unit, rules_dir, RULES_V2_MARKER, timeout=juju.wait_timeout
    )
    assert RULES_V2_MARKER in recovered_content
    assert (
        juju.exec("systemctl is-active falcoctl-rules-follow", unit=deployment.unit).stdout.strip()
        == "active"
    )
