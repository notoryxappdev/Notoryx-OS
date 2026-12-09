#!/usr/bin/env bash
# Install a NOTORYX Ops wheel into its own virtual environment.
# Usage: install-ops.sh <wheel> [prefix]   (prefix defaults to /opt/notoryx/ops)
# Runs inside the image chroot during the build, or on a dev machine for testing.
set -euo pipefail
wheel="${1:?usage: install-ops.sh <wheel> [prefix]}"
prefix="${2:-/opt/notoryx/ops}"
[ -f "$wheel" ] || { echo "wheel not found: $wheel" >&2; exit 1; }
case "$(basename "$wheel")" in
  notoryx_ops-*.whl) ;;
  *) echo "not a NOTORYX Ops wheel: $wheel" >&2; exit 1 ;;
esac

rm -rf "${prefix:?}/venv"
mkdir -p "$prefix/wheels"
cp "$wheel" "$prefix/wheels/"
python3 -m venv "$prefix/venv"
"$prefix/venv/bin/python" -m pip install --quiet --disable-pip-version-check --no-cache-dir \
  "$prefix/wheels/$(basename "$wheel")"
"$prefix/venv/bin/notoryx-ops" --version
