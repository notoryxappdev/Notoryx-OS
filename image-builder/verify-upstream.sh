#!/usr/bin/env bash
# Confirm a pi-gen checkout is exactly the pinned commit and has no local changes.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=image-builder/config
source "$here/config"
dir="${1:?usage: verify-upstream.sh <pi-gen checkout>}"

head="$(git -C "$dir" rev-parse HEAD)"
if [ "$head" != "$PIGEN_COMMIT" ]; then
  echo "pi-gen commit mismatch: expected $PIGEN_COMMIT, found $head" >&2
  exit 1
fi
if [ -n "$(git -C "$dir" status --porcelain --untracked-files=no)" ]; then
  echo "pi-gen checkout has local changes to tracked files" >&2
  exit 1
fi
echo "pi-gen verified at $head ($PIGEN_REF)"
