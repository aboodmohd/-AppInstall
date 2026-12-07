# M1 owner acceptance checklist (non-destructive, live CachyOS KDE)

Run these in your normal Plasma session. Nothing here installs packages,
changes settings, logs out, suspends or reboots. Record PASS / FAIL / NOT TESTED
next to each item and note what you saw. Do not change scaling or theme on the
live system to complete an item: those are VM tests (deferred to M4).

| # | Check | How | Record |
|---|---|---|---|
| 1 | Premium UI opens | Application menu → AppInstall, or `abood-appinstall --manage` | PASS / FAIL / NOT TESTED |
| 2 | Premium UI renders | My Apps, Discover, Updates, Menu, Settings visible; text not clipped; current theme respected | |
| 3 | KRunner discovery | Alt+Space, type `AppInstall`; then type one managed app name (e.g. qBittorrent) | |
| 4 | KRunner launch | Open a managed app from KRunner and close it | |
| 5 | Application menu | AppInstall appears (Utilities) and managed apps appear in their menus | |
| 6 | Icons (current theme) | AppInstall + managed apps have non-blank icons in menu, KRunner and My Apps | |
| 7 | Dolphin context menu | Right-click an AppImage → AppInstall review action opens | |
| 8 | Dolphin double-click | Double-click a harmless AppImage → review opens; cancel (no install) | |
| 9 | MIME defaults | Right-click a `.deb`, `.rpm`, `.flatpak`, `.AppImage` → Open With shows AppInstall as default | |
| 10 | Taskbar grouping | Launch two windows of the same app: one taskbar group; launch a managed app: correct icon/identity | |
| 11 | Keyboard navigation | Tab through the main window, activate buttons with Enter/Space, Esc closes dialogs | |
| 12 | Window resizing | Resize to the minimum size and back; no clipped or overlapping controls | |
| 13 | Notification (optional) | If a launch failure is easy to trigger, confirm its notification appears | |
| 14 | Scaling at current setting | At your current scale (1.0), text and controls are readable | |

Notes for the owner:

- Items 1–9, 11 and 12 have automated evidence in
  `tools/ci_desktop_acceptance_kde.sh` except for the visual judgments.
- Taskbar grouping is the least certain area: 5 of 8 managed launchers have no
  `StartupWMClass`. A bad grouping here is a real defect to report, not a pass.
- Full matrix (Breeze Light/Dark, 100/125/150/200 %, suspend/resume,
  logout/login, reboot) is deferred to a disposable VM and required before M4.

Owner-confirmed results are recorded separately from automated evidence in the
M1 acceptance report; nothing above is counted as automated.
