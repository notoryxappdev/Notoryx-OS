#!/usr/bin/env bash
# Smoke test: install NOTORYX components into a throwaway rootfs and check the result.
set -euo pipefail
repo="$(cd "$(dirname "$0")/.." && pwd)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }

mkdir -p "$tmp/root"
NOTORYX_SOURCE_COMMIT=test123 "$repo/image-builder/install-rootfs.sh" "$tmp/root" >/dev/null
# Second run must also succeed (idempotent).
NOTORYX_SOURCE_COMMIT=test123 "$repo/image-builder/install-rootfs.sh" "$tmp/root" >/dev/null

r="$tmp/root"
for f in opt/notoryx/dashboard/server.py opt/notoryx/services/radio/supervisor.py \
         etc/notoryx/profile.json etc/notoryx/build-info etc/systemd/system/notoryx-dashboard.service; do
  [ -f "$r/$f" ] || fail "missing $f"
done
[ -d "$r/var/lib/notoryx" ] || fail "missing /var/lib/notoryx"
cmp -s "$repo/config/nftables.conf" "$r/etc/nftables.conf" || fail "firewall config not installed"
[ -f "$r/etc/notoryx/firewall.d/README" ] || fail "firewall.d not installed"
grep -q 'systemctl enable nftables.service' "$repo/image-builder/stage-notoryx/00-install/01-run-chroot.sh" \
  || fail "firewall not enabled in the image"
grep -qx nftables "$repo/image-builder/stage-notoryx/00-install/00-packages" || fail "nftables package missing"
[ "$(readlink "$r/etc/systemd/system/multi-user.target.wants/notoryx-dashboard.service")" = /etc/systemd/system/notoryx-dashboard.service ] \
  || fail "dashboard not enabled"
wants=$(find "$r/etc/systemd/system/multi-user.target.wants" -mindepth 1 | wc -l)
[ "$wants" -eq 2 ] || fail "only the dashboard and first boot may be enabled, found $wants"
[ "$(readlink "$r/etc/systemd/system/multi-user.target.wants/notoryx-firstboot.service")" = /etc/systemd/system/notoryx-firstboot.service ] \
  || fail "first boot service not enabled"
# Secure first boot: key-only SSH rule sorts before cloud-init's 50-cloud-init.conf.
dropin="$r/etc/ssh/sshd_config.d/10-notoryx.conf"
[ -f "$dropin" ] || fail "SSH key-only rule not installed"
for want in "PasswordAuthentication no" "KbdInteractiveAuthentication no" "PermitRootLogin no" "AuthenticationMethods publickey"; do
  grep -qx "$want" "$dropin" || fail "SSH rule missing: $want"
done
[ "$(printf '%s\n' 10-notoryx.conf 50-cloud-init.conf | LC_ALL=C sort | head -1)" = 10-notoryx.conf ] || fail "SSH rule must sort first"
[ -x "$r/usr/local/sbin/notoryx-setup" ] || fail "notoryx-setup not installed"
[ -x "$r/etc/update-motd.d/60-notoryx-setup" ] || fail "login reminder not installed"
[ -f "$r/opt/notoryx/services/firstboot/core.py" ] || fail "first boot module not installed"
[ -f "$r/opt/notoryx/docs/FIRST-BOOT.md" ] || fail "first boot guide not installed"
grep -q '^After=.*cloud-init-network.service' "$r/etc/systemd/system/notoryx-firstboot.service" || fail "first boot must wait for Imager accounts"
grep -q '^After=.*userconfig.service' "$r/etc/systemd/system/notoryx-firstboot.service" && fail "ordering loop with the console wizard"
grep -q '^Before=.*ssh.service' "$r/etc/systemd/system/notoryx-firstboot.service" || fail "first boot must run before SSH"
grep -q '^Before=.*notoryx-dashboard.service' "$r/etc/systemd/system/notoryx-firstboot.service" || fail "first boot must run before the dashboard"
[ -f "$r/etc/systemd/system/notoryx-ops-demo.service" ] || fail "ops demo unit not installed"
[ -e "$r/etc/systemd/system/multi-user.target.wants/notoryx-ops-demo.service" ] && fail "ops demo must not be enabled"
[ -f "$r/etc/systemd/system/notoryx-radio.service" ] || fail "radio unit not installed"
[ -e "$r/etc/systemd/system/multi-user.target.wants/notoryx-radio.service" ] && fail "radio service must not be enabled"
[ -x "$r/usr/local/sbin/notoryx-radio-assign" ] || fail "radio assign tool not installed"
[ -x "$r/usr/local/sbin/notoryx-dashboard-passwd" ] || fail "dashboard password tool not installed"
[ -f "$r/etc/systemd/system/notoryx-gateway.service" ] || fail "gateway unit not installed"
[ -e "$r/etc/systemd/system/multi-user.target.wants/notoryx-gateway.service" ] && fail "gateway must not be enabled"
[ -x "$r/usr/local/sbin/notoryx-gateway-preflight" ] || fail "gateway preflight not installed"
cmp -s "$repo/config/gateway.toml" "$r/etc/notoryx/gateway.toml" || fail "gateway settings not installed"
grep -qE '^\[adapters\.' "$r/etc/notoryx/gateway.toml" && fail "image must ship with no Gateway radios configured"
echo '# operator edit' >> "$r/etc/notoryx/gateway.toml"
NOTORYX_SOURCE_COMMIT=test123 "$repo/image-builder/install-rootfs.sh" "$r" >/dev/null
grep -q '^# operator edit$' "$r/etc/notoryx/gateway.toml" || fail "reinstall overwrote the operator's gateway settings"
grep -q '^ExecStartPre=/usr/local/sbin/notoryx-gateway-preflight ' "$r/etc/systemd/system/notoryx-gateway.service" \
  || fail "gateway unit must run the preflight"
