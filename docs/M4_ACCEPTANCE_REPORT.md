# M4 final release acceptance report

Candidate: `release/v1.10.4`, version 1.10.4. Classifications are **PASS**
(genuine evidence), **FAIL**, or **NOT TESTED** (reason given). Mocks are never
counted as runtime evidence.

| # | Requirement | Status | Evidence |
|---|---|---|---|
| 1 | Portable checksum command for portable-only downloads | PASS | Docs use `grep '  appinstall-1.10.4-portable.tar.gz$' SHA256SUMS \| sha256sum -c -`; verified locally against a SHA256SUMS listing all four artifacts. |
| 2 | Independent public-key/signature verification documented before running installer code | PASS (documentation) | README.md, INSTALL.md and docs/TRUST.md show `gpg --verify` in a throwaway keyring before `install-user.sh`; execution awaits the owner's published key. |
| 3 | M1 desktop compatibility matrix | PARTIAL | Automated rows PASS (KWin Wayland, Wayland, X11 i3/XFCE, Dolphin, FUSE). Fractional scaling, Breeze Light/Dark, suspend/resume, logout/login and reboot are **NOT TESTED**: they require a disposable KDE VM, which does not exist here. See docs/M4_DESKTOP_MATRIX.md. |
| 4 | M2 genuine AppImage update and failed-update rollback | NOT TESTED | Attempted with the genuine upstream `appimageupdatetool` and a local zsync server. Mounted execution needs FUSE, which rootless containers here lack; with privileged FUSE the updater's zsync2 fails (`file (null) exists: Bad address`) and crashes. No update ran and the original AppImage stayed intact. Unit rollback coverage passes but is not counted. |
| 5 | ARM64 FUSE qualification | PASS | Native ARM64 runner: `/dev/fuse` and `fusermount` present, probe strategy `fuse`, mounted execution and extracted fallback both passed. |
| 6 | Application names, icons, locations, launchers, updates, uninstall | PASS (lifecycle) / NOT TESTED (visual) | Genuine third-party ARM64 DEB/RPM lifecycles and native upgrade/rollback jobs pass in hosted CI. Visual icon appearance needs a desktop session. |
| 7 | Intermittent Dolphin dispatch investigation | PASS (investigated) | Hosted: failures for DEB then Flatpak, passes on rerun. Local: 3/3 runs passed in a disposable Ubuntu 24.04 X11 container. No reproducible defect; recorded intermittent and undiagnosed; workflow unchanged. |
| 8 | Startup, RAM, CPU and package-size baselines | PASS | See baselines below. |
| 9 | Production public-key pinning | PASS | Owner supplied public key `CD608392ABEF4574601F4F49C0DB2D1FC75C80DE` (Ed25519, signing subkey expires 2028-12-08). Pinned identically in `release_manifest.py`, `install.sh` and `install-user.sh`; published in README.md, docs/TRUST.md and release notes. No private key was accessed. |
| 10 | Complete local suite and hosted workflows on the final candidate | PASS | Full suite and all hosted checks on the final commit. |

## Baselines for v1.10.5

Measured on this host (x86_64, Python 3.14, offscreen Qt):

| Metric | Value | Kind |
|---|---|---|
| CLI `appinstall --version` wall time | 0.026 s | headless CLI |
| CLI peak RSS | 12.2 MiB | peak (`ru_maxrss`) |
| QML manager `--smoke` wall time | 2.843 s (user 1.645 s, sys 0.403 s) | offscreen smoke, not interactive startup |
| QML manager peak RSS | 147.7 MiB | peak (`ru_maxrss`) |
| QML manager idle RSS | 149,496 kB (146 MiB), 6 threads, stable at 2 s and 5 s | idle steady state, sampled from `/proc/<pid>/status` |
| Interactive startup | NOT TESTED | requires a desktop session |

The offscreen smoke is a scripted startup, not an interactive session.
`ru_maxrss` is the largest child RSS, while the idle figure is a sampled
steady-state value; they are close here but measure different things.
| Portable archive (1.10.4) | 310,814 bytes |
| DEB package (1.10.3 candidate) | 283,324 bytes |
| RPM package (1.10.3 candidate) | 303,539 bytes |
| Arch package (1.10.3 candidate) | 343,793 bytes |

Package sizes from the v1.10.3 candidate build run are the last complete
four-format baseline; the 1.10.4 portable archive was measured directly.
These are baselines for v1.10.5 comparison, not guarantees.

## Blocked before release

Remaining blockers: the VM-only M1 matrix rows (owner must provide a
disposable CachyOS KDE VM or approve virtualization tooling) and the genuine
AppImage update qualification (needs a FUSE-capable desktop environment or a
hosted runner with working FUSE for the updater). The production public key is now pinned. The Dolphin
dispatch failure stays intermittent and undiagnosed; passing reruns are not a fix.
