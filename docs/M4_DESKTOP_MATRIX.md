# M4 desktop compatibility matrix

Status classifications: **PASS** (automated, genuine evidence), **FAIL**, or
**NOT TESTED** (requires the owner's physical desktop session or owner judgment).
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
| Fractional scaling 100/125/150/200 % | Owner physical desktop | NOT TESTED | Owner-performed; cannot be inferred from headless runs. |
| Breeze Light and Dark visual matrix | Owner physical desktop | NOT TESTED | Contrast is unit-tested; the visual matrix is owner-performed. |
| Suspend/resume | Owner physical desktop | NOT TESTED | Owner-performed. |
| Logout/login | Owner physical desktop | NOT TESTED | Owner-performed. |
| Reboot persistence | Owner physical desktop | NOT TESTED | Owner-performed. |
| Destructive transaction recovery and rollback | Hosted x86_64 | PASS | `real-filesystem-recovery`; native upgrade/rollback jobs; portable lifecycle |

The owner-performed rows are the mandatory M4 items carried forward from M1.
They are performed on the physical CachyOS KDE device using the procedure in
M4_OWNER_ACCEPTANCE.md. ARM64 FUSE is qualified on the native ARM64 runner.

## Physical CachyOS KDE device acceptance (owner-operated)

The owner performs the desktop matrix on their own CachyOS KDE device. The exact, approval-gated procedure is in
[M4_OWNER_ACCEPTANCE.md](M4_OWNER_ACCEPTANCE.md); no virtualization tooling is
installed. Destructive recovery tests stay in disposable hosted environments.

## Owner physical acceptance results (CachyOS KDE Wayland)

| Item | Result | Detail |
|---|---|---|
| GUI launch | PASS | 7/7 checks |
| AppImage installation | PASS | Installed through the candidate |
| Application name, destination, metadata | PASS | Correct |
| Standalone launcher invocation | PASS | Exit code 0 |
| My Apps inventory recognition | PASS | Recognized |
| Existing native v1.10.3 installation | PASS | Remains intact |
| Fixture icon rendering | PASS with fixture defect | The provided test PNG was invalid; AppInstall preserved the bytes and QML showed a fallback without crashing. The fixture is fixed and validated. |
| DEB, RPM, Flatpak installation | NOT TESTED | Fixtures are built in hosted CI for the owner to download. |
| Fractional scaling, Breeze Light/Dark, suspend/resume, logout/login, reboot | NOT TESTED | Owner-performed, one at a time. |

Owner-recorded icon SHA-256 (original and installed): `f35700699c46d2c1cd265da9a2b58ca98b93da4f490b8cd8ada7d49696986559` (byte-identical).
