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
- Keep at least 3 GiB free; this device has ~9.3 GiB free.
- No step runs without your explicit approval.

## Step 0 — Detect the existing installation

```bash
command -v pacman >/dev/null && pacman -Q abood-appinstall; true
command -v dpkg-query >/dev/null && dpkg-query -W -f='${Status} ${Version}\n' abood-appinstall; true
command -v rpm >/dev/null && rpm -q abood-appinstall; true
[ -e ~/.local/bin/abood-appinstall ] && sed -n 's/^VERSION="\(.*\)"/portable \1/p' ~/.local/bin/abood-appinstall; true
```

Result: ______________________ (native / portable / none)

- **Native package present:** use the isolated test profile below for the
  candidate. Do not run `install-user.sh` against your real home.
- **Portable present:** the candidate must not replace it during testing; use
  the isolated profile.
- **None:** the isolated profile is still recommended for the signed tests.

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

The command must exit 0. A missing optional path is skipped explicitly above;
a tar failure stops the procedure. Verify the archive:

```bash
tar -tzf "$backup/user-state.tar.gz" >/dev/null && echo 'archive readable'
for p in "${paths[@]}"; do tar -tzf "$backup/user-state.tar.gz" | grep -qx -- "$p" || echo "MISSING $p"; done
sha256sum "$backup/user-state.tar.gz"
```

Every listed path must appear; no `MISSING` line is allowed.

## Step 2 — Disk, memory and temperature baseline

```bash
df -h / /home; free -h; podman system df 2>/dev/null; sensors 2>/dev/null | head; uptime
```

Record free disk, container storage, idle load and temperature:

```text
free: ______  podman storage: ______  load: ______  temp: ______
```

## Step 3 — Exact-commit candidate

```bash
git clone --branch release/v1.10.4 https://github.com/aboodmohd/-AppInstall /tmp/appinstall-candidate
cd /tmp/appinstall-candidate
git rev-parse HEAD                    # must equal the approved commit
bash tools/build_portable.sh /tmp/appinstall-candidate/dist
sha256sum /tmp/appinstall-candidate/dist/appinstall-1.10.4-portable.tar.gz
```

Approved commit: ______________________  Archive SHA-256: ______________________

**Stop here for your approval before installing anything.**

## Step 4 — Isolated candidate profile (no production trust changes)

```bash
test_home=/tmp/appinstall-owner-test; rm -rf "$test_home"; mkdir -m700 "$test_home"
mkdir -p /tmp/appinstall-candidate/extracted
tar -xzf /tmp/appinstall-candidate/dist/appinstall-1.10.4-portable.tar.gz -C /tmp/appinstall-candidate/extracted
cd /tmp/appinstall-candidate/extracted/appinstall-1.10.4
HOME=$test_home XDG_DATA_HOME=$test_home/data XDG_CONFIG_HOME=$test_home/config \
XDG_STATE_HOME=$test_home/state XDG_CACHE_HOME=$test_home/cache \
bash ./install-user.sh
```

The isolated profile cannot shadow your native package: its `~/.local/bin` is
under `/tmp`, not in your `PATH`. If the installer warns about an existing
native package, continue only inside this isolated profile.

This is a manual source install: it is not authenticated and records no trust
floor. Production state is untouched. Confirm:

```bash
ls "$test_home/state/appinstall" 2>/dev/null || echo 'no production trust state touched'
HOME=$test_home XDG_DATA_HOME=$test_home/data XDG_CONFIG_HOME=$test_home/config \
XDG_STATE_HOME=$test_home/state "$test_home/.local/bin/abood-appinstall" --version
```

Expected: `appinstall 1.10.4`.

Do **not** test signed updates on this device: the candidate trusts only your
production key, and you must not sign temporary test releases with it. Signed
update, interruption and rollback evidence comes from the hosted disposable
runs (`Genuine FUSE execution and extracted fallback`, `Desktop upgrade`,
portable lifecycle jobs).

## Step 5 — Tiny trusted test packages

```bash
mkdir -p /tmp/appinstall-owner-test
bash tools/owner_test_packages.sh /tmp/appinstall-owner-test
du -sh /tmp/appinstall-owner-test
df -h /tmp
```

