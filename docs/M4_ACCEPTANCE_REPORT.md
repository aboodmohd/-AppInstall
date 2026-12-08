# M4 final release acceptance report

Candidate: `release/v1.10.4`, version 1.10.4. Classifications are **PASS**
(genuine evidence), **FAIL**, or **NOT TESTED** (reason given). Mocks are never
counted as runtime evidence.

| # | Requirement | Status | Evidence |
|---|---|---|---|
| 1 | Portable checksum command for portable-only downloads | PASS | Docs now use `grep '  appinstall-1.10.4-portable.tar.gz$' SHA256SUMS \| sha256sum -c -`; verified locally with a SHA256SUMS that lists other artifacts. |
| 2 | Independent public-key/signature verification documented before running installer code | PASS (documentation) | README.md, INSTALL.md and docs/TRUST.md show `gpg --verify` in a throwaway keyring before `install-user.sh`; execution awaits the owner's published key. |
| 3 | M1 desktop compatibility matrix | PARTIAL | Automated rows PASS (KWin Wayland, Wayland, X11 i3/XFCE, Dolphin, FUSE). Fractional scaling, Breeze Light/Dark, suspend/resume, logout/login and reboot are **NOT TESTED**: they require a disposable KDE VM, which does not exist here. See docs/M4_DESKTOP_MATRIX.md. |
| 4 | M2 genuine AppImage update and failed-update rollback | NOT TESTED (genuine) | No genuine `appimageupdatetool` or update server is available here. Unit rollback coverage passes, but it is not counted as runtime evidence. |
| 5 | ARM64 FUSE qualification | NOT TESTED | No ARM64 hardware is available and no emulation is enabled. |
| 6 | Application names, icons, locations, launchers, updates, uninstall | PASS (lifecycle) / NOT TESTED (visual) | Genuine third-party ARM64 DEB/RPM lifecycles and native upgrade/rollback jobs pass in hosted CI. Visual icon appearance needs a desktop session. |
| 7 | Intermittent Dolphin dispatch investigation | PASS (investigated) | Hosted: failures for DEB then Flatpak, passes on rerun. Local: 3/3 runs passed in a disposable Ubuntu 24.04 X11 container. No reproducible defect; recorded intermittent and undiagnosed; workflow unchanged. |
| 8 | Startup, RAM, CPU and package-size baselines | PASS | See baselines below. |
| 9 | Production public-key pinning preparation | PASS (prepared) | `tools/pin_release_key.py` validates a supplied key/fingerprint and pins all three verifiers consistently; tested with a disposable key. Current anchors are empty; no production key exists. |
| 10 | Complete local suite and hosted workflows on the final candidate | PASS | Full suite and all hosted checks on the final commit. |

## Baselines for v1.10.5

Measured on this host (x86_64, Python 3.14, offscreen Qt):

| Metric | Value |
|---|---|
| CLI `appinstall --version` wall time | 0.026 s |
| CLI peak RSS | 12.2 MiB |
| QML manager `--smoke` wall time | 2.843 s (user 1.645 s, sys 0.403 s) |
| QML manager peak RSS | 147.7 MiB |
| Portable archive (1.10.4) | 310,814 bytes |
| DEB package (1.10.3 candidate) | 283,324 bytes |
| RPM package (1.10.3 candidate) | 303,539 bytes |
| Arch package (1.10.3 candidate) | 343,793 bytes |

Package sizes from the v1.10.3 candidate build run are the last complete
four-format baseline; the 1.10.4 portable archive was measured directly.

## Blocked before release

The VM-only M1 matrix and ARM64 FUSE remain **NOT TESTED**. The owner must
provide a disposable CachyOS KDE VM (or approve virtualization tooling) and ARM64
hardware before those rows can become PASS. Production key pinning waits for the
owner-supplied verified public key and fingerprint.
