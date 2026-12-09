# M4 final release acceptance report

Candidate: `release/v1.10.4`, version 1.10.4. Classifications are **PASS**
(genuine evidence), **FAIL**, or **NOT TESTED** (reason given). Mocks are never
counted as runtime evidence.

| # | Requirement | Status | Evidence |
|---|---|---|---|
| 1 | Portable checksum command for portable-only downloads | PASS | Docs use `grep '  appinstall-1.10.4-portable.tar.gz$' SHA256SUMS \| sha256sum -c -`; verified locally against a SHA256SUMS listing all four artifacts. |
| 2 | Independent public-key/signature verification documented before running installer code | PASS (documentation) | README.md, INSTALL.md and docs/TRUST.md show `gpg --verify` in a throwaway keyring before `install-user.sh`; execution awaits the owner's published key. |
| 3 | M1 desktop compatibility matrix | PARTIAL (owner results recorded) | Automated rows PASS (KWin Wayland, Wayland, X11 i3/XFCE, Dolphin, FUSE, ARM64 FUSE). Owner on physical CachyOS KDE Wayland: GUI 7/7 PASS, AppImage installation PASS, name/destination/metadata PASS, standalone launcher exit 0, My Apps inventory PASS, existing native v1.10.3 intact. DEB/RPM/Flatpak installs and the scaling/theme/session rows remain **NOT TESTED**; procedure in docs/M4_OWNER_ACCEPTANCE.md. |
| 3b | Malformed icon fixture | PASS (defect found in the fixture, not the app) | The fixture PNG had invalid compressed data. AppInstall preserved the byte-identical icon and QML showed a fallback without crashing. The fixture is replaced with an independently decoded PNG and validated by tests/test_owner_fixtures.py. |
| 4 | M2 genuine AppImage update and failed-update rollback | PASS | Hosted FUSE runner, genuine upstream `appimagetool`/`appimageupdatetool` and a local range-capable zsync server: standard update applied, failed update left the original intact, interrupted update left the original intact, retry completed. No mocks. |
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
| CLI `appinstall --version` wall time | 0.006–0.026 s | headless CLI (warm vs cold cache) |
| CLI peak RSS | 12.2–12.3 MiB | peak (`ru_maxrss`) |
| QML manager `--smoke` wall time | 1.105–2.843 s (user 0.891–1.645 s, sys 0.140–0.403 s) | offscreen smoke, not interactive startup (warm vs cold) |
| QML manager peak RSS | 145.0–147.7 MiB | peak (`ru_maxrss`) |
| QML manager idle RSS | 149,496 kB (146 MiB), 6 threads, stable at 2 s and 5 s | idle steady state, sampled from `/proc/<pid>/status` |
| Interactive startup | NOT TESTED | requires a desktop session |

The offscreen smoke is a scripted startup, not an interactive session.
`ru_maxrss` is the largest child RSS, while the idle figure is a sampled
steady-state value; they are close here but measure different things.
| Portable archive (1.10.4 final) | 312,423 bytes |
| DEB package (1.10.3 candidate) | 283,324 bytes |
| RPM package (1.10.3 candidate) | 303,539 bytes |
| Arch package (1.10.3 candidate) | 343,793 bytes |

Package sizes from the v1.10.3 candidate build run are the last complete
four-format baseline; the 1.10.4 portable archive was measured directly.
These are baselines for v1.10.5 comparison, not guarantees.

## Blocked before release

Remaining blocker: the owner-performed desktop matrix rows. The owner will run
docs/M4_OWNER_ACCEPTANCE.md on the physical CachyOS KDE device; nothing there
runs without their approval, and destructive tests stay in hosted CI. The production public key is now pinned. The Dolphin
dispatch failure stays intermittent and undiagnosed; passing reruns are not a fix.
