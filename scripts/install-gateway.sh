#!/usr/bin/env bash
# Install NOTORYX Gateway and its locked client libraries into a virtual environment.
# Usage: install-gateway.sh <dir from fetch-gateway.sh> [prefix]   (prefix defaults to /opt/notoryx/gateway)
# Installs offline from the fetched files only. Runs inside the image chroot during
# the build, or on a test machine.
set -euo pipefail
src="${1:?usage: install-gateway.sh <fetched dir> [prefix]}"
prefix="${2:-/opt/notoryx/gateway}"
shopt -s nullglob
wheels=("$src"/notoryx_gateway-*-py3-none-any.whl)
[ "${#wheels[@]}" -eq 1 ] || { echo "expected one Gateway wheel in $src" >&2; exit 1; }
[ -f "$src/gateway-requirements.txt" ] || { echo "missing $src/gateway-requirements.txt" >&2; exit 1; }
[ -d "$src/wheelhouse" ] || { echo "missing $src/wheelhouse" >&2; exit 1; }

rm -rf "${prefix:?}/venv"
mkdir -p "$prefix"
python3 -m venv "$prefix/venv"
pip=("$prefix/venv/bin/python" -m pip --disable-pip-version-check --no-cache-dir --quiet)
"${pip[@]}" install --no-index --find-links "$src/wheelhouse" --require-hashes --only-binary :all: \
  -r "$src/gateway-requirements.txt"
"${pip[@]}" install --no-index --no-deps "${wheels[0]}"
"$prefix/venv/bin/python" -c 'import meshcore, meshtastic, notoryx_gateway'
"$prefix/venv/bin/python" -m notoryx_gateway --version
