# Copyright 2025 Canonical Ltd.
# See LICENSE file for licensing details.

"""Unit tests for workload module."""

from pathlib import Path
from unittest.mock import Mock, patch

import ops
import pytest
from ops import testing

from charm import FalcosidekickCharm
from state import CharmState
from workload import (
    Falcosidekick,
    FalcosidekickConfigFile,
    Template,
    metrics_scrape_jobs,
    metrics_scrape_port,
)


class TestTemplate:
    """Test Template class."""

    def test_install_template_ok_with_changes(self):
        """Test template installation succeeds when configuration changes.

        Arrange: Set up mock container with old content different from new template.
        Act: Install template with new configuration.
        Assert: Template is pushed to container and returns True.
        """
        # Arrange: Set up mock container with old content
        mock_container = Mock(spec=ops.Container)
        mock_pull = Mock()
        mock_pull.read.return_value = "old content"
        mock_container.pull.return_value = mock_pull
        mock_container.isdir.return_value = True

        template = Template("falcosidekick.yaml.j2", Path("/etc/test.yaml"), mock_container)
        context = {
            "charm_state": Mock(falcosidekick_listenport=2801, tls_relation=None),
        }

        # Act: Install the template
        result = template.install(context)

        # Assert: Verify template was installed and change detected
        mock_container.push.assert_called_once()
        assert result is True
        assert mock_container.push.call_args[0][0] == Path("/etc/test.yaml")
        rendered_content = mock_container.push.call_args[0][1]
        assert "tlsserver" not in rendered_content

    def test_install_template_includes_tlsserver_when_tls_enabled(
        self,
        loki_relation,
        certificates_relation,
        metrics_endpoint_relation,
    ):
        """Test rendered falcosidekick.yaml includes tlsserver block when TLS is enabled.

        Arrange: Set up a scenario state with a certificates relation present.
        Act: Run config_changed event.
        Assert: Pushed config file contains the tlsserver key.
        """
        ctx = testing.Context(FalcosidekickCharm)
        container = testing.Container(Falcosidekick.container_name, can_connect=True)  # type: ignore
        state_in = testing.State(
            containers=[container],
            relations=[loki_relation, certificates_relation, metrics_endpoint_relation],
        )

        state_out = ctx.run(ctx.on.config_changed(), state_in)

        out_container = state_out.get_container(Falcosidekick.container_name)
        config_path = out_container.get_filesystem(
            ctx
        ) / FalcosidekickConfigFile.config_file.relative_to("/")
        assert "tlsserver" in config_path.read_text()

    def test_install_template_ok_no_changes(self):
        """Test template installation when configuration hasn't changed.

        Arrange: Set up mock container with content matching new template.
        Act: Install template with same configuration.
        Assert: Template is not pushed and returns False.
        """
        # Arrange: Set up mock container with matching content
        mock_container = Mock(spec=ops.Container)

        template = Template("falcosidekick.yaml.j2", Path("/etc/test.yaml"), mock_container)
        context = {"charm_state": Mock(falcosidekick_listenport=2801)}

        # Mock the template to render specific content
        rendered_content = 'listenport: 2801\nlistenaddress: "" # ip address to bind falcosidekick to (default: "" meaning all addresses)\n'
        with patch.object(template._template, "render", return_value=rendered_content):
            mock_pull = Mock()
            mock_pull.read.return_value = rendered_content
            mock_container.pull.return_value = mock_pull

            # Act: Install the template
            result = template.install(context)

            # Assert: Verify no change detected and template not pushed
            assert result is False
            mock_container.push.assert_not_called()

    def test_install_template_creates_parent_directory(self):
        """Test template installation creates parent directory if it doesn't exist.

        Arrange: Set up mock container where parent directory doesn't exist.
        Act: Install template to path with non-existent parent directory.
        Assert: Parent directory is created and template is pushed.
        """
        # Arrange: Set up mock container where directory doesn't exist
        mock_container = Mock(spec=ops.Container)
        mock_container.pull.side_effect = ops.pebble.PathError("kind", "message")
        mock_container.isdir.return_value = False

        template = Template("falcosidekick.yaml.j2", Path("/etc/new/test.yaml"), mock_container)
        context = {"charm_state": Mock(falcosidekick_listenport=2801)}

        # Act: Install the template
        result = template.install(context)

        # Assert: Verify parent directory was created
        assert result is True
        mock_container.push.assert_called_once()
        mock_container.make_dir.assert_called_once_with("/etc/new", make_parents=True)

    def test_install_template_fail_handles_path_error(self):
        """Test template installation handles PathError when file doesn't exist.

        Arrange: Set up mock container that raises PathError on pull.
        Act: Install template when file doesn't exist.
        Assert: Template is installed treating missing file as empty content.
        """
        # Arrange: Set up mock container that raises PathError on pull
        mock_container = Mock(spec=ops.Container)
        mock_container.pull.side_effect = ops.pebble.PathError("kind", "message")
        mock_container.isdir.return_value = True

        template = Template("falcosidekick.yaml.j2", Path("/etc/test.yaml"), mock_container)
        context = {"charm_state": Mock(falcosidekick_listenport=2801)}

        # Act: Install the template
        result = template.install(context)

        # Assert: Verify template was installed (treating missing file as empty content)
        assert result is True
        mock_container.push.assert_called_once()


