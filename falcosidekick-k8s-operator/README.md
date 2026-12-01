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

The charm has one AMD64 build targeting Ubuntu 26.04, and uses an Ubuntu 26.04
workload rock. These bases select the containers' userspace, not the Kubernetes
node's operating system. A separate 24.04 charm build is not needed just because
a Kubernetes node runs Ubuntu 24.04.

The TLS, configuration, workload UID/GID, and ingress integration tests deploy
the Ubuntu 26.04 charm build explicitly, even when the CI runner uses 24.04.

## Contributing

Please see the [CONTRIBUTING.md](./CONTRIBUTING.md) for developer guidance.

[Juju]: https://juju.is/
[Falco]: https://github.com/falcosecurity/falco
[Falcosidekick]: https://github.com/falcosecurity/falcosidekick/tree/master
[Rock]: https://documentation.ubuntu.com/rockcraft/stable/explanation/rocks/#explanation-rocks
[falcosidekick rock image]: ./rock/README.md
