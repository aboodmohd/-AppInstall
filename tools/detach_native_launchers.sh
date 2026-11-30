#!/usr/bin/env bash
# Called from native package removal scriptlets while helper files still exist.
# Never executes user-owned code as root: detach runs as each desktop user.
set -u
helper=/usr/lib/abood-appinstall/launch_monitor.py
[ -f "$helper" ] || exit 0
getent passwd | awk -F: '$3 >= 1000 && $7 !~ /(nologin|false)$/' |
while IFS=: read -r user _ _ _ _ home _; do
  [ -n "$user" ] && [ -d "$home" ] || continue
  runuser -u "$user" -- env XDG_DATA_HOME="$home/.local/share" \
    XDG_STATE_HOME="$home/.local/state" python3 "$helper" \
    --detach-launchers >/dev/null 2>&1 || true
done
