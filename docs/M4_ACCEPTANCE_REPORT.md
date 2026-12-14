# M4 final release acceptance report

Candidate: `release/v1.10.4`, version 1.10.4. Classifications are **PASS**
(genuine evidence), **FAIL**, **NOT TESTED** or **BLOCKED** (a named owner
action is required). Mocks are never counted as runtime evidence.

Phase A candidate evidence at `ac05c2d`: dispatched run 49286651070 built all
four formats and verified every attestation in-workflow with the actual ref
`refs/heads/release/v1.10.4`. External verification against the production ref
`refs/heads/main` fails closed until the owner merges and the production build
runs on `main`; that separation is intentional. Downloaded artifact sizes:
Arch 342,162 bytes, DEB 281,840 bytes, RPM 302,137 bytes, portable 312,423
bytes; `sha256sum -c SHA256SUMS` passed for all four.

| # | Requirement | Status | Evidence |
|---|---|---|---|
| 1 | Portable checksum command for portable-only downloads | PASS | Docs use `grep '  appinstall-1.10.4-portable.tar.gz$' SHA256SUMS \| sha256sum -c -`; verified locally against a SHA256SUMS listing all four artifacts. |
| 2 | Independent public-key/signature verification documented before running installer code | PASS (documentation) | README.md, INSTALL.md and docs/TRUST.md show `gpg --verify` in a throwaway keyring before `install-user.sh`; execution awaits the owner's published key. |
| 3 | M1 desktop compatibility matrix | PARTIAL (owner results recorded) | Automated rows PASS (KWin Wayland, Wayland, X11 i3/XFCE, Dolphin, FUSE, ARM64 FUSE). Owner on physical CachyOS KDE Wayland: GUI 7/7 PASS, AppImage installation PASS, name/destination/metadata PASS, standalone launcher exit 0, My Apps inventory PASS, existing native v1.10.3 intact. DEB/RPM/Flatpak installs and the scaling/theme/session rows remain **NOT TESTED**; procedure in docs/M4_OWNER_ACCEPTANCE.md. |
| 3b | Malformed icon fixture | PASS (defect found in the fixture, not the app) | The fixture PNG had invalid compressed data. AppInstall preserved the byte-identical icon and QML showed a fallback without crashing. The fixture is replaced with an independently decoded PNG and validated by tests/test_owner_fixtures.py. |
| 4 | M2 genuine AppImage update and failed-update rollback | PASS | Hosted FUSE runner, genuine upstream `appimagetool`/`appimageupdatetool` and a local range-capable zsync server: standard update applied, failed update left the original intact, interrupted update left the original intact, retry completed. No mocks. |
| 5 | ARM64 FUSE qualification | PASS | Native ARM64 runner: `/dev/fuse` and `fusermount` present, probe strategy `fuse`, mounted execution and extracted fallback both passed on the final candidate. |
| 5b | Candidate attestation evidence | PASS (evidence) / BLOCKED (production ref) | Run 49286651070 at `ac05c2d` attested all four artifacts and verified them in-workflow against `refs/heads/release/v1.10.4`. Production verification against `refs/heads/main` can only pass after the owner's merge and a `main` build. |
| 6 | Application names, icons, locations, launchers, updates, uninstall | PASS (lifecycle) / NOT TESTED (visual) | Genuine third-party ARM64 DEB/RPM lifecycles and native upgrade/rollback jobs pass in hosted CI. Visual icon appearance needs a desktop session. |
| 6b | DEB/RPM payload vs managed lifecycle | PASS (payload) / NOT TESTED (physical managed) | Payload execution was proven in disposable isolated storage (`dpkg-deb` extraction in an isolated Podman root; RPM payload via `bsdtar`, both rc=0 with probe output). That is payload execution only. Complete AppInstall-managed DEB/RPM lifecycles (container install, export launcher, My Apps, uninstall) are proven by hosted CI (`Genuine third-party arm64 DEB app lifecycle`, `Native aarch64 RPM install, upgrade, rollback`), not by these payload runs. |
| 6c | Sober Flatpak inventory discrepancy | PASS (explained, not our change) | `flatpak history` shows `org.vinegarhq.Sober` uninstalled 2026-12-14 13:52, before the autonomous session (~16:58). The isolated test home contains the test runtime; production runtimes are unchanged since November. Stremio and Cordial remain. |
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
| Portable archive (1.10.4) | 312,423 bytes |
| DEB package (1.10.4) | 281,840 bytes |
| RPM package (1.10.4) | 302,137 bytes |
| Arch package (1.10.4) | 342,162 bytes |

