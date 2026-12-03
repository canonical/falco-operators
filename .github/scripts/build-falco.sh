#!/usr/bin/env bash
# Copyright 2026 Canonical Ltd.
# See LICENSE file for licensing details.
#
# Build userspace on Jammy for glibc 2.35 compatibility. Do not build the
# driver here: the modern BPF skeleton header is produced separately by
# build-falco-skeleton.sh on a current Ubuntu userspace.
#
# Upstream references:
# - https://falco.org/docs/install-operate/source/
# - https://github.com/falcosecurity/falco/blob/master/.github/workflows/reusable_build_packages.yaml
# - https://github.com/falcosecurity/libs/tree/master/driver/modern_bpf

set -euo pipefail

: "${FALCO_SOURCE:?FALCO_SOURCE is required}"
: "${MODERN_BPF_SKEL_DIR:?MODERN_BPF_SKEL_DIR is required}"

cd "$FALCO_SOURCE"
mkdir -p build
cd build

cmake \
    -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_VERBOSE_MAKEFILE=On \
    -DUSE_BUNDLED_DEPS=On \
    -DBUILD_DRIVER=Off \
    "-DMODERN_BPF_SKEL_DIR=${MODERN_BPF_SKEL_DIR}" \
    ..

cmake --build . --target falco -j"$(nproc)"

ls -lrh ./userspace/falco ./container_plugin-prefix/
./userspace/falco/falco --version
