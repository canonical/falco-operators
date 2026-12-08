#!/usr/bin/env bash
# Copyright 2026 Canonical Ltd.
# See LICENSE file for licensing details.
#
# Build only the architecture-specific modern BPF skeleton on a current Ubuntu
# userspace, then let build-falco.sh link userspace on Jammy.
#
# What the skeleton is:
# Falco's modern BPF driver is compiled from its *.bpf.c programs into a BPF
# object, then `bpftool gen skeleton` turns that object into a C header
# (bpf_probe.skel.h). The header embeds the BPF bytecode and map definitions and
# exposes libbpf-generated open/load/attach and map-access functions. Falco's
# userspace binary includes this header to load and interact with the probe.
# The skeleton is build output, not a daemon, service, or shell.
#
# This split is necessary because:
# - Jammy's bpftool 5.15 cannot generate this skeleton. It fails with
#   "map 'custom_sys_exit_calls': should be map-in-map" and
#   "Operation not supported", so the skeleton needs Noble's newer clang/bpftool.
# - The final binary must be linked on Jammy, the oldest supported base, to keep
#   its maximum requirements at GLIBC_2.35 and GLIBCXX_3.4.30. A Noble-linked
#   binary requires GLIBC_2.38 and GLIBCXX_3.4.32, which Ubuntu 22.04 cannot load.
# - The generated skeleton header is architecture-specific, not glibc-specific,
#   so it is portable from the Noble builder to the Jammy userspace build.
#
# Upstream references:
# - https://falco.org/docs/install-operate/source/
# - https://github.com/falcosecurity/falco/blob/master/.github/workflows/reusable_build_packages.yaml
# - https://github.com/falcosecurity/libs/tree/master/driver/modern_bpf

set -euo pipefail

: "${FALCO_VERSION:?FALCO_VERSION is required}"

SOURCE_DIR="${FALCO_SOURCE_DIR:-.}"
BUILD_DIR="${FALCO_SKELETON_BUILD_DIR:-skeleton-build}"
CLANG_BIN="${MODERN_CLANG_EXE:-$(command -v clang-19)}"

if [[ -z ${MODERN_BPFTOOL_EXE:-} ]]; then
    MODERN_BPFTOOL_EXE="$(find -L /usr/lib/linux-tools -type f -name bpftool | sort -V | tail -1)"
fi
if [[ -z ${MODERN_BPFTOOL_EXE} || ! -x ${MODERN_BPFTOOL_EXE} ]]; then
    echo "error: bpftool was not found" >&2
    exit 1
fi

echo "clang: $("$CLANG_BIN" --version | head -1)"
echo "bpftool: $("$MODERN_BPFTOOL_EXE" version | head -1)"

cmake -B "$BUILD_DIR" -S "$SOURCE_DIR" \
    -DUSE_BUNDLED_DEPS=ON \
    -DCREATE_TEST_TARGETS=Off \
    "-DMODERN_CLANG_EXE=$CLANG_BIN" \
    "-DMODERN_BPFTOOL_EXE=$MODERN_BPFTOOL_EXE" \
    "-DFALCO_VERSION=$FALCO_VERSION"
cmake --build "$BUILD_DIR" --target ProbeSkeleton -j"$(nproc)"
