#!/usr/bin/env bash
# Source checks for NOTORYX OS. Runs locally and in CI.
set -euo pipefail

cd "$(dirname "$0")/.."
fail=0

echo "== shell syntax"
while IFS= read -r -d '' f; do
  bash -n "$f" || fail=1
done < <(find . -name '*.sh' -not -path './work/*' -not -path './.git/*' -print0)

if command -v shellcheck >/dev/null 2>&1; then
  echo "== shellcheck"
  find . -name '*.sh' -not -path './work/*' -not -path './.git/*' -print0 \
    | xargs -0 -r shellcheck -x || fail=1
else
  echo "shellcheck not installed, skipping"
fi

echo "== python compile"
python3 -m compileall -q -x '/(work|\.git)/' . || fail=1

echo "== json"
while IFS= read -r -d '' f; do
  python3 -m json.tool "$f" >/dev/null || { echo "bad json: $f"; fail=1; }
done < <(find . -name '*.json' -not -path './work/*' -not -path './.git/*' -print0)

if command -v systemd-analyze >/dev/null 2>&1 && compgen -G 'systemd/*.service' >/dev/null; then
  echo "== systemd units"
  for u in systemd/*.service; do
    # Units point at paths that only exist on the image, so only report syntax problems.
    out=$(systemd-analyze verify "$u" 2>&1 || true)
    if grep -qiE 'unknown (key|section)|failed to parse|invalid' <<<"$out"; then
      echo "$out"; fail=1
    fi
  done
fi

if compgen -G 'tests/test_*.py' >/dev/null; then
  echo "== pytest"
  python3 -m pytest -q || fail=1
fi

for t in tests/test-*.sh; do
  [ -e "$t" ] || continue
  echo "== $t"
  bash "$t" || fail=1
done

if [ "$fail" -ne 0 ]; then
  echo "source check FAILED"
  exit 1
fi
echo "source check passed"
