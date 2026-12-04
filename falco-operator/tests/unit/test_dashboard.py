# Copyright 2026 Canonical Ltd.
# See LICENSE file for licensing details.

"""Checks for the Falco Runtime dashboard."""

import json
from pathlib import Path

import pytest


@pytest.mark.parametrize(
    ("title", "metric", "unit"),
    [
        ("Falco resident memory (MiB)", "falcosecurity_falco_memory_rss_bytes", "mbytes"),
        ("Captured syscall events per second", "falcosecurity_scap_n_evts_total", "eps"),
    ],
)
def test_runtime_metric_panels(title, metric, unit):
    """Keep resource and capture metrics separate from rule matches."""
    dashboard = json.loads(Path("src/grafana_dashboards/falco.json").read_text())
    assert dashboard["title"] == "Falco Runtime"
    assert dashboard["uid"] == "falco-overview"
    panels = {panel["title"]: panel for panel in dashboard["panels"]}
    assert "Rule matches per second" in panels
    panel = panels[title]
    assert panel["fieldConfig"]["defaults"]["unit"] == unit
    target = panel["targets"][0]
    assert metric in target["expr"]
    assert "juju_model, juju_unit" in target["expr"]
    assert 'juju_model=~"$juju_model"' in target["expr"]
    assert "juju_unit" in target["legendFormat"]
    if unit == "mbytes":
        assert "/ 1024 / 1024" in target["expr"]
    else:
        assert "rate(" in target["expr"]
