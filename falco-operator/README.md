# Falco operator

A [Juju][Juju] charm deploying and managing [Falco][Falco], an open-source runtime security tool
for physical and virtual machines. This subordinate charm simplifies the deployment, configuration,
and lifecycle management of Falco instances.

## Supported platforms

The machine charm targets Ubuntu 22.04, 24.04, and 26.04 on AMD64. Each base has
its own charm build and Python dependencies. The subordinate runs on the
principal unit's machine, so the charm base must match that machine's Ubuntu
release.

Integration tests run deployment, service, and authenticated OCI rule fetching
and updates on all three bases, under Juju 3.6 and Juju 4.1. Use
`--base ubuntu@22.04`, `--base ubuntu@24.04`, or `--base ubuntu@26.04` to test a
single base; otherwise all three are tested.

## Release

Falco operator uses the [falco binary][falco binary] and [falco plugins][falco plugins] directly
built from source. Please check the [RELEASE.md](./RELEASE.md) to learn more about the build and
release process.

## Contributing

Please see the [CONTRIBUTING.md](./CONTRIBUTING.md) for developer guidance.

[Juju]: https://juju.is/
[Falco]: https://github.com/falcosecurity/falco
[falco binary]: https://github.com/falcosecurity/falco/tree/master
[falco plugins]: https://github.com/falcosecurity/plugins
