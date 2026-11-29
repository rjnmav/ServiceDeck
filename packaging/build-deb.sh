#!/usr/bin/env bash
# Build the ServiceDeck .deb locally, the same way CI does (needs Docker).
#
#   packaging/build-deb.sh            # -> build/servicedeck_<version>-1_amd64.deb
#   packaging/build-deb.sh --test     # ... then install-test it on all supported releases
#
# The runtime is built inside Ubuntu 22.04, the oldest supported release, so every
# bundled binary runs on everything newer.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

NFPM_IMAGE=goreleaser/nfpm:v2.44.1
BUILD_IMAGE=ubuntu:22.04

docker run --rm -v "$ROOT":/src -w /src \
    -e SOURCE_DATE_EPOCH="${SOURCE_DATE_EPOCH:-$(git log -1 --format=%ct 2>/dev/null || date +%s)}" \
    -e SERVICEDECK_REPO_URL="${SERVICEDECK_REPO_URL:-}" \
    "$BUILD_IMAGE" bash -c '
        set -e
        export DEBIAN_FRONTEND=noninteractive
        apt-get update -qq >/dev/null
        apt-get install -y -qq curl ca-certificates librsvg2-bin binutils >/dev/null
        packaging/runtime/build-runtime.sh
        chown -R '"$(id -u):$(id -g)"' build'

docker run --rm -u "$(id -u):$(id -g)" -v "$ROOT":/src -w /src "$NFPM_IMAGE" \
    package -f build/deb/nfpm.yaml -p deb -t build/

DEB="$(ls -t build/servicedeck_*_amd64.deb | head -1)"
echo "Built $DEB ($(du -h "$DEB" | cut -f1))"

if [ "${1:-}" = "--test" ]; then
    packaging/tests/install-test.sh "$DEB"
fi
