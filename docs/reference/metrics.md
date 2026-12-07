(reference_metrics)=

# Metrics

The Falco operators expose Prometheus-compatible metrics for both the Falco runtime security engine and the Falcosidekick alert-forwarding service.

## Falco operator

The Falco operator provides metrics through the `cos-agent` relation:

- Interface: `cos_agent`
- Metrics path: `/metrics`
- Metrics port: `8765`

Falco also ships a Prometheus alert rule for detecting when the scrape target disappears.

The charm polls Falco's `/healthz` endpoint during `update-status` and reports the unit as
`blocked` when Falco is running but not serving that endpoint. This catches hung processes that
systemd still reports as active.

The **Falco Runtime** Grafana dashboard shows the `falco.service` and `falcoctl-rules-follow.service` systemd
unit states, the Falco metrics target, rule-match rates by priority, and output queue drops.
It also shows per-unit resident memory in MiB and captured syscall events per second, including
events that do not match a rule. The separate Falcosidekick dashboard is titled **Falcosidekick**. The
systemd panels use the `node_exporter` `node_systemd_unit_state` metric collected by the COS
agent. The charm also ships alerts for `falco.service` being inactive for two minutes and
`falcoctl-rules-follow.service` being inactive for fifteen minutes.

If the `falcoctl` follower stops while existing rules are still present, the unit stays `active`
with a degraded status message rather than moving to `blocked`. Falco is still enforcing the
retained rules; the systemd and Loki alerts surface the stale follower.

`falcoctl` does not expose a Prometheus metrics or health endpoint. Its systemd unit state covers
process availability, but it does not show whether the follower can fetch rules. The charm runs
`falcoctl` with JSON logs written to `/var/log/falcoctl-rules-follow.log` and ships a Loki alert
rule (`FalcoctlRulesFollowError`) for error log entries emitted while following OCI rules. This
catches fetch and install failures that leave the follower process running. The log file is
collected by both the Grafana Agent and OpenTelemetry Collector `cos-agent` charms. Use the
Grafana `Explore` view with the Loki datasource to inspect the full error.

## Falcosidekick K8s operator

The Falcosidekick K8s operator provides metrics through the `metrics-endpoint` relation:

- Interface: `prometheus_scrape`
- Metrics path: `/metrics`

The charm updates the scrape job specification dynamically so that Prometheus-compatible collectors can scrape either the configured Falcosidekick listen port or the non-TLS port, depending on whether ingress is in use:

- Default listen port: `2801`
- Non-TLS metrics port: `2810`

The workload also exposes `/metrics` as a non-TLS path
alongside the health endpoints when TLS is configured.

Falcosidekick also ships a Prometheus alert rule for detecting when
the scrape target disappears.
