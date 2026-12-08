#!/usr/bin/env python3

# Copyright 2025 Canonical Ltd.
# See LICENSE file for licensing details.

"""Falco subordinate charm."""

import logging
import typing

import ops
from charms.grafana_agent.v0.cos_agent import COSAgentProvider
from cosl.rules import AlertRules
from pfe.interfaces.falcosidekick_http_endpoint import HttpEndpointRequirer

from config import ConflictingRulesSourceError, InvalidCharmConfigError
from service import (
    FALCO_WEBSERVER_PORT,
    FalcoConfigFile,
    FalcoConfigurationError,
    FalcoCustomSetting,
    FalcoLayout,
    FalcoProxyEnvFile,
    FalcoService,
    FalcoServiceFile,
    OciRulesError,
)
from state import CharmBaseWithState, CharmState

logger = logging.getLogger(__name__)

HTTP_ENDPOINT_RELATION_NAME = "http-endpoint"


class FalcoCOSAgentProvider(COSAgentProvider):
    """COS provider that keeps log rules scoped to the collector topology.

    Logs are collected by the principal's COS agent and carry the collector or
    principal topology labels, not the Falco subordinate's labels. Injecting the
    Falco application matcher would make the log rules match nothing.
    """

    @property
    def _log_alert_rules(self) -> dict:
        alert_rules = AlertRules(query_type="logql")
        alert_rules.add_path(self._logs_rules, recursive=self._recursive)
        return alert_rules.as_dict()


class Falco(CharmBaseWithState):
    """Falco subordinate charm.

    This charm deploys and manages Falco, an open-source runtime security tool.
    As a subordinate charm, it runs alongside a principal charm.
    """

    def __init__(self, *args: typing.Any):
        """Charm the service."""
        super().__init__(*args)

        self._state = None

        self.http_endpoint_requirer = HttpEndpointRequirer(
            self, relation_name=HTTP_ENDPOINT_RELATION_NAME
        )

        self._cos_agent = FalcoCOSAgentProvider(
            self,
            scrape_configs=[
                {
                    "metrics_path": "/metrics",
                    "static_configs": [
                        {
                            "targets": [f"localhost:{FALCO_WEBSERVER_PORT}"],
                            "labels": {"juju_charm": "falco"},
                        }
                    ],
                }
            ],
        )

        self.falco_layout = FalcoLayout(base_dir=self.charm_dir / "falco")
        self.falco_service_file = FalcoServiceFile(self.falco_layout, self)
        self.falco_proxy_env_file = FalcoProxyEnvFile(self.falco_layout, self.model.proxy_config)
        self.managed_falco_config = FalcoConfigFile(self.falco_layout)
        self.custom_falco_setting = FalcoCustomSetting(self.falco_layout)
        self.falco_service = FalcoService(
            self.managed_falco_config,
            self.falco_service_file,
            self.falco_proxy_env_file,
            self.custom_falco_setting,
        )

        self.framework.observe(self.on.remove, self._on_remove)
        self.framework.observe(self.on.install, self._on_install_or_upgrade)
        self.framework.observe(self.on.upgrade_charm, self._on_install_or_upgrade)

        self.framework.observe(self.on.config_changed, self.reconcile)
        self.framework.observe(self.on.secret_changed, self.reconcile)
        self.framework.observe(self.on.update_status, self.reconcile)

        # Observe http-endpoint relation evnents to trigger reconciliation
        self.framework.observe(
            self.on[HTTP_ENDPOINT_RELATION_NAME].relation_broken, self.reconcile
        )
        self.framework.observe(
            self.on[HTTP_ENDPOINT_RELATION_NAME].relation_changed, self.reconcile
        )

    @property
    def state(self) -> CharmState:
        """The charm state."""
        if self._state is None:
            self._state = CharmState.from_charm(self, self.http_endpoint_requirer)
        return self._state

    def _on_remove(self, _: ops.RemoveEvent) -> None:
        """Handle remove event."""
        self.unit.status = ops.MaintenanceStatus("Removing Falco service")
        self.falco_service.remove()

    def _on_install_or_upgrade(self, _: ops.InstallEvent | ops.UpgradeCharmEvent) -> None:
        """Handle install or upgrade charm event."""
        self.unit.status = ops.MaintenanceStatus("Installing Falco service")
        self.falco_service.install()

    def reconcile(self, _: ops.EventBase) -> None:
        """Reconcile the charm state."""
        try:
            self.falco_service.configure(self.state)
        except ConflictingRulesSourceError as e:
            self.unit.status = ops.BlockedStatus(str(e))
            return
        except OciRulesError as e:
            logger.error("Failed to fetch OCI rules: %s", e)
            self.unit.status = ops.BlockedStatus("Failed to fetch OCI rules")
            return
        except InvalidCharmConfigError as e:
            logger.warning("Invalid charm config: %s", e)
            self.unit.status = ops.BlockedStatus("Invalid charm config")
            return
        except FalcoConfigurationError:
            self.unit.status = ops.BlockedStatus("Failed configuring Falco")
            return

        if not self.falco_service.check_active():
            self.unit.status = ops.BlockedStatus("Falco service is not running")
            return

        if not self.falco_service.check_healthy():
            self.unit.status = ops.BlockedStatus("Falco is not responding on /healthz")
            return

        self.unit.status = ops.ActiveStatus()


if __name__ == "__main__":  # pragma: nocover
    ops.main(Falco)
