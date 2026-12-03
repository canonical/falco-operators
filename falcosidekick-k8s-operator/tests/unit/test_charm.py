# Copyright 2025 Canonical Ltd.
# See LICENSE file for licensing details.

"""Unit tests for Falco charm."""

import json
from dataclasses import replace
from typing import cast
from unittest.mock import patch

import ops
import pytest
from ops import testing

from charm import FalcosidekickCharm
from workload import Falcosidekick, FalcosidekickConfigFile


class TestCharm:
    """Test Charm class."""

    @pytest.mark.parametrize("tls_enabled", [False, True])
    @pytest.mark.parametrize("listen_port", [2801, 8080])
    @pytest.mark.parametrize("event_name", ["relation_joined", "leader_elected", "upgrade_charm"])
    def test_metrics_jobs_on_provider_events(
        self,
        tls_enabled,
        listen_port,
        event_name,
        certificates_relation,
        ingress_relation,
        metrics_endpoint_relation,
    ):
        """Advertise the real HTTP listener without requiring workload reconciliation."""
        ctx = testing.Context(FalcosidekickCharm)
        relation = certificates_relation if tls_enabled else ingress_relation
        state_in = testing.State(
            leader=True,
            containers=[testing.Container(Falcosidekick.container_name, can_connect=False)],
            config={"port": listen_port},
            relations=[relation, metrics_endpoint_relation],
        )
        if event_name == "relation_joined":
            event = ctx.on.relation_joined(metrics_endpoint_relation)
        else:
            event = getattr(ctx.on, event_name)()

        state_out = ctx.run(event, state_in)

        expected_port = 2810 if tls_enabled else listen_port
        jobs = json.loads(
            state_out.get_relation(metrics_endpoint_relation.id).local_app_data["scrape_jobs"]
        )
        assert jobs == [
            {"metrics_path": "/metrics", "static_configs": [{"targets": [f"*:{expected_port}"]}]}
        ]

    @pytest.mark.parametrize("tls_enabled", [False, True])
    def test_metrics_relation_added_after_workload_configured(
        self, tls_enabled, loki_relation, certificates_relation, ingress_relation
    ):
        """A late metrics relation keeps the right port across hooks and no-op config changes."""
        ctx = testing.Context(FalcosidekickCharm)
        container = testing.Container(Falcosidekick.container_name, can_connect=True)  # type: ignore
        relation = certificates_relation if tls_enabled else ingress_relation
        state_in = testing.State(
            leader=True,
            containers=[container],
            relations=[loki_relation, relation],
        )
        configured = ctx.run(ctx.on.config_changed(), state_in)
        metrics = testing.Relation(endpoint="metrics-endpoint", interface="prometheus_scrape")
        with_metrics = replace(configured, relations=configured.relations | {metrics})

        joined = ctx.run(ctx.on.relation_joined(metrics), with_metrics)
        with (
            patch.object(FalcosidekickConfigFile, "install", return_value=False),
            patch("certificates.TlsCertificateRequirer.configure", return_value=False),
        ):
            unchanged = ctx.run(ctx.on.config_changed(), joined)
        # Another hook creates a fresh provider object; it must not reset to port 80.
        refreshed = ctx.run(ctx.on.leader_elected(), unchanged)

        expected_port = 2810 if tls_enabled else 2801
        for state_out in [joined, unchanged, refreshed]:
            data = cast(dict[str, str], state_out.get_relation(metrics.id).local_app_data)
            jobs = json.loads(data["scrape_jobs"])
            assert jobs[0]["static_configs"] == [{"targets": [f"*:{expected_port}"]}]

    @pytest.mark.parametrize(
        ("tls_enabled", "listen_port", "expected_port"),
        [(True, 2801, 2810), (False, 8080, 8080)],
    )
    def test_upgrade_replaces_legacy_healthcheck(
        self,
        tls_enabled,
        listen_port,
        expected_port,
        loki_relation,
        certificates_relation,
        ingress_relation,
        metrics_endpoint_relation,
    ):
        """Upgrade replaces a legacy check even when config and certificate are unchanged.

        Arrange: Start with the rock's old port-2801 check in the Pebble plan.
        Act: Run the upgrade event with unchanged workload configuration.
        Assert: The charm-managed check is refreshed to the correct HTTP port.
        """
        ctx = testing.Context(FalcosidekickCharm)
        legacy_layer = ops.pebble.Layer(
            {
                "checks": {
                    "health": {
                        "override": "replace",
                        "http": {"url": "http://localhost:2801/healthz"},
                    }
                }
            }
        )
        container = testing.Container(
            Falcosidekick.container_name,
            can_connect=True,
            layers={"checks": legacy_layer},
        )
        relation = certificates_relation if tls_enabled else ingress_relation
        state_in = testing.State(
            leader=True,
            containers=[container],
            config={"port": listen_port},
            relations=[loki_relation, relation, metrics_endpoint_relation],
        )

        with (
            patch.object(FalcosidekickConfigFile, "install", return_value=False),
            patch("certificates.TlsCertificateRequirer.configure", return_value=False),
        ):
            state_out = ctx.run(ctx.on.upgrade_charm(), state_in)

        out_container = state_out.get_container(Falcosidekick.container_name)
        assert out_container.plan.checks["health"].http == {
            "url": f"http://localhost:{expected_port}/healthz"
        }
        assert state_out.unit_status == ops.ActiveStatus()

    def test_on_falcosidekick_pebble_ready_cannot_connect(
        self, loki_relation, metrics_endpoint_relation
    ):
        """Test on falcosidekick pebble ready event when container cannot connect.

        Arrange: Set up mock container that cannot connect.
        Act: Trigger pebble ready event.
        Assert: Charm status is waiting.
        """
        # Arrange: Set up the mock container to simulate a successful connection
        ctx = testing.Context(FalcosidekickCharm)
        # mypy thinks this can_connect argument does not exist.
        container = testing.Container(Falcosidekick.container_name, can_connect=False)  # type: ignore
        state_in = testing.State(
            containers=[container], relations=[loki_relation, metrics_endpoint_relation]
        )

        # Act: Create a testing context and run the event
        state_out = ctx.run(ctx.on.pebble_ready(container=container), state_in)

        # Assert: Verify that the unit status is set to ActiveStatus
        assert state_out.unit_status == ops.WaitingStatus("Workload not ready")

    @pytest.mark.parametrize(
        "port",
        [
            1,
            80,
            2801,
            8080,
            65535,
        ],
    )
    def test_config_changed_with_valid_port(
        self, port, loki_relation, certificates_relation, metrics_endpoint_relation
    ):
        """Test config changed event with valid port numbers.

        Arrange: Set up mock container with valid port configuration.
        Act: Trigger config changed event.
        Assert: Charm status is active.
        """
        # Arrange: Set up the mock container and config with valid port
        ctx = testing.Context(FalcosidekickCharm)
        # mypy thinks this can_connect argument does not exist.
        container = testing.Container(Falcosidekick.container_name, can_connect=True)  # type: ignore
        state_in = testing.State(
            containers=[container],
            config={"port": port},
            relations=[loki_relation, certificates_relation, metrics_endpoint_relation],
        )

        # Act: Run the config changed event
        state_out = ctx.run(ctx.on.config_changed(), state_in)

        # Assert: Verify that the unit status is set to ActiveStatus
        assert state_out.unit_status == ops.ActiveStatus()

    @pytest.mark.parametrize(
        "port",
        [
            0,
            -1,
            65536,
            100000,
        ],
    )
    def test_config_changed_with_invalid_port(
        self, port, loki_relation, metrics_endpoint_relation
    ):
        """Test config changed event with invalid port numbers.

        Arrange: Set up mock container with invalid port configuration.
        Act: Trigger config changed event.
        Assert: Charm status is blocked with invalid config message.
        """
        # Arrange: Set up the mock container and config with invalid port
        ctx = testing.Context(FalcosidekickCharm)
        # mypy thinks this can_connect argument does not exist.
        container = testing.Container(Falcosidekick.container_name, can_connect=True)  # type: ignore
        state_in = testing.State(
            containers=[container],
            config={"port": port},
            relations=[loki_relation, metrics_endpoint_relation],
        )

        # Act: Run the config changed event
        state_out = ctx.run(ctx.on.config_changed(), state_in)
        # Assert: Verify that the unit status is set to BlockedStatus due to invalid config
        assert state_out.unit_status == ops.BlockedStatus("Invalid charm configuration: port")

    @pytest.mark.parametrize("port", [0, 65536])
    def test_invalid_port_does_not_publish_invalid_scrape_target(
        self, port, loki_relation, metrics_endpoint_relation
    ):
        """Fall back to the default port before config validation blocks the charm.

        Arrange: Configure an out-of-range port and relate a metrics endpoint.
        Act: Trigger a metrics relation event before reconcile blocks the charm.
        Assert: The published scrape target uses the safe default port 2801.
        """
        ctx = testing.Context(FalcosidekickCharm)
        container = testing.Container(Falcosidekick.container_name, can_connect=True)  # type: ignore
        state_in = testing.State(
            leader=True,
            containers=[container],
            config={"port": port},
            relations=[loki_relation, metrics_endpoint_relation],
        )

        state_out = ctx.run(ctx.on.relation_joined(metrics_endpoint_relation), state_in)

        data = state_out.get_relation(metrics_endpoint_relation.id).local_app_data
        jobs = json.loads(data["scrape_jobs"])
        assert jobs == [
            {"metrics_path": "/metrics", "static_configs": [{"targets": ["*:2801"]}]}
        ]

    @pytest.mark.parametrize(
        "has_loki, has_cert, has_ingress, expected_status",
        [
            (True, True, False, ops.ActiveStatus()),
            (True, False, True, ops.ActiveStatus()),
            (True, True, True, ops.BlockedStatus("Required one of: [certificates|ingress]")),
            (True, False, False, ops.BlockedStatus("Required one of: [certificates|ingress]")),
            (False, True, False, ops.BlockedStatus("Required relations: [send-loki-logs]")),
            (False, False, True, ops.BlockedStatus("Required relations: [send-loki-logs]")),
            # XOR check runs at state-creation time, before the loki check in workload
            (False, True, True, ops.BlockedStatus("Required one of: [certificates|ingress]")),
            (False, False, False, ops.BlockedStatus("Required one of: [certificates|ingress]")),
        ],
    )
    def test_charm_with_different_required_relations(
        self,
        has_loki,
        has_cert,
        has_ingress,
        expected_status,
        loki_relation,
        certificates_relation,
        ingress_relation,
        metrics_endpoint_relation,
    ):
        """Test charm behavior in various combination of required relation scenarios.

        Arrange: Set up testing context with various relation combinations.
        Act: Run config changed event.
        Assert: Charm status matches expected status based on relation presence.
        """
        ctx = testing.Context(FalcosidekickCharm)
        # mypy thinks this can_connect argument does not exist.
        container = testing.Container(Falcosidekick.container_name, can_connect=True)  # type: ignore
        relations = [metrics_endpoint_relation]
        if has_loki:
            relations.append(loki_relation)
        if has_cert:
            relations.append(certificates_relation)
        if has_ingress:
            relations.append(ingress_relation)
        state_in = testing.State(
            containers=[container],
            relations=relations,
        )

        state_out = ctx.run(ctx.on.config_changed(), state_in)
        assert state_out.unit_status == expected_status
