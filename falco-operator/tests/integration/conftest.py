# Copyright 2025 Canonical Ltd.
# See LICENSE file for licensing details.

"""Fixtures for charm integration tests."""

import logging
import shutil
import tempfile
import typing
import uuid
from collections.abc import Generator
from pathlib import Path

import jubilant
import pytest

from .helpers import (
    FALCO_APP,
    PRINCIPAL_APP,
    PRINCIPAL_APP_CONSTRAINTS,
    PRINCIPAL_APP_UNITS,
    RULES_FILE_NAME,
    RULES_REFRESH_INTERVAL,
    RULES_V1_MARKER,
    RULES_V2_MARKER,
    Deployment,
    OciRegistry,
    _extract_falcoctl,
    _free_port,
    _gateway,
    _install_ca,
    _rules_dir,
    _wait_for_rule,
    _write_rules_file,
)

logger = logging.getLogger(__name__)


@pytest.fixture(scope="session", name="base")
def base_fixture(request: pytest.FixtureRequest) -> str:
    """Return the workload base, requiring an explicit choice for reused models."""
    selected = request.config.getoption("--base")
    if selected:
        return selected
    if request.config.getoption("--use-existing") or request.config.getoption("--model"):
        raise pytest.UsageError("Select --base when reusing an existing model")
    return "ubuntu@24.04"


@pytest.fixture(scope="module", name="charm")
def charm_fixture(charm_paths, base: str):
    """Get the falco charm path from built artifacts."""
    paths = charm_paths["falco"]
    return paths.path if paths.bases == [None] else paths[base]


@pytest.fixture(scope="session", name="juju")
def juju_fixture(request: pytest.FixtureRequest) -> Generator[jubilant.Juju, None, None]:
    """Pytest fixture that wraps :meth:`jubilant.with_model`."""

    def show_debug_log(juju: jubilant.Juju):
        """Show debug log.

        Args:
            juju: the Juju object.
        """
        if request.session.testsfailed:
            log = juju.debug_log(limit=1000)
            print(log, end="")

    use_existing = request.config.getoption("--use-existing", default=False)
    if use_existing:
        juju = jubilant.Juju()
        yield juju
        show_debug_log(juju)
        return

    model = request.config.getoption("--model")
    if model:
        juju = jubilant.Juju(model=model)
        juju.wait_timeout = 10 * 60
        yield juju
        show_debug_log(juju)
        return

    keep_models = typing.cast(bool, request.config.getoption("--keep-models"))
    with jubilant.temp_model(keep=keep_models) as juju:
        juju.wait_timeout = 10 * 60
        yield juju
        show_debug_log(juju)
        return


def _falco_service_diagnostics(juju: jubilant.Juju, unit_names: list[str]) -> str:
    """Collect Falco service state and journal output from each unit."""
    diagnostics = []
    commands = (
        "uname -a",
        "free -h",
        "systemctl is-active falco || true",
        "systemctl show falco -p ActiveState -p SubState -p Result -p ExecMainStatus || true",
        "systemctl status falco --no-pager -l | head -40 || true",
        "journalctl -u falco --no-pager -n 80 -o cat || true",
    )
    for unit_name in unit_names:
        for command in commands:
            try:
                output = juju.exec(command, unit=unit_name).stdout
            except (jubilant.CLIError, jubilant.TaskError) as error:
                output = f"<failed: {error}>"
            diagnostics.append(f"--- {unit_name}: {command} ---\n{output}")
    return "\n".join(diagnostics)


def _wait_for_falco_service(juju: jubilant.Juju, unit_names: list[str]) -> None:
    """Wait for the Falco systemd service to be active on every unit."""

    def falco_service_active(_: jubilant.Status) -> bool:
        for unit_name in unit_names:
            try:
                result = juju.exec("systemctl is-active falco || true", unit=unit_name)
            except (jubilant.CLIError, jubilant.TaskError):
                return False
            if result.stdout.strip() != "active":
                return False
        return True

    logger.info("Waiting for the Falco service to become active on all units")
    try:
        juju.wait(falco_service_active, timeout=juju.wait_timeout, error=jubilant.any_error)
    except TimeoutError as exc:
        diagnostics = _falco_service_diagnostics(juju, unit_names)
        raise RuntimeError(f"Falco service did not become active:\n{diagnostics}") from exc


