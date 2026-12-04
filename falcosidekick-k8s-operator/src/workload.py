# Copyright 2025 Canonical Ltd.
# See LICENSE file for licensing details.

"""Charm workload module."""

import logging
from pathlib import Path

import ops
from charms.prometheus_k8s.v0.prometheus_scrape import MetricsEndpointProvider
from jinja2 import Environment, FileSystemLoader
from pfe.interfaces.falcosidekick_http_endpoint import HttpEndpointProvider

import state
from certificates import TlsCertificateRequirer

logger = logging.getLogger(__name__)

TEMPLATE_DIR = "src/templates"
NO_TLS_PORT = 2810  # Falcosidekick no TLS port (hardcoded)


def metrics_scrape_port(tls_enabled: bool, listen_port: int) -> int:
    """Return the plain-HTTP port used for metrics and health checks.

    Args:
        tls_enabled: Whether the workload's main listener serves HTTPS.
        listen_port: The configured main workload listen port.

    Returns:
        The dedicated no-TLS port when TLS is enabled, otherwise the main port.
    """
    return NO_TLS_PORT if tls_enabled else listen_port


def metrics_scrape_jobs(port: int) -> list[dict]:
    """Build the Prometheus scrape job for the plain-HTTP metrics listener.

    Args:
        port: The plain-HTTP listener port.

    Returns:
        A scrape job targeting all units on the given port.
    """
    return [{"static_configs": [{"targets": [f"*:{port}"]}]}]


class MissingLokiRelationError(Exception):
    """Exception raised when the Loki relation is missing."""


class WorkloadNotStartingError(Exception):
    """Exception raised when the workload is not starting."""


class Template:
    """Template file manager.

    Manages Jinja2 template files, rendering them with context and installing
    them into containers.
    """

    def __init__(self, name: str, destination: Path, container: ops.Container) -> None:
        """Initialize the template file manager.

        Args:
            name: Template file name (relative to TEMPLATE_DIR).
            destination: Destination path for the rendered template.
            container: Container where the template will be installed.
        """
        self.name = name
        self.destination = destination
        self.container = container

        self._env = Environment(loader=FileSystemLoader(TEMPLATE_DIR), autoescape=True)
        self._template = self._env.get_template(self.name)

    def install(self, context: dict) -> bool:
        """Render and install template file.

        Args:
            context (dict): Context for rendering the template

        Returns:
            True if there is change in configuration and the template is installed. Otherwise,
            False if no changes detected and the template is not installed.
        """
        logger.debug("Generating template file at %s", self.destination)
        try:
            old_content = self.container.pull(self.destination, encoding="utf-8").read()
        except ops.pebble.PathError:
            old_content = ""
        new_content = self._template.render(context)

        if old_content == new_content:
            logger.debug("No changes detected in rendered template at %s", self.destination)
            return False

        parent_dir = str(self.destination.parent)
        if not self.container.isdir(parent_dir):
            self.container.make_dir(parent_dir, make_parents=True)

        logger.debug("Installing template file at %s", self.destination)
        self.container.push(self.destination, new_content, encoding="utf-8")
        return True


class FalcosidekickConfigFile(Template):
    """Falcosidekick configuration file manager.

    Manages the Falcosidekick YAML configuration file using the template system.
    """

    template: str = "falcosidekick.yaml.j2"
    config_file: Path = Path("/etc/falcosidekick/falcosidekick.yaml")  # defined in rockcraft.yaml

    def __init__(self, container: ops.Container) -> None:
        """Initialize the Falcosidekick configuration file manager.

        Args:
            container: The container where the configuration will be installed.
        """
        super().__init__(self.template, self.config_file, container)


