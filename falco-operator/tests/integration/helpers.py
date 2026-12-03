# Copyright 2025 Canonical Ltd.
# See LICENSE file for licensing details.

"""Shared helpers for the Falco integration tests."""

from __future__ import annotations

import dataclasses
import json
import logging
import os
import re
import secrets
import shlex
import shutil
import socket
import subprocess
import time
import uuid
import zipfile
from pathlib import Path

import bcrypt
import jubilant
import requests

logger = logging.getLogger(__name__)

FALCO_APP = "falco"
PRINCIPAL_APP = "ubuntu"
PRINCIPAL_APP_UNITS = 2
# The default 26.04 and Juju 4.1 VMs have too little memory; the kernel
# OOM-kills Falco during startup.
PRINCIPAL_APP_CONSTRAINTS: dict[str, str | int] = {
    "virt-type": "virtual-machine",
    "cores": 2,
    "mem": "4G",
}


@dataclasses.dataclass(frozen=True)
class Deployment:
    """A deployed principal and its Falco subordinate units."""

    principal_app: str
    falco_app: str
    units: list[str]
    gateway: str = ""

    @property
    def unit(self) -> str:
        """Return the first deployed Falco unit."""
        return self.units[0]


def _gateway(juju: jubilant.Juju, unit: str) -> str:
    """Return the unit's default gateway, which is reachable from the test runner."""
    gateway = juju.exec(
        "ip -4 route show default | awk '{print $3; exit}'", unit=unit
    ).stdout.strip()
    if not gateway:
        raise RuntimeError(f"Could not determine the default gateway for {unit}")
    return gateway


DOCKER = shutil.which("docker") or "docker"
REGISTRY_REPO = "falco-rules"
REGISTRY_TAG = "latest"
RULES_FILE_NAME = "oci-test-rules.yaml"
RULES_REFRESH_INTERVAL = "5m"
# The follower checks the registry every five minutes. Give it one full interval plus
# a generous margin to download and install the updated artifact.
RULE_UPDATE_TIMEOUT = 8 * 60

RULES_V1_MARKER = "OCI registry test rule v1"
RULES_V2_MARKER = "OCI registry test rule v2"


