---
myst:
  html_meta:
    "description lang=en": "Security model, risks, data handling, and support for the Falco operators."
---

(explanation_security)=

# Security overview

The Falco operators deploy Falco to detect runtime threats on Linux hosts and Kubernetes. Falco
detects events and emits alerts; it does not block system calls or prevent actions. Use it as one
layer of a defense-in-depth strategy alongside prevention, access control, patching, and monitoring.

## System overview

```{mermaid}
graph LR
    subgraph Host
        K["Kernel and eBPF probe"]
        F["Falco (root)"]
        HL["Host syslog"]
        R["rules.d"]
        K --> F
        F --> HL
        R --> F
    end
    subgraph "Rules supply chain"
        G["Git rules repository"]
        O["OCI rules registry"]
    end
    subgraph "Alert transport (example)"
        FS["Falcosidekick K8s"]
        OT["OpenTelemetry"]
        LK["Loki or COS"]
        FS --> OT --> LK
    end
    G -->|charm sync| R
    O -->|falcoctl follow| R
    F -->|alerts over HTTPS| FS
```

The diagram groups the deployment into three security areas: the host, the alert transport path,
and the rules supply chain.

- **Host:** Falco runs as root to load eBPF programs and read system events. A compromised Falco
  process or host root account is equivalent to host compromise.
- **Alert transport:** alerts leave the host through Falcosidekick to an observability platform.
  Falcosidekick has no application-level authentication by default, so anyone who can reach it can
  submit alerts.
- **Rules supply chain:** rules and configuration are loaded by a root service, so a compromised
  source can change detection behavior.

## Risks

### Rules and configuration

Without `custom-config-repository` or `custom-rules-secret`, Falco has no active rules and generates
no alerts. Configure exactly one pinned source. See
{ref}`Configure a custom repository <how_to_configure_custom_repository>` or
{ref}`Configure custom rules from an OCI registry <how_to_configure_custom_rules_oci>`.

Invalid rules or configuration can prevent Falco from starting or reloading, or change detection
behavior. Validate changes in CI or staging before production. Custom rules are trusted content:
pin a tag, commit, or digest, and use a read-only deploy key or registry account.

### Exposure and transport

An unauthenticated ingress or an over-permissive network path exposes the alert receiver and the
data it carries. Configure exactly one of `certificates` or `ingress` for TLS, and restrict access
with Kubernetes network policies or ingress controls. See
{ref}`Configure TLS termination with ingress <how_to_configure_tls_ingress>`.

Unencrypted connections or disabled certificate verification expose alerts to interception. Use
certificates trusted by the Falco hosts. A self-signed certificate can protect the connection when
the Falco hosts trust it explicitly and it is rotated correctly.

### Denial of service

Broad rules, noisy workloads, or a malicious actor can generate alert storms that consume CPU,
memory, and network capacity. Tune rules, apply resource limits, and monitor queue drops and
exporter failures. See {ref}`Metrics <reference_metrics>` and
{ref}`Troubleshoot <how_to_troubleshoot>`.

### Data handling

Alerts include command lines, file paths, users, container IDs, and Kubernetes metadata. Command
lines can contain secrets. Avoid putting secrets on command lines, and define retention, deletion,
and access rules for every log and alert store.

### Tampering and non-repudiation

Falco and the `falcoctl` follower run as root, and their systemd units, rules, and plugins are owned
by root. Anyone with host root or Juju administrator access can stop Falco, replace its binary or
rules, or redirect output. Pin artifacts, protect repositories and registries, and monitor service
state and metrics. The charms do not cryptographically sign alerts or provide non-repudiation.
Restrict write access to alert stores and use append-only or immutable downstream storage to reduce
the risk of records being altered.

## Security of data

Falco processes events in memory and emits alerts; it has no alert database.

- **Where alerts go:** Falco writes to host `syslog` (`journald` on Ubuntu) and, when configured,
  sends alerts over HTTP(S) to Falcosidekick. Falcosidekick forwards them to Loki, OpenTelemetry,
  COS, or an external platform.
- **Cryptography:** Juju controls secret access; the Git deploy key and OCI credentials are written
  to root-only files. The charms do not encrypt data at rest; configure storage protection in the
  downstream platform.

## Security support

Security fixes are delivered through updated charm revisions and rebuilt workload artifacts. The
charms do not refresh automatically; apply updates with `juju refresh`. Falco workload artifacts are
built for Ubuntu 22.04, 24.04, and 26.04. The supported base for a deployment depends on the charm
revision and channel; check the Charmhub listing before you deploy or upgrade. Ubuntu base
maintenance follows the [Ubuntu release cycle](https://ubuntu.com/about/release-cycle) and does not
by itself define a separate support period for the Falco operators.

- Review [Ubuntu Security Notices](https://ubuntu.com/security/notices) and
  [security updates](https://documentation.ubuntu.com/security/security-updates/).
- Refresh with {ref}`Upgrade <how_to_upgrade>`, and monitor the
  [Falco](https://charmhub.io/falco) and [Falcosidekick K8s](https://charmhub.io/falcosidekick-k8s)
  listings and the {ref}`Changelog <changelog>`.
- Report vulnerabilities through
  [`SECURITY.md`](https://github.com/canonical/falco-operators/blob/main/SECURITY.md) and the
  [Ubuntu Security disclosure and embargo policy](https://ubuntu.com/security/disclosure-policy).
