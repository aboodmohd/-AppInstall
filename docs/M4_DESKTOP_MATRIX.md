# M4 desktop compatibility matrix

Status classifications: **PASS** (automated, genuine evidence), **FAIL**, or
**NOT TESTED** (requires a disposable VM, ARM64 hardware, or owner judgment).
Nothing here substitutes mocks for runtime evidence.

| Item | Environment | Status | Evidence |
|---|---|---|---|
| AppInstall UI under KDE KWin Wayland | Hosted container | PASS | `KDE KWin Wayland GUI/URL smoke` |
| Wayland window startup | Hosted container | PASS | `wayland-smoke` |
| X11 window startup (i3 and XFCE WMs) | Hosted container | PASS | `gui-smoke` |
| Dolphin MIME previews (DEB, RPM, Flatpak, Flatpakref, Flatpakrepo) | Hosted Ubuntu X11 | PASS (intermittent) | `dolphin-mime`; dispatch failures recur and are undiagnosed |
| AppImage direct CLI review | Hosted Ubuntu X11 | PASS | `dolphin-mime` |
| Genuine FUSE execution and extracted fallback | Hosted x86_64 | PASS | `Genuine FUSE execution and extracted fallback` |
| FUSE unavailable/inaccessible/FUSE3-only matrix | Hosted x86_64 | PASS | `FUSE unavailable, inaccessible and FUSE3-only runtime matrix` |
| ARM64 FUSE qualification | Native ARM64 runner | PASS | `Genuine FUSE execution and extracted fallback on native ARM64`: probe strategy `fuse`, mounted execution passed, extracted fallback passed. |
| Fractional scaling 100/125/150/200 % | Disposable KDE VM | NOT TESTED | Requires a disposable VM; cannot be inferred from headless runs. |
| Breeze Light and Dark visual matrix | Disposable KDE VM | NOT TESTED | Contrast is unit-tested; the visual matrix requires a VM. |
| Suspend/resume | Disposable KDE VM | NOT TESTED | Requires a VM with suspend support. |
| Logout/login | Disposable KDE VM | NOT TESTED | Requires a full session. |
| Reboot persistence | Disposable KDE VM | NOT TESTED | Requires a VM reboot. |
| Destructive transaction recovery and rollback | Hosted x86_64 | PASS | `real-filesystem-recovery`; native upgrade/rollback jobs; portable lifecycle |

The VM-only rows are the mandatory M4 items carried forward from M1 and remain
blocked until the owner provides a disposable CachyOS KDE VM or approves
virtualization tooling. ARM64 FUSE is qualified on the native ARM64 runner.

## Physical CachyOS KDE device acceptance (owner-operated)

The owner performs the desktop matrix on their own CachyOS KDE device instead
of a VM. The exact, approval-gated procedure is in
[M4_OWNER_ACCEPTANCE.md](M4_OWNER_ACCEPTANCE.md); no virtualization tooling is
installed. Destructive recovery tests stay in disposable hosted environments.
