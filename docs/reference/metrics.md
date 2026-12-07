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
It also shows per-unit resident memory in MiB and captured system call events per second, including
events that do not match a rule. The separate Falcosidekick dashboard is titled **Falcosidekick**. The
systemd panels use the `node_exporter` `node_systemd_unit_state` metric collected by the COS
agent. The charm also ships alerts for `falco.service` being inactive for two minutes and
`falcoctl-rules-follow.service` being inactive for fifteen minutes.

If the `falcoctl` follower stops while existing rules are still present, the unit stays `active`
and Falco continues enforcing the retained rules. The systemd and Loki alerts surface the stale
follower.

`falcoctl` does not expose a Prometheus metrics or health endpoint. Its systemd unit state covers
process availability, but it does not show whether the follower can fetch rules. The charm runs
`falcoctl` with JSON logs written to `/var/log/falcoctl-rules-follow.log` and ships a Loki alert
rule (`FalcoctlRulesFollowError`) for error log entries emitted while following OCI rules. This
catches fetch and install failures that leave the follower process running. The log file is
collected by both the Grafana Agent and OpenTelemetry Collector `cos-agent` charms. Use the
Grafana `Explore` view with the Loki data source to inspect the full error.

## Falcosidekick K8s operator

The Falcosidekick K8s operator provides metrics through the `metrics-endpoint` relation:

- Interface: `prometheus_scrape`
- Metrics path: `/metrics`

The charm advertises a plain HTTP scrape target appropriate to the workload's TLS mode:

- With the `ingress` relation, scrape the configured listen port (default `2801`). TLS terminates at the ingress and the workload's main listener uses HTTP.
- With the `certificates` relation, scrape the dedicated non-TLS port `2810`. The configured main listen port uses HTTPS.

The workload exposes `/metrics` and its health endpoints on the selected HTTP listener. The charm initializes the scrape job on every hook and refreshes it even when the workload configuration is unchanged, so a late metrics relation or leader election does not revert to the library's default port `80`. The charm also owns the Pebble health check and reapplies it on upgrade, so existing deployments stop using the legacy port. The rock does not ship a static check.

Falcosidekick also ships a Prometheus alert rule for detecting when
the scrape target disappears.