@pytest.fixture(scope="module", name="deployment")
def deployment_fixture(
    juju: jubilant.Juju,
    charm: str,
    base: str,
) -> Deployment:
    """Deploy the shared test topology used by the integration tests."""
    principal_app = PRINCIPAL_APP
    falco_app = FALCO_APP
    current = juju.status()
    if principal_app not in current.apps:
        logger.info("Deploying %s with constraints: %s", principal_app, PRINCIPAL_APP_CONSTRAINTS)
        juju.deploy(
            "ubuntu",
            app=principal_app,
            num_units=PRINCIPAL_APP_UNITS,
            base=base,
            channel="latest/edge" if base == "ubuntu@26.04" else "latest/stable",
            constraints=PRINCIPAL_APP_CONSTRAINTS,
        )

    if falco_app not in current.apps:
        logger.info("Deploying %s", falco_app)
        juju.deploy(charm, app=falco_app, base=base)

    logger.info("Integrating %s with %s", principal_app, falco_app)
    try:
        # Juju 4 does not reliably prefer explicit endpoints over the implicit
        # juju-info endpoint, so name both sides of the subordinate relation.
        juju.integrate(f"{principal_app}:juju-info", f"{falco_app}:general-info")
    except jubilant.CLIError as exc:
        if "already" not in str(exc).lower():
            raise

    status = juju.wait(
        lambda status: jubilant.all_active(status, principal_app, falco_app),
        timeout=juju.wait_timeout,
        error=jubilant.any_error,
    )
    units = status.get_units(falco_app)
    if not units:
        raise RuntimeError(f"No {falco_app} units found after deployment")
    unit_names = list(units)

    _wait_for_falco_service(juju, unit_names)

    return Deployment(
        principal_app=principal_app,
        falco_app=falco_app,
        units=unit_names,
        gateway=_gateway(juju, unit_names[0]),
    )


@pytest.fixture(scope="module", name="registry")
def registry_fixture(
    juju: jubilant.Juju,
    deployment: Deployment,
    charm: str,
) -> Generator[OciRegistry, None, None]:
    """Start an authenticated registry and extract falcoctl for pushing rules."""
    if shutil.which("docker") is None:
        pytest.skip("Docker is required for the OCI registry integration test")
    root = Path(tempfile.mkdtemp(prefix="falco-oci-registry-", dir=Path.home()))
    registry = OciRegistry(
        root=root,
        host=deployment.gateway,
        port=_free_port(),
        falcoctl_binary=_extract_falcoctl(Path(charm), root / "falcoctl"),
    )
    try:
        registry.start()
        for unit in deployment.units:
            _install_ca(juju, unit, registry.ca_cert)
        logger.info("Started test OCI registry at %s", registry.address)
        yield registry
    finally:
        registry.stop()


@pytest.fixture(scope="module", name="v1_rules")
def rules_v1_fixture(registry: OciRegistry) -> Path:
    """Push the initial rules artifact."""
    rules = registry.root / "v1" / RULES_FILE_NAME
    _write_rules_file(rules, RULES_V1_MARKER)
    registry.push_rules(rules, "1.0.0")
    return rules


@pytest.fixture(scope="module", name="correct_secret")
def correct_secret_fixture(
    juju: jubilant.Juju,
    deployment: Deployment,
    registry: OciRegistry,
    v1_rules: Path,
):
    """Create a valid secret after the initial artifact is published."""
    secret = juju.add_secret(
        f"falco-oci-rules-correct-{uuid.uuid4().hex[:8]}",
        {
            "username": registry.username,
            "password": registry.password,
            "oci-ref": registry.oci_ref,
        },
        info="OCI rules integration test - correct credentials",
    )
    juju.grant_secret(secret, deployment.falco_app)
    juju.config(
        deployment.falco_app,
        {
            "custom-rules-secret": str(secret),
            "custom-rules-refresh-interval": RULES_REFRESH_INTERVAL,
        },
    )
    return secret


@pytest.fixture(scope="module", name="v1_installed")
def rules_v1_installed_fixture(
    juju: jubilant.Juju,
    deployment: Deployment,
    correct_secret,
    v1_rules: Path,
) -> Path:
    """Wait for the initial artifact to be installed."""
    rules_dir = _rules_dir(juju, deployment.unit)
    _wait_for_rule(juju, deployment.unit, rules_dir, RULES_V1_MARKER, timeout=juju.wait_timeout)
    return v1_rules


@pytest.fixture(scope="module", name="v2_rules")
def rules_v2_fixture(registry: OciRegistry, v1_installed: Path) -> Path:
    """Publish the updated artifact after the initial one is installed."""
    rules = registry.root / "v2" / RULES_FILE_NAME
    _write_rules_file(rules, RULES_V2_MARKER)
    registry.push_rules(rules, "1.0.1")
    return rules