class TestMetricsScrape:
    """Test shared metrics scrape configuration."""

    @pytest.mark.parametrize(
        ("tls_enabled", "listen_port", "expected_port"),
        [(False, 2801, 2801), (False, 8080, 8080), (True, 2801, 2810), (True, 8080, 2810)],
    )
    def test_metrics_scrape_port(self, tls_enabled, listen_port, expected_port):
        """Use the main port for HTTP and the dedicated no-TLS port for HTTPS."""
        assert metrics_scrape_port(tls_enabled, listen_port) == expected_port

    def test_metrics_scrape_jobs(self):
        """Build the same scrape job shape used by both provider entry points."""
        assert metrics_scrape_jobs(2810) == [{"static_configs": [{"targets": ["*:2810"]}]}]


class TestFalcosidekick:
    """Test Falcosidekick workload class."""

    @pytest.mark.parametrize("tls_enabled, port", [(True, 2810), (False, 2801)])
    def test_configure_with_changes(self, tls_enabled, port):
        """Test Falcosidekick configuration when configuration changes.

        Arrange: Set up mock charm with healthy container and changed config.
        Act: Configure workload with new CharmState.
        Assert: Service is replanned and restarted.
        """
        # Arrange: Set up mock charm and container
        mock_charm = Mock(spec=ops.CharmBase)
        mock_container = Mock(spec=ops.Container)
        mock_container.can_connect.return_value = True
        mock_container.get_services.return_value = ["falcosidekick"]
        # Simulate a legacy plan without the charm-managed health check.
        mock_container.get_plan.return_value.checks = {}
        mock_charm.unit.get_container.return_value = mock_container

        # Mock the config file install to return True (changed)
        with patch.object(FalcosidekickConfigFile, "install", return_value=True):
            falcosidekick = Falcosidekick(mock_charm)
            charm_state = CharmState(
                tls_relation=tls_enabled,
                ingress_relation=not tls_enabled,
                http_endpoint_config={"path": "/", "scheme": "https"},
                falcosidekick_listenport=2801,
                falcosidekick_loki_endpoint="/loki/api/v1/push",
                falcosidekick_loki_hostport="http://loki:3100",
            )
            mock_http_output_provider = Mock()
            mock_tls_requirer = Mock()
            mock_tls_requirer.configure.return_value = False

            mock_metrics_endpoint_provider = Mock()

            # Act: Configure the workload
            falcosidekick.configure(
                charm_state,
                mock_http_output_provider,
                mock_tls_requirer,
                mock_metrics_endpoint_provider,
            )

            # Assert: Verify replan and restart were called
            mock_container.add_layer.assert_called_once()
            assert mock_container.add_layer.call_args.args[1]["checks"]["health"]["http"] == {
                "url": f"http://localhost:{port}/healthz"
            }
            mock_metrics_endpoint_provider.update_scrape_job_spec.assert_called_once_with(
                [{"static_configs": [{"targets": [f"*:{port}"]}]}]
            )
            mock_container.replan.assert_called_once()
            mock_container.restart.assert_called_once_with("falcosidekick")
            mock_http_output_provider.update_config.assert_called_once_with(
                path="/", scheme="https"
            )

    @pytest.mark.parametrize("tls_enabled, port", [(True, 2810), (False, 2801)])
    def test_configure_without_changes(self, tls_enabled, port):
        """Test Falcosidekick configuration when configuration hasn't changed.

        Arrange: Set up mock charm with healthy container and unchanged config.
        Act: Configure workload with same CharmState.
        Assert: Service is not replanned or restarted.
        """
        # Arrange: Set up mock charm and container
        mock_charm = Mock(spec=ops.CharmBase)
        mock_container = Mock(spec=ops.Container)
        mock_container.can_connect.return_value = True
        mock_container.get_plan.return_value.checks = {
            "health": ops.pebble.Check(
                "health", {"http": {"url": f"http://localhost:{port}/healthz"}}
            )
        }
        mock_charm.unit.get_container.return_value = mock_container

        # Mock the config file install to return False (no change)
        with patch.object(FalcosidekickConfigFile, "install", return_value=False):
            falcosidekick = Falcosidekick(mock_charm)
            charm_state = CharmState(
                tls_relation=tls_enabled,
                ingress_relation=not tls_enabled,
                http_endpoint_config={"path": "/", "scheme": "https"},
                falcosidekick_listenport=2801,
                falcosidekick_loki_endpoint="/loki/api/v1/push",
                falcosidekick_loki_hostport="http://loki:3100",
            )
            mock_http_output_provider = Mock()
            mock_tls_requirer = Mock()
            mock_tls_requirer.configure.return_value = False
            mock_metrics_endpoint_provider = Mock()

            # Act: Configure the workload
            falcosidekick.configure(
                charm_state,
                mock_http_output_provider,
                mock_tls_requirer,
                mock_metrics_endpoint_provider,
            )

            # Assert: Verify replan and restart were NOT called
            mock_container.add_layer.assert_not_called()
            mock_container.replan.assert_not_called()
            mock_container.restart.assert_not_called()
            mock_metrics_endpoint_provider.update_scrape_job_spec.assert_called_once_with(
                [{"static_configs": [{"targets": [f"*:{port}"]}]}]
            )
            # But http output info should still be set
            mock_http_output_provider.update_config.assert_called_once_with(
                path="/", scheme="https"
            )

    def test_configure_container_not_ready(self):
        """Test Falcosidekick configuration when container is not ready.

        Arrange: Set up mock charm with container that cannot connect.
        Act: Attempt to configure workload.
        Assert: Configuration install is not called.
        """
        # Arrange: Set up mock charm with container that can't connect
        mock_charm = Mock(spec=ops.CharmBase)
        mock_container = Mock(spec=ops.Container)
        mock_container.can_connect.return_value = False
        mock_charm.unit.get_container.return_value = mock_container

        falcosidekick = Falcosidekick(mock_charm)
        charm_state = CharmState(
            tls_relation=False,
            ingress_relation=False,
            http_endpoint_config={"path": "/", "scheme": "https"},
            falcosidekick_listenport=2801,
            falcosidekick_loki_endpoint="/loki/api/v1/push",
            falcosidekick_loki_hostport="http://loki:3100",
        )
        mock_http_output_provider = Mock()
        mock_tls_requirer = Mock()
        mock_metrics_endpoint_provider = Mock()

        # Act: Attempt to configure the workload
        with patch.object(FalcosidekickConfigFile, "install") as mock_install:
            falcosidekick.configure(
                charm_state,
                mock_http_output_provider,
                mock_tls_requirer,
                mock_metrics_endpoint_provider,
            )

            # Assert: Verify install was not called
            mock_install.assert_not_called()
