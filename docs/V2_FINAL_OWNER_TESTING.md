# AppInstall v2.0.0 — owner physical acceptance (CachyOS / KDE Wayland)

Everything below runs in an **isolated profile** on disk-backed storage.
It does not touch the production package, existing containers/launchers,
global MIME defaults, or signing keys. Record PASS / FAIL / NOT TESTED per
row with the date. Until you run these, the physical rows stay NOT TESTED.

## 1. Build the candidate + fixtures (copy-paste)

```bash
cd <your v2.0.0-development checkout>
bash tools/build_portable.sh "$HOME/.cache/appinstall-v2-owner/dist"
ls -l "$HOME/.cache/appinstall-v2-owner/dist"/appinstall-2.0.0-portable.tar.gz
bash tools/owner_test_packages.sh "$HOME/.cache/appinstall-v2-owner/fixtures"
df -h "$HOME"   # confirm at least 3 GiB free before DEB/RPM rows
```

Fixtures built: probe AppImage, DEB and RPM (inert; they only print a
line). The `.flatpak` fixture is a preview placeholder only — do not
expect it to install.

## 2. Isolated candidate profile

```bash
export V2TEST="$HOME/.cache/appinstall-v2-owner"
mkdir -p "$V2TEST"/{home,data,state,config,cache,src}
tar -xzf "$V2TEST/dist/appinstall-2.0.0-portable.tar.gz" -C "$V2TEST/src"
cd "$V2TEST/src/appinstall-2.0.0"
```

Launch the candidate GUI in the isolated profile (real Wayland session —
do **not** set `QT_QPA_PLATFORM=offscreen`):

```bash
HOME="$V2TEST/home" \
XDG_DATA_HOME="$V2TEST/data" XDG_STATE_HOME="$V2TEST/state" \
XDG_CONFIG_HOME="$V2TEST/config" XDG_CACHE_HOME="$V2TEST/cache" \
bash ./appinstall --version        # expect: appinstall 2.0.0
HOME="$V2TEST/home" \
XDG_DATA_HOME="$V2TEST/data" XDG_STATE_HOME="$V2TEST/state" \
XDG_CONFIG_HOME="$V2TEST/config" XDG_CACHE_HOME="$V2TEST/cache" \
bash ./appinstall --manage &
```

## 3. Rows to execute and record

- [ ] **Interactive startup:** cold start to usable window (time it);
      second warm start. Target < 1 s warm; record actuals either way.
- [ ] **Responsiveness:** search-as-you-type, scrolling My Apps, opening
      details — no freezes while a catalog/update check runs.
- [ ] **Install preview:** drag or open the probe AppImage: preview shows
      the real name “AppInstall Owner Probe” and its icon (not the
      filename/generic icon). Repeat for the probe DEB and RPM.
- [ ] **Install + My Apps:** install the probe AppImage; it appears once
      in My Apps with correct name/icon/status; uninstall removes it.
- [ ] **Standalone launcher:** launch the installed probe from the KDE
      application menu with the manager closed; it prints its line.
- [ ] **Dolphin dispatch:** right-click each fixture → Open With →
      AppInstall opens the preview. Also double-click the AppImage.
      (Intermittent Dolphin failures are a known open issue: if it fails,
      note date/time and `journalctl --user -b` excerpt — recording it is
      more valuable than a retry.)
- [ ] **KRunner/menu/taskbar:** KRunner finds “AppInstall Owner Probe”
      by name; menu shows it once; launching groups it in the taskbar
      under its own icon.
- [ ] **Themes/scaling:** Breeze Light and Dark readable; 100/125/150 %
      scaling without clipped text.
- [ ] **Doctor/repair (isolated env as above):**
      `bash ./appinstall doctor` exits 0 on the clean profile;
      `bash ./appinstall repair --dry-run` prints a plan and changes
      nothing (verify My Apps unchanged afterwards).
- [ ] **Session:** log out/in (or reboot): probe (if still installed)
      remains listed and launchable.

## 4. Cleanup

```bash
rm -rf "$V2TEST"    # only ever inside your home; production untouched
```

Return: per-row PASS/FAIL/NOT TESTED with dates and any journal excerpts.

## 5. Owner results (2026-12-15) — 19/19 confirmed PASS

The owner performed the isolated-profile physical tests on CachyOS/KDE
Wayland and confirmed:

| Category | Result | Confirmed scope |
|---|---|---|
| GUI startup, responsiveness, navigation, search | **8/8 PASS** | GUI startup, responsiveness, navigation, search |
| AppImage installation | **5/5 PASS** | Correct preview name and icon, installation |
| Application lifecycle | **6/6 PASS** | Inventory accuracy, application launching, uninstall, inventory removal |

Total: **19 owner-confirmed PASS results** against the v2.0.0 candidate
(accepted code at `8eff068`).

Explicitly **not** performed and still NOT TESTED: KDE application-menu
appearance, KRunner lookup, taskbar grouping, Dolphin dispatch, physical
DEB/RPM/Flatpak/Arch/portable-archive lifecycles, timed interactive
startup, theme/scaling rows, session logout/reboot rows, and the
doctor/repair physical rows. No other physical rows are claimed passed.