grep -q '^IPAddressDeny=any$' "$r/etc/systemd/system/notoryx-gateway.service" || fail "gateway unit must deny internet access"
[ -f "$repo/image-builder/stage-notoryx/02-gateway/01-run-chroot.sh" ] || fail "gateway image stage missing"
grep -q 'systemctl enable' "$repo/image-builder/stage-notoryx/02-gateway/01-run-chroot.sh" && fail "gateway stage must not enable the service"
a="$r/etc/notoryx/dashboard-auth.json"
[ "$(stat -c %a "$a" 2>/dev/null || stat -f %Lp "$a")" = 600 ] || fail "dashboard auth file must be 0600"
python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); assert d=={"schema":1,"password":None}, d' "$a" \
  || fail "image must ship with no dashboard password"
grep -q '^LoadCredential=dashboard-auth:/etc/notoryx/dashboard-auth.json$' "$r/etc/systemd/system/notoryx-dashboard.service" \
  || fail "dashboard unit must load the auth credential"
grep -q '^NOTORYX_SOURCE_COMMIT=test123$' "$r/etc/notoryx/build-info" || fail "build-info commit"
grep -q '^NOTORYX_HARDWARE_VALIDATED=no$' "$r/etc/notoryx/build-info" || fail "build-info validation flag"
find "$r/opt/notoryx" -name '__pycache__' | grep -q . && fail "caches copied"
find "$r/opt/notoryx" -name 'test_*' | grep -q . && fail "tests copied"

# The installed tree must import and serve on its own.
(cd "$r/opt/notoryx" && PYTHONPATH=. python3 -c 'import dashboard.server, services.radio.supervisor, services.radio.service, services.radio.assign, dashboard.passwd, services.gateway.preflight') || fail "installed modules do not import"

# Safety: refuse empty, missing and the live root.
"$repo/image-builder/install-rootfs.sh" "" >/dev/null 2>&1 && fail "accepted empty target"
"$repo/image-builder/install-rootfs.sh" "$tmp/nope" >/dev/null 2>&1 && fail "accepted missing target"
"$repo/image-builder/install-rootfs.sh" / >/dev/null 2>&1 && fail "accepted /"

# verify-upstream rejects a checkout at the wrong commit.
git -C "$tmp" init -q up && git -C "$tmp/up" -c user.email=t@t -c user.name=t commit -q --allow-empty -m x
"$repo/image-builder/verify-upstream.sh" "$tmp/up" >/dev/null 2>&1 && fail "verify-upstream accepted wrong commit"

# verify-artifacts: good set passes, tampered image fails.
d="$tmp/deploy"; mkdir -p "$d"
printf 'notoryx test image' | xz -c > "$d/notoryx-os-test-lite.img.xz"
(cd "$d" && sha256sum notoryx-os-test-lite.img.xz > SHA256SUMS)
sum=$(cut -d' ' -f1 "$d/SHA256SUMS")
cat > "$d/notoryx-os-provenance.json" <<JSON
{"source_commit":"x","pigen_commit":"y","pigen_ref":"z","hardware_validated":false,
 "images":[{"file":"notoryx-os-test-lite.img.xz","sha256":"$sum"}]}
JSON
"$repo/image-builder/verify-artifacts.sh" "$d" >/dev/null || fail "verify-artifacts rejected a good set"
printf 'tampered' | xz -c > "$d/notoryx-os-test-lite.img.xz"
"$repo/image-builder/verify-artifacts.sh" "$d" >/dev/null 2>&1 && fail "verify-artifacts accepted a tampered image"

echo "rootfs smoke test passed"
