#!/usr/bin/env bash
# Check built images: xz integrity, SHA256SUMS and the provenance manifest.
# Usage: verify-artifacts.sh <deploy dir>
set -euo pipefail
dir="${1:?usage: verify-artifacts.sh <deploy dir>}"
cd "$dir"

shopt -s nullglob
images=(*.img.xz)
if [ "${#images[@]}" -eq 0 ]; then
  echo "no .img.xz images in $dir" >&2
  exit 1
fi
for img in "${images[@]}"; do
  echo "== xz integrity: $img"
  xz -t "$img"
done

[ -f SHA256SUMS ] || { echo "SHA256SUMS missing" >&2; exit 1; }
sha256sum -c SHA256SUMS
for img in "${images[@]}"; do
  grep -q "  $img\$" SHA256SUMS || { echo "$img is not listed in SHA256SUMS" >&2; exit 1; }
done

manifest=notoryx-os-provenance.json
[ -f "$manifest" ] || { echo "$manifest missing" >&2; exit 1; }
python3 - "$manifest" "${images[@]}" <<'PY'
import hashlib, json, sys
manifest = json.load(open(sys.argv[1]))
for key in ("source_commit", "pigen_commit", "pigen_ref", "images", "hardware_validated"):
    if key not in manifest:
        sys.exit(f"provenance missing {key}")
if manifest["hardware_validated"] is not False:
    sys.exit("provenance must say hardware_validated: false for CI builds")
listed = {i["file"]: i["sha256"] for i in manifest["images"]}
for name in sys.argv[2:]:
    h = hashlib.sha256()
    with open(name, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    if listed.get(name) != h.hexdigest():
        sys.exit(f"provenance checksum mismatch for {name}")
print("provenance manifest matches images")
PY
echo "artifacts verified"
