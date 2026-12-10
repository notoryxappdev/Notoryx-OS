#!/usr/bin/env bash
# Firewall checks: rule content, syntax, and loading it in a throwaway network namespace.
set -euo pipefail
repo="$(cd "$(dirname "$0")/.." && pwd)"
conf="$repo/config/nftables.conf"
fail() { echo "FAIL: $*" >&2; exit 1; }

# Content rules that must always hold.
grep -q 'chain input {' "$conf" || fail "no input chain"
[ "$(grep -c 'policy drop;' "$conf")" -eq 2 ] || fail "input and forward must default to drop"
grep -q 'tcp dport 22 ' "$conf" || fail "SSH must stay reachable"
grep -q 'udp dport 5353 accept' "$conf" || fail "mDNS must be allowed"
grep -qE 'dport (8788|8484)' "$conf" && fail "dashboard and Ops are localhost only; do not open them"

if ! command -v nft >/dev/null 2>&1 || ! sudo -n true 2>/dev/null; then
  echo "nft or passwordless sudo missing, skipping firewall load test"
  exit 0
fi

tmp="$(mktemp -d)"
ns="notoryx-fw-$$"
cleanup() { sudo ip netns del "$ns" 2>/dev/null || true; rm -rf "$tmp"; }
trap cleanup EXIT
sed "s|/etc/notoryx/firewall.d|$tmp/fw.d|" "$conf" > "$tmp/nftables.conf"
mkdir "$tmp/fw.d"

# Empty extras folder, then one extra rule file.
sudo nft -c -f "$tmp/nftables.conf" || fail "ruleset does not parse with an empty extras folder"
echo 'tcp dport 1883 accept' > "$tmp/fw.d/50-example.nft"
sudo nft -c -f "$tmp/nftables.conf" || fail "ruleset does not parse with an extra rule file"

# Load it for real in an isolated network namespace and read it back.
sudo ip netns add "$ns"
sudo ip netns exec "$ns" nft -f "$tmp/nftables.conf" || fail "ruleset does not load"
listed="$(sudo ip netns exec "$ns" nft list chain inet notoryx input)"
grep -q 'policy drop' <<<"$listed" || fail "loaded input chain is not default drop"
grep -q 'tcp dport 1883 accept' <<<"$listed" || fail "extra rule file was not included"
grep -q 'tcp dport 22' <<<"$listed" || fail "loaded ruleset lost SSH"
echo "firewall test passed"