class OciRegistry:
    """A temporary TLS-enabled OCI registry with htpasswd authentication."""

    def __init__(
        self,
        root: Path,
        host: str,
        port: int,
        falcoctl_binary: Path,
    ) -> None:
        """Initialize the registry.

        Args:
            root: Directory for certificates, authentication, and push tooling.
            host: Hostname or IP address the units use to reach the registry.
            port: Port the registry listens on.
            falcoctl_binary: Path to the falcoctl binary used to push artifacts.
        """
        self.root = root
        self.host = host
        self.port = port
        self.address = f"{host}:{port}"
        self.oci_ref = f"{self.address}/{REGISTRY_REPO}:{REGISTRY_TAG}"
        self.falcoctl_binary = falcoctl_binary
        self.username = f"falco-test-{uuid.uuid4().hex[:8]}"
        self.password = secrets.token_urlsafe(16)
        hashed_password = bcrypt.hashpw(self.password.encode(), bcrypt.gensalt()).decode()
        self._htpasswd = f"{self.username}:{hashed_password}\n"
        self.ca_cert = root / "certs" / "server.crt"
        self._container_name = f"falco-oci-test-{uuid.uuid4().hex[:8]}"
        self._auth_dir = root / "auth"
        self._certs_dir = root / "certs"
        self._falcoctl_config = root / "falcoctl.yaml"

    def start(self) -> None:
        """Create the registry configuration and start the Docker registry."""
        self._create_certificates()
        self._auth_dir.mkdir()
        (self._auth_dir / "htpasswd").write_text(self._htpasswd, encoding="utf-8")
        self._write_falcoctl_config()
        self._docker(
            "run",
            "-d",
            "--name",
            self._container_name,
            "-p",
            f"{self.address}:5000",
            "-v",
            f"{self._auth_dir}:/auth",
            "-v",
            f"{self._certs_dir}:/certs",
            "-e",
            "REGISTRY_HTTP_ADDR=0.0.0.0:5000",
            "-e",
            "REGISTRY_HTTP_TLS_CERTIFICATE=/certs/server.crt",
            "-e",
            "REGISTRY_HTTP_TLS_KEY=/certs/server.key",
            "-e",
            "REGISTRY_AUTH=htpasswd",
            "-e",
            "REGISTRY_AUTH_HTPASSWD_REALM=Registry",
            "-e",
            "REGISTRY_AUTH_HTPASSWD_PATH=/auth/htpasswd",
            "registry:2",
        )
        self._wait_until_ready()

    def stop(self) -> None:
        """Stop the registry and remove its temporary files."""
        self._docker("rm", "-f", self._container_name, check=False)
        shutil.rmtree(self.root, ignore_errors=True)

    def push_rules(self, rules_file: Path, version: str) -> None:
        """Push a Falco rulesfile artifact to the registry.

        Args:
            rules_file: YAML file containing the rules to push.
            version: Semver-compatible artifact version.
        """
        env = {**os.environ, "SSL_CERT_FILE": str(self.ca_cert)}
        command = [
            str(self.falcoctl_binary),
            "--config",
            str(self._falcoctl_config),
            "--log-format",
            "text",
            "registry",
            "push",
            "--type",
            "rulesfile",
            "--version",
            version,
            self.oci_ref,
            str(rules_file),
        ]
        result = subprocess.run(command, capture_output=True, text=True, env=env, check=False)
        if result.returncode != 0:
            raise RuntimeError(
                f"Failed to push rules to {self.oci_ref}:\n{result.stdout}\n{result.stderr}"
            )
        logger.info("Pushed %s as %s", rules_file, self.oci_ref)

    def _docker(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        """Run a Docker command as the test runner user."""
        return subprocess.run(
            [DOCKER, *args],
            capture_output=True,
            text=True,
            check=check,
        )

    def _create_certificates(self) -> None:
        """Create one self-signed certificate used by the registry and units."""
        self._certs_dir.mkdir(parents=True)
        server_key = self._certs_dir / "server.key"
        server_cert = self._certs_dir / "server.crt"

        _run_command(
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-keyout",
            str(server_key),
            "-out",
            str(server_cert),
            "-days",
            "1",
            "-subj",
            f"/CN={self.host}",
            "-addext",
            f"subjectAltName=IP:{self.host},DNS:localhost",
            "-addext",
            "basicConstraints=critical,CA:TRUE",
        )

    def _write_falcoctl_config(self) -> None:
        """Write the falcoctl credentials used to push artifacts."""
        self._falcoctl_config.write_text(
            "registry:\n"
            "  auth:\n"
            "    basic:\n"
            f"      - registry: {json.dumps(self.address)}\n"
            f"        user: {json.dumps(self.username)}\n"
            f"        password: {json.dumps(self.password)}\n",
            encoding="utf-8",
        )

    def _wait_until_ready(self) -> None:
        """Wait for the registry to accept authenticated TLS requests."""
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            try:
                response = requests.get(
                    f"https://{self.address}/v2/",
                    auth=(self.username, self.password),
                    verify=str(self.ca_cert),
                    timeout=5,
                )
                if response.status_code == 200:
                    break
            except requests.RequestException:
                pass
            time.sleep(1)
        else:
            logs = self._docker("logs", self._container_name, check=False)
            raise RuntimeError(
                f"Registry at {self.address} did not become ready:\n{logs.stdout}\n{logs.stderr}"
            )

        response = requests.get(
            f"https://{self.address}/v2/",
            auth=(self.username, "wrong-password"),
            verify=str(self.ca_cert),
            timeout=5,
        )
        if response.status_code != 401:
            raise RuntimeError("Registry did not reject an incorrect password")


def _run_command(*command: str) -> None:
    """Run a command and raise a useful error if it fails."""
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise RuntimeError(f"Command failed: {shlex.join(command)}\n{result.stderr}")


def _extract_falcoctl(charm_path: Path, destination: Path) -> Path:
    """Extract falcoctl from the built charm archive."""
    with zipfile.ZipFile(charm_path) as archive:
        destination.write_bytes(archive.read("falco/usr/bin/falcoctl"))
    destination.chmod(0o755)
    return destination


def _free_port() -> int:
    """Return an available local TCP port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("", 0))
        return int(sock.getsockname()[1])


def _install_ca(juju: jubilant.Juju, unit: str, ca_cert: Path) -> None:
    """Install the test CA in the unit's system trust store."""
    payload = ca_cert.read_text(encoding="utf-8").rstrip("\n")
    juju.exec(
        f"cat > /usr/local/share/ca-certificates/falco-oci-test-ca.crt <<'EOF'\n{payload}\nEOF",
        unit=unit,
    )
    juju.exec("update-ca-certificates", unit=unit)


def _rules_dir(juju: jubilant.Juju, unit: str) -> str:
    """Return the managed Falco rules directory from the follower unit file."""
    try:
        service = juju.exec("systemctl cat falcoctl-rules-follow", unit=unit).stdout
    except jubilant.TaskError:
        service = ""
    match = re.search(r"--rulesfiles-dir\s+(\S+)", service)
    if match:
        return match.group(1)

    result = juju.exec(
        "find /var/lib/juju/agents -path '*/charm/falco/etc/falco/rules.d' -type d -print -quit",
        unit=unit,
    ).stdout.strip()
    if not result:
        raise RuntimeError(f"Could not find the managed rules directory on {unit}")
    return result


def _write_rules_file(path: Path, marker: str) -> None:
    """Write a minimal valid Falco rules file containing *marker* in its output."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "- rule: OCI Test Rule\n"
        "  desc: Rule installed by the Falco operator integration test\n"
        "  condition: evt.type = execve\n"
        f"  output: {marker}\n"
        "  priority: WARNING\n"
        "  tags: [oci, integration]\n",
        encoding="utf-8",
    )


def _installed_rule_files(juju: jubilant.Juju, unit: str, rules_dir: str) -> list[str]:
    """Return the YAML rule files in the managed rules directory."""
    result = juju.exec(
        (
            f"find {shlex.quote(rules_dir)} -maxdepth 1 -type f "
            "\\( -name '*.yaml' -o -name '*.yml' \\) -print"
        ),
        unit=unit,
    ).stdout
    return [line for line in result.splitlines() if line.strip()]


def _wait_for_rule(
    juju: jubilant.Juju,
    unit: str,
    rules_dir: str,
    marker: str,
    timeout: float,
) -> str:
    """Wait until the rule is fetched locally and return the managed rule contents.

    The rule is considered fetched once the managed rule file on *unit* contains *marker*.
    """
    rule_file = Path(rules_dir) / RULES_FILE_NAME
    deadline = time.monotonic() + timeout
    last_content = ""
    while time.monotonic() < deadline:
        try:
            content = juju.exec(f"cat {shlex.quote(str(rule_file))}", unit=unit).stdout
        except jubilant.TaskError as exc:
            last_content = str(exc)
        else:
            if marker in content:
                return content
            last_content = content
        time.sleep(10)

    raise AssertionError(
        f"Rule marker {marker!r} was not installed in {rule_file} on {unit} "
        f"within {timeout} seconds. Last content:\n{last_content}"
    )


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


def _wait_for_rule_event(juju: jubilant.Juju, unit: str, marker: str) -> None:
    """Verify the installed rule captures a process, not just that Falco started."""

    def event_received(_: jubilant.Status) -> bool:
        result = juju.exec(
            "/usr/bin/true; journalctl -u falco --since '1 minute ago' --no-pager -o cat "
            f"--grep={shlex.quote(marker)} || true",
            unit=unit,
        )
        return marker in result.stdout

    juju.wait(event_received, timeout=juju.wait_timeout, error=jubilant.any_error)
