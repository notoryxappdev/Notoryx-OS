#!/usr/bin/env bash
# Build the NOTORYX OS ARM64 image with the pinned pi-gen.
# Needs Linux with Docker. On an ARM64 host it builds natively.
# Output: deploy/ with the .img.xz, SHA256SUMS and notoryx-os-provenance.json
set -euo pipefail

repo="$(cd "$(dirname "$0")/.." && pwd)"
here="$repo/image-builder"
work="${NOTORYX_WORK_DIR:-$repo/work}"
deploy="$repo/deploy"
# shellcheck source=image-builder/config
source "$here/config"
# shellcheck source=config/ops.env
source "$repo/config/ops.env"
# shellcheck source=config/gateway.env
source "$repo/config/gateway.env"

"$repo/scripts/check-source.sh"

rm -rf "$work"
mkdir -p "$work" "$deploy"
git clone --quiet --branch "$PIGEN_REF" --depth 1 "$PIGEN_REPO" "$work/pi-gen"
"$here/verify-upstream.sh" "$work/pi-gen"

stage="$work/pi-gen/stage-notoryx"
cp -R "$here/stage-notoryx" "$stage"
payload="$stage/00-install/files/notoryx"
mkdir -p "$payload/image-builder" "$payload/docs"
cp -R "$repo/bin" "$repo/dashboard" "$repo/services" "$repo/config" "$repo/systemd" "$payload/"
cp "$repo/docs/FIRST-BOOT.md" "$payload/docs/"
cp "$here/install-rootfs.sh" "$payload/image-builder/"
find "$payload" -name '__pycache__' -prune -exec rm -rf {} +
chmod +x "$stage/prerun.sh" "$stage/00-install/00-run.sh" "$stage/00-install/01-run-chroot.sh" "$payload/image-builder/install-rootfs.sh"

# NOTORYX Ops: pinned wheel, checksum checked before it goes into the image.
mkdir -p "$stage/01-ops/files"
"$repo/scripts/fetch-ops-wheel.sh" "$stage/01-ops/files" >/dev/null
cp "$repo/scripts/install-ops.sh" "$stage/01-ops/files/"
chmod +x "$stage/01-ops/00-run.sh" "$stage/01-ops/01-run-chroot.sh" "$stage/01-ops/files/install-ops.sh"

# NOTORYX Gateway: pinned wheel plus hash-locked client libraries, installed offline, not enabled.
mkdir -p "$stage/02-gateway/files"
"$repo/scripts/fetch-gateway.sh" "$stage/02-gateway/files/gateway" >/dev/null
cp "$repo/scripts/install-gateway.sh" "$stage/02-gateway/files/"
chmod +x "$stage/02-gateway/00-run.sh" "$stage/02-gateway/01-run-chroot.sh" "$stage/02-gateway/files/install-gateway.sh"
gateway_reqs_sha="$(sha256sum "$repo/config/gateway-requirements.txt" | cut -d' ' -f1)"

# Export only the NOTORYX image, not the plain Lite image from stage2.
touch "$work/pi-gen/stage2/SKIP_IMAGES"

source_commit="$(git -C "$repo" rev-parse HEAD)"
build_time="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
{
  echo "IMG_NAME=$IMG_NAME"
  echo "RELEASE=$RELEASE"
  echo "TARGET_HOSTNAME=$TARGET_HOSTNAME"
  echo "LOCALE_DEFAULT=$LOCALE_DEFAULT"
  echo "KEYBOARD_KEYMAP=$KEYBOARD_KEYMAP"
  echo "KEYBOARD_LAYOUT=\"$KEYBOARD_LAYOUT\""
  echo "TIMEZONE_DEFAULT=$TIMEZONE_DEFAULT"
  echo "FIRST_USER_NAME=$FIRST_USER_NAME"
  echo "ENABLE_SSH=$ENABLE_SSH"
  echo "DEPLOY_COMPRESSION=$DEPLOY_COMPRESSION"
  echo "COMPRESSION_LEVEL=$COMPRESSION_LEVEL"
  echo "STAGE_LIST=\"stage0 stage1 stage2 stage-notoryx\""
  echo "NOTORYX_SOURCE_COMMIT=$source_commit"
  echo "NOTORYX_BUILD_TIME=$build_time"
} > "$work/pi-gen/config"

(cd "$work/pi-gen" && PRESERVE_CONTAINER=0 ./build-docker.sh)

shopt -s nullglob
built=("$work"/pi-gen/deploy/*.img.xz)
if [ "${#built[@]}" -eq 0 ]; then
  echo "pi-gen produced no .img.xz" >&2
  exit 1
fi
cp "${built[@]}" "$deploy/"
for log in "$work"/pi-gen/deploy/*.info "$work"/pi-gen/deploy/build.log; do
  [ -f "$log" ] && cp "$log" "$deploy/"
done

cd "$deploy"
sha256sum ./*.img.xz | sed 's#  \./#  #' > SHA256SUMS
OPS_VERSION="$OPS_VERSION" OPS_WHEEL_SHA256="$OPS_WHEEL_SHA256" \
GATEWAY_VERSION="$GATEWAY_VERSION" GATEWAY_WHEEL_SHA256="$GATEWAY_WHEEL_SHA256" GATEWAY_REQS_SHA256="$gateway_reqs_sha" python3 - "$source_commit" "$PIGEN_REF" "$PIGEN_COMMIT" "$build_time" <<'PY'
import hashlib, json, os, sys
source_commit, ref, commit, build_time = sys.argv[1:5]
images = []
for name in sorted(f for f in os.listdir(".") if f.endswith(".img.xz")):
    h = hashlib.sha256()
    with open(name, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    images.append({"file": name, "bytes": os.path.getsize(name), "sha256": h.hexdigest()})
manifest = {
    "name": "NOTORYX OS",
    "architecture": "arm64",
    "board": "Raspberry Pi 4 Model B",
    "source_commit": source_commit,
    "pigen_ref": ref,
    "pigen_commit": commit,
    "build_time": build_time,
    "workflow_run": os.environ.get("GITHUB_RUN_ID"),
    "workflow_url": (f"{os.environ['GITHUB_SERVER_URL']}/{os.environ['GITHUB_REPOSITORY']}/actions/runs/{os.environ['GITHUB_RUN_ID']}"
                     if os.environ.get("GITHUB_RUN_ID") else None),
    "hardware_validated": False,
    "components": {
        "notoryx_ops": {"version": os.environ.get("OPS_VERSION"), "wheel_sha256": os.environ.get("OPS_WHEEL_SHA256")},
        "notoryx_gateway": {"version": os.environ.get("GATEWAY_VERSION"), "wheel_sha256": os.environ.get("GATEWAY_WHEEL_SHA256"),
                            "licence": "Apache-2.0", "requirements_sha256": os.environ.get("GATEWAY_REQS_SHA256"),
                            "enabled": False},
    },
    "images": images,
}
with open("notoryx-os-provenance.json", "w") as fh:
    json.dump(manifest, fh, indent=2)
    fh.write("\n")
PY
"$here/verify-artifacts.sh" "$deploy"
