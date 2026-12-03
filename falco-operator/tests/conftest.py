# Copyright 2025 Canonical Ltd.
# See LICENSE file for licensing details.

"""Fixtures for charm tests."""


def pytest_addoption(parser):
    """Parse additional pytest options.

    Args:
        parser: Pytest parser.
    """
    parser.addoption(
        "--keep-models",
        action="store_true",
        default=False,
        help="Keep temporarily-created models",
    )
    parser.addoption(
        "--use-existing",
        action="store_true",
        default=False,
        help="Use existing models and not created models",
    )
    parser.addoption(
        "--model",
        action="store",
        help="Temporarily-created model name",
    )
    parser.addoption(
        "--base",
        action="store",
        choices=("ubuntu@22.04", "ubuntu@24.04", "ubuntu@26.04"),
        default=None,
        help=(
            "Ubuntu base to test (defaults to ubuntu@24.04 for temporary models; "
            "required with --use-existing or --model)"
        ),
    )
