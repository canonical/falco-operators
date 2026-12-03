#!/usr/bin/env bash
# Copyright 2026 Canonical Ltd.
# See LICENSE file for licensing details.
#
# Build only the architecture-specific modern BPF skeleton on a current Ubuntu
# userspace. Jammy's packaged bpftool 5.15 cannot generate this skeleton, so
# build-falco.sh on Jammy consumes the generated bpf_probe.skel.h header. The
# skeleton is architecture-specific but portable across the supported bases.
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
