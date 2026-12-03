#!/usr/bin/env bash
# Copyright 2026 Canonical Ltd.
# See LICENSE file for licensing details.
#
# Build userspace on Jammy, the oldest supported base, so the binary requires at
# most GLIBC_2.35 and GLIBCXX_3.4.30. Linking the same code on Noble would
# require GLIBC_2.38 and GLIBCXX_3.4.32, which Ubuntu 22.04 cannot load.
#
# Do not build the driver here. Jammy's bpftool 5.15 cannot generate the modern
# BPF skeleton ("map 'custom_sys_exit_calls': should be map-in-map" /
# "Operation not supported"). BUILD_DRIVER=Off and MODERN_BPF_SKEL_DIR consume
# the header generated separately by build-falco-skeleton.sh on Noble.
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
