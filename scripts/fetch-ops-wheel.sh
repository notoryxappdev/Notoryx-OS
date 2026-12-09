#!/usr/bin/env bash
# Download the pinned NOTORYX Ops wheel and check its SHA-256.
# Usage: fetch-ops-wheel.sh <dest dir>   (prints the wheel path)
set -euo pipefail
repo="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck source=config/ops.env
source "${NOTORYX_OPS_ENV:-$repo/config/ops.env}"
dest="${1:?usage: fetch-ops-wheel.sh <dest dir>}"
mkdir -p "$dest"
name="notoryx_ops-${OPS_VERSION}-py3-none-any.whl"
out="$dest/$name"
tmp="$out.part"
curl --fail --silent --show-error --location --retry 3 --output "$tmp" "$OPS_WHEEL_URL"
if command -v sha256sum >/dev/null 2>&1; then
  got="$(sha256sum "$tmp" | cut -d' ' -f1)"
else
  got="$(shasum -a 256 "$tmp" | cut -d' ' -f1)"
fi
if [ "$got" != "$OPS_WHEEL_SHA256" ]; then
  rm -f "$tmp"
  echo "Ops wheel checksum mismatch: expected $OPS_WHEEL_SHA256, got $got" >&2
  exit 1
fi
mv "$tmp" "$out"
echo "$out"
