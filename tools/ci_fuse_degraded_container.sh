#!/usr/bin/env bash
# Runs INSIDE a disposable privileged container with /dev/fuse attached.
# Driven by tools/ci_fuse_degraded.sh on a hosted runner. Never runs on the owner's host.
set -euo pipefail

repo=/repo
work=/work
mark="$work/mark.log"

apt-get update -qq
apt-get install -y -qq python3 fuse3 squashfs-tools sudo >/dev/null
# Deliberately no libfuse2 yet: FUSE3-only environment.
useradd -m tester
echo 'tester ALL=(ALL) NOPASSWD: ALL' >/etc/sudoers.d/tester
chmod 0440 /etc/sudoers.d/tester
chown root:root /usr/bin/fusermount3
chmod 4755 /usr/bin/fusermount3
chmod 777 "$work"

as_tester() {
  runuser -u tester -- env HOME="$1" XDG_DATA_HOME="$1/data" XDG_CONFIG_HOME="$1/config" \
    XDG_STATE_HOME="$1/state" XDG_CACHE_HOME="$1/cache" \
    APPINSTALL_APP_RUNTIME="$1/runtime" MARK_LOG="$mark" "${@:2}"
}

fresh_home() {
  rm -rf "$1"
  mkdir -p "$1/data" "$1/config"
  chown -R tester:tester "$1"
}

reset_mark() {
  : > "$mark"
  chmod 666 "$mark"
}

launch_entry() { # entry
  local entry=$1 home=$2 command
  command="$(sed -n 's/^Exec=//p' "$entry" | sed 's/ *%[fFuU]*$//')"
  reset_mark
  as_tester "$home" sh -c "$command" >/dev/null 2>&1 || true
  sleep 1
  grep -q 'PASS|--flag' "$mark"
}

echo '=== phase 1: FUSE3 only, no libfuse2 ==='
home="$work/home-fuse3"; fresh_home "$home"
verdict="$(as_tester "$home" python3 "$repo/fuse_probe.py" --strategy "$work/FuseMatrix.AppImage" || true)"
echo "fuse3-only verdict: $verdict"
test "$verdict" = extract
reset_mark
if as_tester "$home" "$work/FuseMatrix.AppImage" --flag; then
  grep -q 'PASS|--flag' "$mark" && echo 'FUSE3_ONLY_GENUINE_EXECUTION_PASS'
else
  echo 'FUSE3_ONLY_GENUINE_EXECUTION_BLOCKED (recorded, not a pass)'
fi
as_tester "$home" python3 "$repo/appimage_backend.py" "$work/FuseMatrix.AppImage" \
  "$home/Apps-extracted" --extract >/dev/null
launch_entry "$(ls "$home"/data/applications/appinstall-*.desktop | head -1)" "$home" &&
  echo 'FUSE3_ONLY_EXTRACTED_INSTALL_RUNS'

echo '=== phase 2: FUSE2 installed ==='
apt-get install -y -qq libfuse2 >/dev/null
home="$work/home-fuse2"; fresh_home "$home"
verdict="$(as_tester "$home" python3 "$repo/fuse_probe.py" --strategy "$work/FuseMatrix.AppImage" || true)"
echo "fuse2 verdict: $verdict"
test "$verdict" = fuse
as_tester "$home" python3 "$repo/appimage_backend.py" "$work/FuseMatrix.AppImage" \
  "$home/Apps-fuse" >/dev/null
fuse_spec="$(python3 -c 'import json,sys; r=json.load(open(sys.argv[1])); print(json.dumps(next(v for v in r.values() if not (v.get("runtime") or {}).get("appdir"))))' "$home/data/appinstall/launchers.json")"
entry="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["desktop"])' "$fuse_spec")"
wrapper="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["standalone_launcher"])' "$fuse_spec")"
launch_entry "$entry" "$home" && echo 'FUSE2_STANDARD_LAUNCH_RUNS'

echo '=== phase 3: FUSE becomes inaccessible ==='
as_tester "$home" python3 "$repo/integration.py" >/dev/null
chmod 000 /dev/fuse
reset_mark
as_tester "$home" "$wrapper" >"$work/blocked.out" 2>&1 || true
! grep -q 'PASS' "$mark"
! grep -q 'Traceback' "$work/blocked.out"
echo 'CHANGED_FUSE_NO_EXECUTION_PASS'
as_tester "$home" python3 "$repo/integration.py" --uninstall >/dev/null ||
  [ $? -eq 2 ]
test ! -e "$home/data/appinstall/launch_monitor.py"
if as_tester "$home" "$wrapper" >"$work/blocked-after.out" 2>&1; then
  echo 'FAIL: standalone wrapper unexpectedly succeeded without FUSE'; exit 1
fi
grep -q 'FUSE is unavailable' "$work/blocked-after.out"
! grep -q 'Traceback' "$work/blocked-after.out"
echo 'CHANGED_FUSE_STANDALONE_ACTIONABLE_REFUSAL_PASS'
as_tester "$home" env PYTHONPATH="$repo" python3 -P -c \
  'import appimage_backend, sys; appimage_backend.install(*sys.argv[1:], fallback=True, force=True)' \
  "$work/FuseMatrix.AppImage" "$home/Apps-extracted-2"
launch_entry "$(ls "$home"/data/applications/appinstall-*.desktop | grep -v "$(basename "$entry")" | head -1)" "$home" &&
  echo 'EXTRACTED_RUNS_WITHOUT_FUSE'
chmod 644 /dev/fuse

echo '=== phase 4: /dev/fuse absent (container-only device node) ==='
rm -f /dev/fuse
home="$work/home-absent"; fresh_home "$home"
verdict="$(as_tester "$home" python3 "$repo/fuse_probe.py" --strategy "$work/FuseMatrix.AppImage" || true)"
echo "absent verdict: $verdict"
test "$verdict" = extract
as_tester "$home" python3 "$repo/appimage_backend.py" "$work/FuseMatrix.AppImage" \
  "$home/Apps-extracted" --extract >/dev/null
launch_entry "$(ls "$home"/data/applications/appinstall-*.desktop | head -1)" "$home" &&
  echo 'ABSENT_DEVICE_EXTRACTED_INSTALL_RUNS'

echo 'FUSE_DEGRADED_MATRIX_COMPLETE'
