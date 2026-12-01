# Falcosidekick K8s operator

A [Juju][Juju] charm deploying and managing [Falcosidekick][Falcosidekick], an open-source daemon
for connecting [Falco][Falco] to your ecosystem.

## Rock image

Falcosidekick-k8s operator uses a [Rock][Rock] image as the charm workload. Please check the
[falcosidekick rock image][falcosidekick rock image] to learn more about it.

The Ubuntu 26.04 rock and its Falcosidekick service run as `_daemon_`, not root.
The charm writes private TLS keys with mode `0600`, owned by that workload user.
This does not change the charm container's user.

## Supported platforms

The charm has separate AMD64 builds for Ubuntu 24.04 and 26.04. These select
the charm container's userspace, not the Kubernetes node's operating system.
Both charm builds use the same Ubuntu 26.04 workload rock; a rock has one base
and does not need to match the charm container's base.

The TLS, configuration, workload UID/GID, and ingress integration tests run for
both charm bases. Pass `--base ubuntu@24.04` or `--base ubuntu@26.04` to test one
base; otherwise both are tested in separate temporary models. An explicit
`--base` is required when reusing a model.

## Contributing

Please see the [CONTRIBUTING.md](./CONTRIBUTING.md) for developer guidance.

[Juju]: https://juju.is/
[Falco]: https://github.com/falcosecurity/falco
[Falcosidekick]: https://github.com/falcosecurity/falcosidekick/tree/master
[Rock]: https://documentation.ubuntu.com/rockcraft/stable/explanation/rocks/#explanation-rocks
[falcosidekick rock image]: ./rock/README.md
