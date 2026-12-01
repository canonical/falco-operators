# Copyright 2025 Canonical Ltd.
# See LICENSE file for licensing details.

"""Fixtures for charm integration tests."""

import typing
from collections.abc import Generator

import jubilant
import pytest


def pytest_generate_tests(metafunc: pytest.Metafunc) -> None:
    """Exercise both charm-container bases unless a single base is requested."""
    if "base" in metafunc.fixturenames:
        selected = metafunc.config.getoption("--base")
        bases = [selected] if selected else ["ubuntu@24.04", "ubuntu@26.04"]
        metafunc.parametrize("base", bases, scope="session")


@pytest.fixture(scope="module", name="charm")
def charm_fixture(charm_paths, base: str):
    """Get the falcosidekick-k8s charm path from built artifacts."""
    paths = charm_paths["falcosidekick-k8s"]
    return paths.path if paths.bases == [None] else paths[base]


@pytest.fixture(scope="session", name="juju")
def juju_fixture(
    request: pytest.FixtureRequest, base: str
) -> Generator[jubilant.Juju, None, None]:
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
    if (use_existing or request.config.getoption("--model")) and not request.config.getoption(
        "--base"
    ):
        raise pytest.UsageError("Select --base when reusing an existing model")
    if use_existing:
        juju = jubilant.Juju()
        yield juju
        show_debug_log(juju)
        return

    model = request.config.getoption("--model")
    if model:
        juju = jubilant.Juju(model=model)
        yield juju
        show_debug_log(juju)
        return

    keep_models = typing.cast(bool, request.config.getoption("--keep-models"))
    with jubilant.temp_model(keep=keep_models) as juju:
        juju.wait_timeout = 10 * 60
        yield juju
        show_debug_log(juju)
        return
