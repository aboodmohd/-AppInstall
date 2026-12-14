# M4 owner acceptance on a physical CachyOS KDE device

Executed by the owner, one operation at a time. Every step is gated on your
approval. Record each result as **PASS**, **FAIL** or **NOT TESTED**.

Candidate: the exact approved `v1.10.4` commit. Never mix files from another
commit.

## Ground rules

- Destructive failure injection, interrupted transactions and rollback are
  **only** run in disposable hosted environments; never on this device.
- Disposable signing keys and test trust state are **isolated** from production.
  Never sign a temporary test release with your production key.
- Never install a portable candidate over an existing native package.
- Keep at least 3 GiB free at all times.
- No step runs without your explicit approval.

## Backend isolation reality

Changing `HOME` and `XDG_*` for one process is **not** enough to isolate
Podman, Distrobox, Flatpak or the KDE session:

- Podman keeps storage in `~/.local/share/containers`, configuration in
  `~/.config/containers`, sockets in `$XDG_RUNTIME_DIR` and talks to the
  systemd user manager over the session D-Bus.
- Distrobox wraps Podman and keeps its own data under `~/.local/share`.
- Flatpak uses system and user installations and asks over the session D-Bus
  and portals; `XDG_DATA_HOME` alone does not redirect them.
- Dolphin, KRunner and the taskbar belong to the running KDE session and read
  that session's real XDG directories and D-Bus.

So environment-variable isolation covers AppInstall's own file state and
trust state, but not real container or desktop integration. For those, the
options are a **separate test user account** (only with your approval) or
accepting that the integration test touches the real session. Verify what is
actually in use:

```bash
podman info --format 'graphRoot={{.Store.GraphRoot}} runRoot={{.Store.RunRoot}}'
flatpak --installations
echo "DBUS_SESSION_BUS_ADDRESS=$DBUS_SESSION_BUS_ADDRESS XDG_RUNTIME_DIR=$XDG_RUNTIME_DIR"
loginctl show-user "$USER" -p State -p Display -p SessionType
```

Record: graphRoot ______ runRoot ______ flatpak installs ______ session ______

## Step 0 — Detect the existing installation

```bash
command -v pacman >/dev/null && pacman -Q abood-appinstall; true
command -v dpkg-query >/dev/null && dpkg-query -W -f='${Status} ${Version}\n' abood-appinstall; true
command -v rpm >/dev/null && rpm -q abood-appinstall; true
[ -e ~/.local/bin/abood-appinstall ] && sed -n 's/^VERSION="\(.*\)"/portable \1/p' ~/.local/bin/abood-appinstall; true
```

Result: ______________________ (native / portable / none)

- **Native package present:** do not run `install-user.sh` against your real
  home. Use the isolated profile below.
- **Portable present:** do not replace it during testing; use the isolated profile.
- **None:** the isolated profile is still recommended for the candidate.

## Step 1 — Backup with verification

```bash
stamp=$(date +%Y%m%d-%H%M); backup="$HOME/appinstall-m4-backup-$stamp"
mkdir -m700 "$backup"
paths=()
for p in .local/share/appinstall .local/state/appinstall .config/mimeapps.list \
         .local/bin/abood-appinstall .local/bin/abood-appinstall-uninstall \
         .local/share/applications .local/share/appinstall-apps; do
  [ -e "$HOME/$p" ] && paths+=("$p")
done
printf 'backing up:\n'; printf '  %s\n' "${paths[@]}"
tar -C "$HOME" -czf "$backup/user-state.tar.gz" "${paths[@]}"
```

The command must exit 0. Missing optional paths are skipped explicitly above;
a tar failure stops the procedure. Verify:

```bash
tar -tzf "$backup/user-state.tar.gz" >/dev/null && echo 'archive readable'
for p in "${paths[@]}"; do tar -tzf "$backup/user-state.tar.gz" | grep -qx -- "$p" || echo "MISSING $p"; done
sha256sum "$backup/user-state.tar.gz"
```

Every listed path must appear; no `MISSING` line is allowed.

## Step 2 — Disk, memory and temperature baseline

```bash
require_space() { # path
  local avail
  avail=$(df --output=avail -k "$1" | tail -1)
  if (( avail < 3145728 )); then
    echo "STOP: less than 3 GiB free on $1 ($((avail/1024)) MiB)"
    return 1
  fi
  echo "space ok on $1: $((avail/1024)) MiB free"
}
# /tmp is RAM-backed on this device: keep every extracted tree, GPG home and
# package fixture on disk-backed root storage instead.
mkdir -p "$HOME/.cache"
work=$(mktemp -d "$HOME/.cache/appinstall-m4.XXXXXX"); chmod 700 "$work"
echo "$work" > "$HOME/.cache/appinstall-m4.path"
echo "disk-backed work directory: $work"
declare -f require_space > "$work/require-space.sh"
require_space "$HOME"
df -h / /home; free -h; podman system df 2>/dev/null; sensors 2>/dev/null | head; uptime
```

