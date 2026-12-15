#!/usr/bin/env bash
# Download the pinned NOTORYX Gateway wheel and its locked client libraries.
# Usage: fetch-gateway.sh <dest dir>
# Puts the Gateway wheel in <dest>/ and the libraries in <dest>/wheelhouse/.
# The Gateway wheel is checked against GATEWAY_WHEEL_SHA256; every library
# against the hashes in config/gateway-requirements.txt. Only prebuilt wheels
# for the image's Python (3.13, aarch64) are accepted, so nothing is compiled.
set -euo pipefail
repo="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck source=config/gateway.env
source "${NOTORYX_GATEWAY_ENV:-$repo/config/gateway.env}"
reqs="${NOTORYX_GATEWAY_REQUIREMENTS:-$repo/config/gateway-requirements.txt}"
dest="${1:?usage: fetch-gateway.sh <dest dir>}"
mkdir -p "$dest/wheelhouse"

name="notoryx_gateway-${GATEWAY_VERSION}-py3-none-any.whl"
out="$dest/$name"
tmp="$out.part"
curl --fail --silent --show-error --location --retry 3 --output "$tmp" "$GATEWAY_WHEEL_URL"
if command -v sha256sum >/dev/null 2>&1; then
  got="$(sha256sum "$tmp" | cut -d' ' -f1)"
else
  got="$(shasum -a 256 "$tmp" | cut -d' ' -f1)"
fi
if [ "$got" != "$GATEWAY_WHEEL_SHA256" ]; then
  rm -f "$tmp"
  echo "Gateway wheel checksum mismatch: expected $GATEWAY_WHEEL_SHA256, got $got" >&2
  exit 1
fi
mv "$tmp" "$out"

python3 -m pip download --quiet --disable-pip-version-check --no-cache-dir \
  --require-hashes --no-deps --only-binary :all: \
  --platform manylinux2014_aarch64 --platform manylinux_2_17_aarch64 \
  --platform manylinux_2_28_aarch64 --platform manylinux_2_36_aarch64 \
  --python-version 3.13 --implementation cp \
  --dest "$dest/wheelhouse" -r "$reqs"
cp "$reqs" "$dest/gateway-requirements.txt"
echo "$out"