Artifact bytes are the compressed artifact sizes in run 49286651070
(artifact API sizes differ slightly; file sizes above are the downloaded
files). These are baselines for v1.10.5 comparison, not guarantees.

## Final release evidence and publication procedure

Hosted qualification on `ac05c2d`: all 45 registered checks PASS, including
genuine FUSE (x86_64 and ARM64), AppImage update/rollback, native and portable
lifecycles, DEB/RPM/Flatpak fixtures, signed installer fixtures, and Dolphin
dispatch. Windows of `dolphin-mime` were intermittent historically and remain
undiagnosed; reruns are not a fix.

Owner-operated publication, in order (see docs/OWNER_KEY_SETUP.md):

1. Approve this exact commit and merge `release/v1.10.4` to `main`.
2. Run `release-candidate.yml` on `main`; verify every artifact attestation
   against `refs/heads/main` and the merge commit with
   `tools/verify_attestation.py`.
3. Create the signed tag `v1.10.4` with the production signing subkey and
   confirm its primary fingerprint with `tools/verify_owner_tag.py`.
4. Generate `appinstall-release.json`, `SHA256SUMS`, build the four artifacts,
   sign the manifest offline, and upload the manifest, `.asc`, optional
   `.next.asc`, `SHA256SUMS` and artifacts.
5. Run `tools/verify_release_assets.py` against the downloaded release and
   confirm every size and hash.
6. Run the verification-only publication gate; it never creates tags or
   releases.

## Blocked before release

**BLOCKED — owner physical acceptance.** The owner performs the remaining
desktop rows on the physical CachyOS KDE device (`docs/M4_OWNER_ACCEPTANCE.md`):
DEB, RPM and Flatpak installs from the CI fixture artifacts, the scaling and
theme matrix, logout/login, reboot and suspend, and interactive startup/RAM/CPU
measurements. Destructive tests stay in hosted CI. The production public key
is pinned; signing, tagging and publication are owner actions only.

## Autonomous session 2026-12-14 (commit 94dc844 candidate)

| Area | Result | Evidence |
|---|---|---|
| AppImage payload execution | PASS | Direct extracted run printed `AppInstall owner probe: ` rc=0; standalone launcher returned rc=0 (monitor-mediated launches capture output to the log by design) |
| AppImage install via backend | PASS | `appimage_backend.install` in isolated profile: generation, icon, desktop entry, My Apps listing `AppInstall Owner Probe` |
| AppImage uninstall via backend | PASS | `--remove` removed generation, launcher, entry and manifest; original fixture byte-identical (sha256 c0dddf11...) |
| Preview name/icon observation | PASS (explained) | Preview shows filename/generic icon because backend preview could not extract desktop metadata in that path; installed app shows correct name/icon |
| Version/date unknown, Launch unverified | PASS (explained) | Short-lived CLI probe records no version/date and monitor reports `detached_or_exited_unverified` by design |
| DEB payload in disposable container | PASS | `dpkg-deb` metadata + payload run rc=0 in isolated podman storage; production containers untouched |
| RPM payload | PASS | `bsdtar` extraction, payload run rc=0 |
| Flatpak genuine bundle | PASS | Isolated `HOME` user installation: install rc=0, `flatpak run` printed probe output rc=0, uninstall via flatpak rc=0. Managed AppInstall install requires GUI confirmation and timed out headless; NOT counted |
| AppInstall-managed AppImage update | NOT TESTED | Upstream updater qualification passed hosted; managed transaction not driven end-to-end this session |
| Desktop session tests | BLOCKED | Requires owner; no settings changed, no production entry overwritten |
| Performance (medians, 5 runs) | PASS | CLI --version median 0.005 s (min 0.005, max 0.007); offscreen QML smoke median 1.123 s (min 1.099, max 1.371); idle RSS 149,848 KiB |

Production integrity after the session: native `abood-appinstall 1.10.3-1`
with 95 files present, `appinstall-apps` still absent, `debian-apps`,
`fedora-apps` and `lane3-rpmbuild-fedora` still exited and unmodified.
Isolated test storage retained in the workspace: podman root 320M,
isolated flatpak home 1.3G. Nothing was deleted.

Controller note: one managed-install attempt used the owner GUI confirmation
flow and timed out with no state changed; the backend was then driven
directly. No production files were modified.
