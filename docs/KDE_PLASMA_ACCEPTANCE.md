# KDE Plasma desktop acceptance

Applies to v1.10.4 (M1) and later milestones. CachyOS KDE Plasma is the
primary desktop; Debian/Fedora/Ubuntu and ARM64 remain supported targets and
must keep their existing CI coverage.

## Two environments, never conflated

| Environment | Use |
|---|---|
| The owner's live CachyOS KDE session | Non-destructive inspection and owner-confirmed visual checks only |
| Disposable CachyOS/KDE VM (or a GitHub-hosted runner) | Package installs/removals, destructive recovery, suspend/resume, logout, reboot, scaling and theme changes |

Headless Xvfb, Weston or sway runs are **not** Plasma acceptance. They remain
useful smoke tests but cannot confirm Plasma shell behavior, KRunner, taskbar
grouping, portals or icon resolution.

## Running the automated portion

```sh
# On the live session (read-only; writes evidence under /tmp by default):
tools/ci_desktop_acceptance_kde.sh --evidence /tmp/plasma-evidence

# Structured evidence only:
python3 tools/desktop_probe.py --evidence --output /tmp/plasma-evidence/probe.json
```

The script refuses to run outside a KDE session (exit 2). It never installs or
removes packages, writes KDE settings, changes scaling, or logs out. The
regression suite checks this statically.

Evidence directory contents:

- `run.log` — timestamped PASS/FAIL/OWNER lines and command output.
- `desktop-probe.json` — schema v1: session, KDE versions, display/scale,
  theme, installed AppInstall package, nine MIME defaults, icons, notification
  and KRunner services, FUSE detection, launcher registry summary.
- `premium-ui.png` + `screenshot.log` — a real window grab through
  `manager_qml.py --screenshot` on Wayland (or X11), not an offscreen render
  when a real session is present.

Exit status is 0 only when every automated check passes; owner checks can
still be outstanding, and the output says so explicitly.

## Acceptance matrix

| Area | Automated evidence | Owner-confirmed |
|---|---|---|
| Startup / Premium UI render | Screenshot produced through the real compositor; exit status | Visual layout, theme, text |
| Installed version / package integrity | Package record from pacman/dpkg/rpm; `pacman -Qkk` when run manually | — |
| Nine MIME associations | `xdg-mime query default` for all 9 vs desktop ID | Dolphin double-click opens the right handler |
| Dolphin integration | Service-menu and desktop entries present; hosted Dolphin smoke | Context menu wording, icon |
| Application menu | Desktop entry valid and installed | Menu location and name in Kicker/Kickoff |
| KRunner discovery | `org.kde.krunner` service present | Typing an app name returns and launches it |
| Icon resolution | 8 hicolor sizes installed; Breeze inherits hicolor | Every icon renders in light/dark |
| Taskbar identity/grouping | `StartupWMClass`/desktop ID recorded per app | Two instances group correctly |
| Wayland / XWayland | Session type, Wayland UI render, XWayland socket | Mixed-app behavior, clipboard |
| Notifications | Notification service and capabilities | A failed launch shows a notification |
| Keyboard navigation | QML accessibility tests in the suite | Tab order and shortcuts in the real UI |
| Existing launchers | Registry and managed entry counts | Apps open from My Apps |
| Themes | Breeze icon theme + current color scheme recorded | Breeze Light and Dark |
| Scaling | Current scale recorded | 100/125/150/200 % |
| Suspend/resume, logout, reboot | Not automated | VM only |

## Baseline recorded 2026-12-06/07 (live session, read-only)

- CachyOS, kernel 7.3.6-3-cachyos; Plasma 6.8.3 Wayland; KRunner 6.8.3; Dolphin 26.08.3.
- 1 × eDP-1, 1440×900 @ 60 Hz, scale 1.0; Breeze icons; noctalia color scheme.
- AppInstall 1.10.3-1 installed, `pacman -Qkk`: 96 files, 0 altered.
- All nine MIME defaults resolve to `io.github.aboodmohd.AppInstall.desktop`.
- Premium UI rendered natively on Wayland; startup to window ≈1.8 s; idle ≈230 MiB RSS and ≈0.6 % of one core.

## Known limitations at baseline

- KRunner results are visual; only service presence is automated.
- Taskbar grouping and notifications require the owner to observe them.
- Five of eight managed launchers have no `StartupWMClass`; whether Plasma groups
  them correctly is unconfirmed and must be checked visually before being
  called a defect.
- Scaling and theme changes are not performed on the live system.
- Suspend/resume, logout and reboot are VM-only.
