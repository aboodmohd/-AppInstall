#!/usr/bin/env bash
# Non-destructive KDE Plasma desktop acceptance on an existing session.
#
# Runs read-only checks and captures evidence into a directory. It never
# installs/removes packages, changes settings, logs out, suspends or reboots.
# Items that require a human looking at the screen are reported as OWNER.
#
# Usage: tools/ci_desktop_acceptance_kde.sh [--evidence DIR] [--no-screenshot]
# Exit: 0 all automated checks passed; 1 at least one failed; 2 wrong environment.
set -uo pipefail

root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
evidence=""
screenshot=1
while [ $# -gt 0 ]; do
  case "$1" in
    --evidence) evidence="${2:-}"; shift 2 ;;
    --no-screenshot) screenshot=0; shift ;;
    -h|--help) sed -n '2,9p' "$0"; exit 0 ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
done

case "${XDG_CURRENT_DESKTOP:-}" in
  *KDE*) ;;
  *) echo "Refusing: this acceptance runs only in a KDE Plasma session (found '${XDG_CURRENT_DESKTOP:-none}')." >&2; exit 2 ;;
esac
command -v python3 >/dev/null || { echo 'python3 is required.' >&2; exit 2; }

if [ -z "$evidence" ]; then
  evidence="$(mktemp -d "${TMPDIR:-/tmp}/appinstall-plasma-evidence.XXXXXXXX")"
fi
mkdir -p -- "$evidence"
evidence="$(cd -- "$evidence" && pwd)"
log="$evidence/run.log"
exec > >(tee -a "$log") 2>&1

echo "AppInstall Plasma acceptance: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
echo "Session: ${XDG_CURRENT_DESKTOP:-} ${XDG_SESSION_TYPE:-}  Evidence: $evidence"

python3 "$root/tools/desktop_probe.py" --evidence --output "$evidence/desktop-probe.json" ||
  { echo 'FAIL: desktop probe could not run'; exit 1; }

fail=0
check() { # name, condition command...
  local name="$1"; shift
  if "$@"; then printf 'PASS  %s\n' "$name"; else printf 'FAIL  %s\n' "$name"; fail=$((fail+1)); fi
}

python3 - "$evidence/desktop-probe.json" <<'PY'
import json, sys
probe = json.load(open(sys.argv[1]))
assert probe.get('schema') == 1, 'unexpected evidence schema'
assert probe['session']['desktop'] == 'KDE', probe['session']['desktop']
assert probe['appinstall']['record'], 'AppInstall package not detected'
bad = [mime for mime, value in probe['mime'].items()
       if value != 'io.github.aboodmohd.AppInstall.desktop']
assert not bad, 'MIME defaults not owned by AppInstall: ' + ', '.join(bad)
assert len(probe['mime']) == 9, len(probe['mime'])
assert probe['icons']['hicolor_icons'] == 8, probe['icons']
assert probe['services']['notifications_available'], 'notification service unavailable'
assert probe['services']['krunner_service_present'], 'KRunner service not running'
assert probe['display']['outputs'], 'no display scale detected'
print('PASS  session is KDE Plasma with a display at scale',
      ' '.join(f'{name}@{scale:g}x' for name, scale in probe['display']['outputs']))
print('PASS  nine MIME defaults point to AppInstall')
print('PASS  eight hicolor icons installed')
print('PASS  notification and KRunner services available')
print('INFO  FUSE:', probe['fuse'])
print('INFO  launchers:', probe['launchers'])
PY
[ $? -eq 0 ] || fail=$((fail+1))

if [ "$screenshot" -eq 1 ]; then
  manager="$root/manager_qml.py"
  [ -f "$manager" ] || manager=/usr/lib/abood-appinstall/manager_qml.py
  if [ ! -f "$manager" ]; then
    echo 'FAIL  Premium UI screenshot: manager_qml.py not found'
    fail=$((fail+1))
  else
    platform="${QT_QPA_PLATFORM:-}"
    if [ -z "$platform" ]; then
      if [ -n "${WAYLAND_DISPLAY:-}" ]; then platform=wayland; else platform=xcb; fi
    fi
    started=$(date +%s%N)
    APPINSTALL_DISABLE_UPDATE_TIMER=1 QT_QPA_PLATFORM="$platform" timeout 60 \
      python3 "$manager" --screenshot "$evidence/premium-ui.png" > "$evidence/screenshot.log" 2>&1
    rc=$?
    elapsed_ms=$(( ($(date +%s%N) - started) / 1000000 ))
    if [ $rc -eq 0 ] && [ -s "$evidence/premium-ui.png" ]; then
      printf 'PASS  Premium UI rendered on %s in %d ms (%s bytes)\n' \
        "$platform" "$elapsed_ms" "$(stat -c %s "$evidence/premium-ui.png")"
    else
      printf 'FAIL  Premium UI screenshot (rc=%d, %d ms); see %s\n' "$rc" "$elapsed_ms" "$evidence/screenshot.log"
      fail=$((fail+1))
    fi
  fi
fi

echo
echo 'OWNER confirmation required (cannot be automated here):'
python3 - "$evidence/desktop-probe.json" <<'PY'
import json, sys
for item in json.load(open(sys.argv[1]))['requires_owner_confirmation']:
    print('OWNER', item)
PY

echo
if [ "$fail" -eq 0 ]; then
  echo "RESULT: automated checks passed; owner confirmation still required."
  exit 0
fi
echo "RESULT: $fail automated check(s) failed."
exit 1
