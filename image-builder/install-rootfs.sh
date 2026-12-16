#!/usr/bin/env bash
# Install NOTORYX OS components into a root filesystem.
# Usage: install-rootfs.sh <rootfs dir>
# Used by the pi-gen stage and by tests/test-rootfs.sh. Safe to run more than once.
set -euo pipefail

src="$(cd "$(dirname "$0")/.." && pwd)"
target="${1:-}"

if [ -z "$target" ]; then
  echo "usage: install-rootfs.sh <rootfs dir>" >&2
  exit 2
fi
if [ ! -d "$target" ]; then
  echo "rootfs directory does not exist: $target" >&2
  exit 2
fi
target="$(cd "$target" && pwd -P)"
if [ "$target" = "/" ]; then
  echo "refusing to install into the running system's root (/)" >&2
  exit 2
fi
for need in dashboard/server.py services/radio/contracts.py services/firstboot/core.py config/profile.json \
            config/sshd-notoryx.conf docs/FIRST-BOOT.md systemd/notoryx-dashboard.service systemd/notoryx-firstboot.service; do
  if [ ! -f "$src/$need" ]; then
    echo "missing source file: $need" >&2
    exit 1
  fi
done

copy_tree() { # copy a Python package without caches or tests
  local name="$1"
  rm -rf "${target:?}/opt/notoryx/$name"
  mkdir -p "$target/opt/notoryx/$name"
  (cd "$src/$name" && find . -type f -name '*.py' -print0) | while IFS= read -r -d '' f; do
    mkdir -p "$(dirname "$target/opt/notoryx/$name/$f")"
    install -m 0644 "$src/$name/$f" "$target/opt/notoryx/$name/$f"
  done
}

install -d -m 0755 "$target/opt/notoryx" "$target/etc/notoryx" "$target/var/lib/notoryx" \
  "$target/etc/systemd/system/multi-user.target.wants"
copy_tree dashboard
copy_tree services
install -m 0644 "$src/config/profile.json" "$target/etc/notoryx/profile.json"
# Firewall: default deny incoming. Enabled at boot by the image's chroot step.
install -m 0644 "$src/config/nftables.conf" "$target/etc/nftables.conf"
install -d -m 0755 "$target/etc/notoryx/firewall.d"
install -m 0644 "$src/config/firewall.d-README" "$target/etc/notoryx/firewall.d/README"
install -d -m 0755 "$target/usr/local/sbin"
install -m 0755 "$src/bin/notoryx-radio-assign" "$target/usr/local/sbin/notoryx-radio-assign"
install -m 0755 "$src/bin/notoryx-dashboard-passwd" "$target/usr/local/sbin/notoryx-dashboard-passwd"
install -m 0755 "$src/bin/notoryx-gateway-preflight" "$target/usr/local/sbin/notoryx-gateway-preflight"
install -m 0755 "$src/bin/notoryx-setup" "$target/usr/local/sbin/notoryx-setup"
# Secure first boot: SSH takes keys only, and a login reminder until setup is done.
install -d -m 0755 "$target/etc/ssh/sshd_config.d" "$target/etc/update-motd.d" "$target/opt/notoryx/docs"
install -m 0644 "$src/config/sshd-notoryx.conf" "$target/etc/ssh/sshd_config.d/10-notoryx.conf"
install -m 0755 "$src/config/motd-notoryx-setup" "$target/etc/update-motd.d/60-notoryx-setup"
install -m 0644 "$src/docs/FIRST-BOOT.md" "$target/opt/notoryx/docs/FIRST-BOOT.md"
# Gateway settings: no radios configured. Keep the operator's file on reinstall.
if [ ! -f "$target/etc/notoryx/gateway.toml" ]; then
  install -m 0644 "$src/config/gateway.toml" "$target/etc/notoryx/gateway.toml"
fi
# No dashboard password until the operator sets one; the dashboard stays locked.
if [ ! -f "$target/etc/notoryx/dashboard-auth.json" ]; then
  printf '{\n  "schema": 1,\n  "password": null\n}\n' > "$target/etc/notoryx/dashboard-auth.json"
fi
chmod 0600 "$target/etc/notoryx/dashboard-auth.json"

for unit in "$src"/systemd/*.service; do
  install -m 0644 "$unit" "$target/etc/systemd/system/$(basename "$unit")"
done
# Only the dashboard and the first boot checks start at boot. Everything else stays opt-in.
ln -sfn /etc/systemd/system/notoryx-dashboard.service \
  "$target/etc/systemd/system/multi-user.target.wants/notoryx-dashboard.service"
ln -sfn /etc/systemd/system/notoryx-firstboot.service \
  "$target/etc/systemd/system/multi-user.target.wants/notoryx-firstboot.service"

commit="${NOTORYX_SOURCE_COMMIT:-$(git -C "$src" rev-parse HEAD 2>/dev/null || echo unknown)}"
cat > "$target/etc/notoryx/build-info" <<INFO
NOTORYX_SOURCE_COMMIT=$commit
NOTORYX_BUILD_TIME=${NOTORYX_BUILD_TIME:-$(date -u +%Y-%m-%dT%H:%M:%SZ)}
NOTORYX_HARDWARE_VALIDATED=no
INFO
chmod 0644 "$target/etc/notoryx/build-info"
echo "NOTORYX components installed into $target"