Record: free ______ podman storage ______ load ______ temp ______

Run `require_space "$HOME"` before every later operation that writes files. Never place extracted archives, GPG homes or package fixtures in `/tmp` on this device.

## Step 3 — Exact-commit candidate

```bash
source "$work/require-space.sh"
require_space "$work"
candidate=$(mktemp -d "$work/appinstall-candidate.XXXXXX"); chmod 700 "$candidate"
git clone --branch release/v1.10.4 https://github.com/aboodmohd/-AppInstall "$candidate/repo"
git -C "$candidate/repo" rev-parse HEAD          # must equal the approved commit
bash "$candidate/repo/tools/build_portable.sh" "$candidate/dist"
sha256sum "$candidate"/dist/appinstall-1.10.4-portable.tar.gz
```

Approved commit: ______________________  Archive SHA-256: ______________________

**Stop here for your approval before installing anything.**

## Step 4 — Isolated candidate profile (no production trust changes)

```bash
source "$work/require-space.sh"
require_space "$work"
test_home=$(mktemp -d "$work/appinstall-owner-test.XXXXXX"); chmod 700 "$test_home"
echo "$test_home" > "$work/test-home.path"
mkdir -p "$candidate/extracted"
tar -xzf "$candidate/dist/appinstall-1.10.4-portable.tar.gz" -C "$candidate/extracted"
cd "$candidate/extracted/appinstall-1.10.4"
HOME=$test_home XDG_DATA_HOME=$test_home/data XDG_CONFIG_HOME=$test_home/config \
XDG_STATE_HOME=$test_home/state XDG_CACHE_HOME=$test_home/cache \
bash ./install-user.sh
```

The isolated profile cannot shadow your native package: its `~/.local/bin` is
under a temporary directory, not in your `PATH`. If the installer warns about
an existing native package, continue only inside this isolated profile.

This is a manual source install: it is not authenticated and records no trust
floor. Production state is untouched. Confirm:

```bash
test_home=$(cat "$work/test-home.path")
ls "$test_home/state/appinstall" 2>/dev/null || echo 'no trust state created'
HOME=$test_home XDG_DATA_HOME=$test_home/data XDG_CONFIG_HOME=$test_home/config \
XDG_STATE_HOME=$test_home/state "$test_home/.local/bin/abood-appinstall" --version
```

Expected: `appinstall 1.10.4`.

Do **not** test signed updates on this device: the candidate trusts only your
production key, and you must not sign temporary test releases with it. Signed
update, interruption and rollback evidence comes from the hosted disposable
runs.

## Step 4b — Verify legacy directory migration without touching production

> Do not execute this step as written during physical acceptance. It is retained only as a record of the isolated-copy method; the short checklist in M4_OWNER_CHECKLIST.md replaces it.

The candidate migrates launcher data into `appinstall-apps/launchers` on
registration. Verify it on a **copy**, with every recorded absolute path
rewritten to the copy, then prove production is byte-identical.
The 1.6 GiB container homes and the Flatpak applications are not copied.

```bash
source "$work/require-space.sh"
require_space "$HOME"
find ~/.local/share/appinstall ~/.local/share/applications ~/.local/state/appinstall \
  -type f -print0 2>/dev/null | sort -z | xargs -0 sha256sum > "$work/production-before.sha256"
mig_home=$(mktemp -d "$work/appinstall-migration.XXXXXX"); chmod 700 "$mig_home"
mkdir -p "$mig_home/data" "$mig_home/state"
# Exclude containers/ (1.6 GiB of homes) - migration only needs manager data.
tar -C ~/.local/share --exclude='appinstall/containers' -cf - appinstall \
  | tar -C "$mig_home/data" -xf -
cp -a ~/.local/share/applications "$mig_home/data/" 2>/dev/null || true
[ -d ~/.local/state/appinstall ] && cp -a ~/.local/state/appinstall "$mig_home/state/"
```

Rewrite the copied records so no copied path still points at your real home:

```bash
python3 - "$mig_home" <<'REWRITE'
import json, sys
from pathlib import Path
home = Path.home(); copy = Path(sys.argv[1]).resolve()
def rewrite(value):
    if isinstance(value, str):
        return value.replace(str(home), str(copy))
    if isinstance(value, list):
        return [rewrite(item) for item in value]
    if isinstance(value, dict):
        return {key: rewrite(item) for key, item in value.items()}
    return value
for name in (copy/'data/appinstall/launchers.json', copy/'data/appinstall/deployment.json'):
    if name.is_file():
        name.write_text(json.dumps(rewrite(json.loads(name.read_text()))))
print('copied records now point at', copy)
REWRITE
```

Run the candidate registration only in the copy:

```bash
cd "$candidate/extracted/appinstall-1.10.4"
HOME=$mig_home XDG_DATA_HOME=$mig_home/data XDG_CONFIG_HOME=$mig_home/config \
XDG_STATE_HOME=$mig_home/state XDG_CACHE_HOME=$mig_home/cache bash ./install-user.sh
# If it warns about the native package, continue only inside the copy.
ls "$mig_home/data/appinstall-apps/launchers" 2>/dev/null | head
```

Then prove production is unchanged:

```bash
find ~/.local/share/appinstall ~/.local/share/applications ~/.local/state/appinstall \
  -type f -print0 2>/dev/null | sort -z | xargs -0 sha256sum > "$work/production-after.sha256"
diff "$work/production-before.sha256" "$work/production-after.sha256" && echo 'PASS: production data unchanged'
```

Expected: the copy gains standalone launchers and the diff prints nothing.

## Step 5 — Tiny trusted test packages

```bash
source "$work/require-space.sh"
require_space "$work"
packages=$(mktemp -d "$work/appinstall-owner-packages.XXXXXX"); chmod 700 "$packages"
echo "$packages" > "$work/packages.path"
bash tools/owner_test_packages.sh "$packages"
du -sh "$packages"; df -h "$work"
```

The script installs nothing and reports `NOT TESTED` for missing host tools
(for example `rpmbuild`). Test one format per step, verifying name, icon,
destination, launcher, update check and uninstall before the next:

```bash
test_home=$(cat "$work/test-home.path"); packages=$(cat "$work/packages.path")
HOME=$test_home XDG_DATA_HOME=$test_home/data XDG_CONFIG_HOME=$test_home/config \
XDG_STATE_HOME=$test_home/state "$test_home/.local/bin/abood-appinstall" "$packages/<package>"
```

Before any DEB/RPM container test:

```bash
require_space "$HOME"; podman system df 2>/dev/null
```

If less than 3 GiB would remain free, skip the container formats and record
**NOT TESTED (insufficient disk)**. Real Flatpak installation is skipped unless
a runtime is already installed; the local `.flatpak` preview is used instead.

## Step 6 — Desktop integration against v1.10.4

> Do not execute this step as written during physical acceptance: it temporarily replaces your production desktop entry. Use M4_OWNER_CHECKLIST.md instead.

Integration must run against the candidate, not your existing stable install.
The candidate lives in the isolated profile, so its desktop entry is not in the
session's XDG directories. With your explicit approval, register it temporarily:

```bash
test_home=$(cat "$work/test-home.path")
apps=~/.local/share/applications; entry=$apps/io.github.aboodmohd.AppInstall.desktop
mkdir -p ~/appinstall-m4-backup-$(date +%Y%m%d-%H%M)
backup=$(ls -d ~/appinstall-m4-backup-* | tail -1)
cp -a "$entry" "$backup/" 2>/dev/null || true
cp -a ~/.config/mimeapps.list "$backup/" 2>/dev/null || true
sed "s#^Exec=.*#Exec=$test_home/.local/bin/abood-appinstall %F#" \
  "$test_home/data/applications/io.github.aboodmohd.AppInstall.desktop" > "$entry"
update-desktop-database "$apps"; kbuildsycoca6 --noincremental 2>/dev/null || true
grep -m1 '^Exec=' "$entry"; "$test_home/.local/bin/abood-appinstall" --version
```

The printed `Exec` must point into the temporary profile and the version must
be 1.10.4. Then test one surface at a time:

| Surface | One action | Result |
|---|---|---|
| Dolphin | Right-click a fixture → Open With → AppInstall | |
| KRunner | Type AppInstall and launch it | |
| Taskbar | Check window grouping while the manager runs | |
| Desktop menu | Launch AppInstall from the menu | |

Restore immediately afterwards:

```bash
backup=$(ls -d ~/appinstall-m4-backup-* | tail -1)
cp -a "$backup/io.github.aboodmohd.AppInstall.desktop" ~/.local/share/applications/ 2>/dev/null || \
  rm -f ~/.local/share/applications/io.github.aboodmohd.AppInstall.desktop
cp -a "$backup/mimeapps.list" ~/.config/mimeapps.list 2>/dev/null || true
update-desktop-database ~/.local/share/applications; kbuildsycoca6 --noincremental 2>/dev/null || true
```

## Step 7 — Bounded, Wayland-compatible measurements

No `xdotool`: it is X11-only and unbounded. Window readiness and RSS
stabilization are recorded **separately**:

```bash
test_home=$(cat "$work/test-home.path")
start=$(date +%s%N)
HOME=$test_home XDG_DATA_HOME=$test_home/data XDG_CONFIG_HOME=$test_home/config \
XDG_STATE_HOME=$test_home/state "$test_home/.local/bin/abood-appinstall" --manage \
  >"$work/owner-manage.log" 2>&1 &
pid=$!
echo "start watch: $(date +%T)  (note the second the window appears)"
last=0; stable=0; deadline=$((SECONDS + 60))
while (( SECONDS < deadline )); do
  rss=$(awk '/VmRSS/{print $2}' "/proc/$pid/status" 2>/dev/null) || break
  [ -n "$rss" ] || break
  if [ "$rss" -eq "$last" ]; then stable=$((stable+1)); else stable=0; fi
  last=$rss
  (( stable >= 5 )) && break
  sleep 0.2
done
echo "RSS stabilized: $(( ($(date +%s%N) - start) / 1000000 )) ms, RSS ${last} kB"
echo "window appeared at (owner-observed): __________"
sleep 10
ps -o pid,rss,%cpu,nlwp,cmd -p "$pid"
sensors 2>/dev/null | grep -iE 'edge|tctl|Tdie'
kill "$pid"
```

- `RSS stabilized` is automated and bounded; it does **not** prove the window
  is ready.
- Window readiness is the owner-observed time you write down, which works on
  Wayland.
- If `kdotool` is already installed, `kdotool search --name AppInstall` can
  confirm the window; do not install it for this test.

Scripted QML readiness (offscreen, prints a load marker):

```bash
cd "$candidate/extracted/appinstall-1.10.4"
QT_QPA_PLATFORM=offscreen timeout 60s python3 manager_qml.py --smoke
```

Also measure one CLI run:

```bash
time "$test_home/.local/bin/abood-appinstall" --version
```

For installation speed, time one tiny-package install from the UI with a
stopwatch: ______ s.

## Step 8 — Owner-only session tests

Perform personally, one at a time, recording each result:

1. Theme: Breeze Light. 2. Theme: Breeze Dark.
3. Scaling 100 %. 4. Scaling 125 %. 5. Scaling 150 %. 6. Scaling 200 %.
7. Logout and login. 8. Reboot, reopen AppInstall. 9. Suspend and resume.

## Step 9 — Restoration

```bash
test_home=$(cat "$work/test-home.path" 2>/dev/null || true)
packages=$(cat "$work/packages.path" 2>/dev/null || true)
[ -n "${test_home:-}" ] && HOME=$test_home XDG_DATA_HOME=$test_home/data \
  XDG_CONFIG_HOME=$test_home/config XDG_STATE_HOME=$test_home/state \
  "$test_home/.local/bin/abood-appinstall-uninstall"
# OPTIONAL, only with your approval: remove only the directories this
# procedure created. Nothing is deleted by default.
# for dir in "${test_home:-}" "${packages:-}" "${candidate:-}"; do
#   [ -n "$dir" ] && [ "$dir" != "/" ] && rm -rf -- "$dir"
# done
# Only if something in your real profile changed:
# tar -C "$HOME" -xzf "$HOME/appinstall-m4-backup-<stamp>/user-state.tar.gz"
```

Your native package, managed applications, launchers, icons, registries, MIME
associations and trust state are untouched by the isolated profile. Never
delete files to "reset" an installation.

## Results

| Area | Result | Notes |
|---|---|---|
| Existing installation detected | | |
| Backend isolation verified | | |
| Backup verified | | |
| Candidate commit and checksum | | |
| Isolated profile install and version | | |
| AppImage fixture lifecycle | | |
| Flatpak preview | | |
| DEB fixture lifecycle | | |
| RPM fixture lifecycle | | |
| Dolphin / KRunner / taskbar / menu (v1.10.4) | | |
| RSS stabilization / window readiness / idle RAM / CPU / temperature | | |
| Theme and scaling | | |
| Logout / reboot / suspend | | |
| Disk usage after testing | | |