The script installs nothing and reports `NOT TESTED` for any missing host tool
(for example `rpmbuild`). Test one format per step, verifying name, icon,
destination, launcher, update check and uninstall before the next. Use the
isolated profile:

```bash
HOME=$test_home XDG_DATA_HOME=$test_home/data XDG_CONFIG_HOME=$test_home/config \
XDG_STATE_HOME=$test_home/state "$test_home/.local/bin/abood-appinstall" /tmp/appinstall-owner-test/<package>
```

For DEB/RPM the container backend needs Podman and storage. Check first:

```bash
podman system df 2>/dev/null; df -h /home
```

If less than 2 GiB would remain free, skip the container formats and record
**NOT TESTED (insufficient disk)**. Flatpak real installation is skipped unless
a runtime is already installed; the local `.flatpak` preview is used instead.

## Step 6 — Desktop integration

Use your existing installation for the session-wide surfaces:

| Surface | One action | Result |
|---|---|---|
| Dolphin | Right-click a fixture → Open With → AppInstall | |
| KRunner | Open KRunner, type AppInstall, launch it | |
| Taskbar | Open the manager and check window grouping | |
| Desktop menu | Launch AppInstall from the application menu | |

Optionally, with your approval, add the candidate's desktop entry temporarily to
your real profile, test it, then remove it and restore `mimeapps.list` from the
backup.

## Step 7 — Bounded, Wayland-compatible measurements

No `xdotool`: it is X11-only and unbounded. Measure time to a steady RSS state:

```bash
test_home=/tmp/appinstall-owner-test
start=$(date +%s%N)
HOME=$test_home XDG_DATA_HOME=$test_home/data XDG_CONFIG_HOME=$test_home/config \
XDG_STATE_HOME=$test_home/state "$test_home/.local/bin/abood-appinstall" --manage \
  >/tmp/owner-manage.log 2>&1 &
pid=$!
last=0; stable=0; deadline=$((SECONDS + 60))
while (( SECONDS < deadline )); do
  rss=$(awk '/VmRSS/{print $2}' "/proc/$pid/status" 2>/dev/null) || break
  [ -n "$rss" ] || break
  if [ "$rss" -eq "$last" ]; then stable=$((stable+1)); else stable=0; fi
  last=$rss
  (( stable >= 5 )) && break
  sleep 0.2
done
echo "startup to steady state: $(( ($(date +%s%N) - start) / 1000000 )) ms, RSS ${last} kB"
sleep 10
ps -o pid,rss,%cpu,nlwp,cmd -p "$pid"
sensors 2>/dev/null | grep -iE 'edge|tctl|Tdie'
kill "$pid"
```

Bounded at 60 s, works on Wayland, and reports steady-state RSS. Record
startup ms, idle RSS, idle CPU %, and peak temperature. Also measure one CLI run:

```bash
time "$test_home/.local/bin/abood-appinstall" --version
```

For installation speed, time one tiny-package install from the UI with a
stopwatch and record it: ______ s.

## Step 8 — Owner-only session tests

Perform personally, one at a time, recording each result:

1. Theme: Breeze Light. 2. Theme: Breeze Dark.
3. Scaling 100 %. 4. Scaling 125 %. 5. Scaling 150 %. 6. Scaling 200 %.
7. Logout and login. 8. Reboot, reopen AppInstall. 9. Suspend and resume.

## Step 9 — Restoration

```bash
rm -rf /tmp/appinstall-owner-test /tmp/appinstall-candidate
# Only if something in your real profile changed:
tar -C "$HOME" -xzf "$HOME/appinstall-m4-backup-<stamp>/user-state.tar.gz"
```

Your native package, managed applications, launchers, icons, registries, MIME
associations and trust state are untouched by the isolated profile. Never
delete files to "reset" an installation.

## Results

| Area | Result | Notes |
|---|---|---|
| Existing installation detected | | |
| Backup verified | | |
| Candidate commit and checksum | | |
| Isolated profile install and version | | |
| AppImage fixture lifecycle | | |
| Flatpak preview | | |
| DEB fixture lifecycle | | |
| RPM fixture lifecycle | | |
| Dolphin / KRunner / taskbar / menu | | |
| Interactive startup / idle RAM / CPU / temperature | | |
| Theme and scaling | | |
| Logout / reboot / suspend | | |
| Disk usage after testing | | |
