# M4 owner acceptance on a physical CachyOS KDE device

This procedure is executed **by the owner** on the real desktop, not by an
agent. Nothing here is run automatically. Each step has an approval gate;
record every result as **PASS**, **FAIL** or **NOT TESTED**.

Candidate: the exact `v1.10.4` commit approved for release. Never mix files
from different commits.

## 0. Ground rules

- Do not install virtualization tools.
- Destructive failure injection, interrupted transactions and rollback are
  **only** run in the disposable hosted environments (already covered by
  `real-filesystem-recovery`, native upgrade/rollback and portable lifecycle
  jobs). They are not repeated on this device.
- Keep at least 3 GiB free at all times; this device has ~9.3 GiB free.
- Take one backup before touching anything.

## 1. Pre-flight snapshot and free space

```bash
stamp=$(date +%Y%m%d-%H%M)
backup="$HOME/appinstall-m4-backup-$stamp"; mkdir -m700 "$backup"
tar -C "$HOME" -czf "$backup/user-state.tar.gz" \
  .local/share/appinstall .local/state/appinstall .config/mimeapps.list \
  .local/bin/abood-appinstall .local/bin/abood-appinstall-uninstall 2>/dev/null || true
cp /usr/share/applications/io.github.aboodmohd.AppInstall.desktop "$backup/" 2>/dev/null || true
df -h / /home; du -sh "$backup"; free -h
sensors 2>/dev/null | head; uptime
```

Record: free space before, backup size, idle CPU (`uptime` load), temperature.

## 2. Approve the candidate build

Build from the exact approved commit (no root needed for the portable route):

```bash
git clone --branch release/v1.10.4 https://github.com/aboodmohd/-AppInstall /tmp/appinstall-candidate
cd /tmp/appinstall-candidate && git log -1 --oneline   # confirm the approved commit
bash tools/build_portable.sh /tmp/appinstall-candidate/dist
sha256sum /tmp/appinstall-candidate/dist/appinstall-1.10.4-portable.tar.gz
```

For a signed candidate (needed to test updates), the owner prepares
`appinstall-release.json`, signs it offline with the production signing
subkey and publishes the matching `.asc` next to the archive. This is the
owner's key operation; no agent handles the private key.

**Approval gate:** review the commit hash and archive checksum before
installing.

## 3. Safe installation (recommended: portable, user-local)

This changes only `~/.local`, `~/.config` and `~/.state`-style user files; it
does not touch system packages.

```bash
mkdir -p /tmp/appinstall-candidate/release && cd /tmp/appinstall-candidate/release
tar -xzf /tmp/appinstall-candidate/dist/appinstall-1.10.4-portable.tar.gz
cd appinstall-1.10.4
# Signed route (after the owner signs the manifest):
bash ./install-user.sh \
  --release-manifest ../appinstall-release.json \
  --release-signature ../appinstall-release.json.asc \
  --release-archive /tmp/appinstall-candidate/dist/appinstall-1.10.4-portable.tar.gz
```

If no signed manifest exists yet, a manual install (`bash ./install-user.sh`)
is possible but is **not** authenticated and cannot self-update; record it and
expect `recovery-required` on update.

Verify the floor was recorded:

```bash
cat ~/.local/state/appinstall/trust-state.json
~/.local/bin/abood-appinstall --version    # must print appinstall 1.10.4
```

## 4. Trusted, small test packages

Build tiny local fixtures (nothing is installed by the builder):

```bash
bash tools/owner_test_packages.sh /tmp/appinstall-owner-test
ls -lh /tmp/appinstall-owner-test
```

The script produces an AppImage, a DEB and an RPM containing an inert probe
(`appinstall-owner-probe`, one desktop entry, one 16×16 icon), and explains the
Flatpak preview fixture. Missing host tools are reported, never installed.

## 5. Application lifecycle checks

For each format, open the fixture with AppInstall (double-click or
`~/.local/bin/abood-appinstall <file>`) and record:

| Check | AppImage | Flatpak preview | DEB | RPM |
|---|---|---|---|---|
| Correct application name shown | | | | |
| Icon shown correctly | | | | |
| Source/destination shown before install | | | | |
| Installed location recorded | | | | |
| Launcher created and works | | | | |
| Update check behaves (no false update) | | | | |
| Uninstall removes only the app | | | | |

Expected locations: AppImage under `~/Applications/<name>`; DEB/RPM apps inside
the AppInstall container runtime; launchers under
`~/.local/share/appinstall-apps/launchers` and `~/.local/share/applications`.
Verify with `~/.local/bin/abood-appinstall --list` and the file manager.

Actual Flatpak installation downloads a runtime (hundreds of MiB), which is
not disk-safe here: test the local `.flatpak` **preview** only and mark real
install **NOT TESTED** unless an approved small runtime already exists.

## 6. Desktop integration

| Surface | Check | Result |
|---|---|---|
| Dolphin | Right-click a fixture → Open With → AppInstall opens the preview | |
| KRunner | AppInstall appears and launches | |
| Taskbar | Window groups under one AppInstall entry while running | |
| Desktop menu | AppInstall entry launches the manager | |

## 7. Interactive measurements

Close other heavy applications, wait for idle, then measure:

```bash
# interactive startup (from the menu, stopwatch or this):
start=$(date +%s%N); ~/.local/bin/abood-appinstall --manage >/dev/null 2>&1 & pid=$!
while ! xdotool search --name '^AppInstall$' >/dev/null 2>&1; do sleep 0.1; done
echo "interactive startup: $(( ($(date +%s%N)-start)/1000000 )) ms"
# idle RAM/CPU after 10 s without interaction:
sleep 10; ps -o pid,rss,%cpu,nlwp,cmd -p "$pid"; top -b -n1 -p "$pid" | tail -2
# temperature and system load during the test:
sensors 2>/dev/null | grep -iE 'edge|tctl|Tdie'; uptime
# installation speed of one fixture:
time ~/.local/bin/abood-appinstall /tmp/appinstall-owner-test/<fixture>
```

Record: startup ms, idle RSS MiB, idle CPU %, peak temperature, install time.
Compare with the CI baselines (offscreen smoke 1.1–2.8 s, 145–148 MiB peak;
CLI 0.006–0.026 s) and note that interactive numbers are expected to be higher.

## 8. Owner-only session tests

Perform personally, in this order, recording PASS/FAIL/NOT TESTED after each:

1. Theme change: Breeze Light, then Breeze Dark.
2. Scaling: 100 %, 125 %, 150 %, 200 % (log out if KDE requires it).
3. Logout and login.
4. Reboot, then reopen AppInstall and confirm it still works.
5. Suspend and resume, then reopen AppInstall.

## 9. Restoration (any time you decide to stop)

```bash
~/.local/bin/abood-appinstall-uninstall
# restore the snapshot only if something is wrong:
tar -C "$HOME" -xzf "$HOME/appinstall-m4-backup-<stamp>/user-state.tar.gz"
```

Native package installs, if the owner chose that route, are restored with the
distribution package manager, never by deleting user files.

## 10. Results summary

| Area | Result | Notes |
|---|---|---|
| Candidate identity and checksum | | |
| Signed portable install and trust floor | | |
| AppImage lifecycle | | |
| Flatpak preview | | |
| DEB lifecycle | | |
| RPM lifecycle | | |
| Dolphin dispatch | | |
| KRunner / taskbar / menu | | |
| Interactive startup | | |
| Idle RAM / CPU | | |
| Theme and scaling | | |
| Logout / reboot / suspend | | |
| Temperature and disk usage | | |

Return the completed table with PASS, FAIL or NOT TESTED for every row.
