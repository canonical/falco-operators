(reference_metrics)=

# Metrics

The Falco operators expose Prometheus-compatible metrics for both the Falco runtime security engine and the Falcosidekick alert-forwarding service.

## Falco operator

The Falco operator provides metrics through the `cos-agent` relation:

- Interface: `cos_agent`
- Metrics path: `/metrics`
- Metrics port: `8765`

Falco also ships a Prometheus alert rule for detecting when the scrape target disappears.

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