class Falcosidekick:
    """Falcosidekick workload class.

    See the charmcraft.yaml and rockcraft.yaml for more information about the class attributes.
    """

    command: str = "falcosidekick"  # defined in rockcraft.yaml
    sevice_name: str = "falcosidekick"  # defined in rockcraft.yaml
    container_name: str = "falcosidekick"  # defined in charmcraft.yaml

    def __init__(self, charm: ops.CharmBase) -> None:
        """Initialize the Falcosidekick workload.

        Args:
            charm: The charm instance managing this workload.
        """
        self.charm = charm
        self.config_file = FalcosidekickConfigFile(container=self.container)

    @property
    def ready(self) -> bool:
        """Determine if the Falcosidekick workload is ready for use.

        Returns:
            True if the container is ready and can be connected to, False otherwise.
        """
        return self.container.can_connect()

    @property
    def container(self) -> ops.Container:
        """Get the Falcosidekick container.

        Returns:
            The Falcosidekick container instance.
        """
        return self.charm.unit.get_container(self.container_name)

    def _get_healthcheck_layer(self, port: int) -> ops.pebble.LayerDict:
        """Get the health check layer for the Falcosidekick workload.

        Args:
            port: The port on which the health check endpoint is available.

        Returns:
            The Pebble layer configuration for health checks.
        """
        return {
            "checks": {
                "health": {
                    "override": "replace",
                    "http": {"url": f"http://localhost:{port}/healthz"},
                }
            }
        }

    def _configure_healthchecks(self, port: int) -> bool:
        """Add healthcheck layer to the plan idempotently.

        Args:
            port: The port on which the health check endpoint is available.

        Returns:
            True if the health check layer was added or changed, otherwise False.
        """
        healthcheck_layer = self._get_healthcheck_layer(port)
        desired_http = healthcheck_layer["checks"]["health"]["http"]
        try:
            current_check = self.container.get_plan().checks.get("health")
        except ops.pebble.ConnectionError as connect_error:
            logger.error("Not able to read the healthcheck plan")
            logger.exception(connect_error)
            raise WorkloadNotStartingError(
                "Failed to read the healthcheck plan"
            ) from connect_error

        if current_check is not None and current_check.http == desired_http:
            logger.debug("Healthcheck layer already up to date")
            return False

        try:
            logger.debug("Adding healthcheck layer to the plan")
            self.container.add_layer("checks", healthcheck_layer, combine=True)
        except ops.pebble.ConnectionError as connect_error:
            logger.error("Not able to add Healthcheck layer")
            logger.exception(connect_error)
            raise WorkloadNotStartingError(
                "Failed to add the healthcheck layer"
            ) from connect_error
        return True

    def _stop_all(self) -> None:
        """Stop all services and health checks in the container."""
        for name, check in self.container.get_checks().items():
            if check.status != ops.pebble.CheckStatus.INACTIVE:
                self.container.stop_checks(name)
            logger.debug("Stopped check: %s in %s", name, self.container_name)
        for name, svc in self.container.get_services().items():
            if svc.is_running():
                self.container.stop(name)
            logger.debug("Stopped service: %s in %s", name, self.container_name)

    def configure(
        self,
        charm_state: state.CharmState,
        http_endpoint_provider: HttpEndpointProvider,
        tls_certificate_requirer: TlsCertificateRequirer,
        metrics_endpoint_provider: MetricsEndpointProvider,
    ) -> None:
        """Configure the Falcosidekick workload idempotently.

        Installs the configuration file, sets up health checks, and restarts
        services if necessary.

        Args:
            charm_state: The current charm state containing configuration parameters.
            http_endpoint_provider: The HttpEndpointManager instance to set http output data.
            tls_certificate_requirer: The TlsCertificateRequirer instance to manage TLS certificates.
            metrics_endpoint_provider: The MetricsEndpointProvider instance to manage metrics endpoint relation.

        Raises:
            MissingLokiRelationError: If the Loki relation is missing.
        """
        if not self.ready:
            logger.warning("Cannot configure; container is not ready")
            return

        if not charm_state.falcosidekick_loki_hostport:
            self._stop_all()
            raise MissingLokiRelationError(
                "send-loki-logs relation is missing; Falcosidekick requires at least one output"
            )

        # Set http output information idempotently
        http_endpoint_provider.update_config(**charm_state.http_endpoint_config)

        # In TLS mode only the dedicated no-TLS listener serves plain HTTP
        # metrics/health. With ingress, the main listener itself is plain HTTP.
        listen_port = metrics_scrape_port(
            charm_state.tls_relation, charm_state.falcosidekick_listenport
        )
        # Relation data must be refreshed even if the workload config is unchanged.
        metrics_endpoint_provider.update_scrape_job_spec(metrics_scrape_jobs(listen_port))

        # Configure tls certificate idempotently
        cert_changed = tls_certificate_requirer.configure(container=self.container)

        # Install configuration file
        changed = self.config_file.install(context={"charm_state": charm_state})

        # Health checks are managed by the charm, not just the rock. Apply the
        # layer independently of config/certificate changes so upgrades from
        # an older check port are reconciled.
        healthcheck_changed = self._configure_healthchecks(listen_port)

        if not changed and not cert_changed and not healthcheck_changed:
            logger.warning("Configuration or certificate not changed; skipping reconfiguration")
            return

        try:
            self.container.replan()
        except ops.pebble.ChangeError as change_error:
            raise WorkloadNotStartingError(
                "Failed to start workload after configuration changes"
            ) from change_error

        if changed or cert_changed:
            for service_name in self.container.get_services():
                logger.debug(f"Restarting {service_name} in {self.container_name}")
                self.container.restart(service_name)
