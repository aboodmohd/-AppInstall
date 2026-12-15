# AppInstall v2.0.0 — program progress

Baselines: published v1.10.4 `a105063`, M0 `a3ee344`, M1 reviewed lineage
`453dbd1`. Branch `v2.0.0-development`. No merge to `main`, no intermediate
release. M6 mutating backends stay disabled until M4 acceptance (below).

## M1 — Performance foundation: PASS (final corrections)

- Workers: submission+registration atomic under one lock; slot and dedup
  release exactly once per future (guarded done-callback registered after
  lock release, so instant completion cannot deadlock or leak); an older
  task cannot evict a newer dedup entry; queued work is cancelled by
  deadline timers and by `cancel_key`/shutdown; duplicate keys share one
  in-flight future (verified under 8-way concurrent submission). Python
  threads are never claimed killable — timed-out tasks keep running and
  their results are discarded by callers that stopped waiting.
- Inventory cache: keyed by both registry paths and full identity
  (dev, inode, mtime_ns, size, content SHA-256); parsed documents read as
  a single snapshot and only cached if the identity is unchanged after
  the read; built records re-verified against `desktop_hash` on every hit
  (missing/unreadable/changed desktop files invalidate); cache is bounded
  and presentational only — mutations re-read ownership state.
- Staging: pre-existing directories are never chmodded; missing staging
  components are created privately (0700) one at a time; symlinks,
  non-user-owned and non-private pre-existing leaves are rejected;
  RAM-backed candidates (including an explicit preferred one) are skipped;
  unknown filesystem types are last-resort only. URL downloads pass the
  known length (or configured cap when unknown) as expected bytes and the
  streaming loop flushes then enforces the 3 GiB reserve on the chosen
  disk-backed root before writing further chunks.
- Tests: deterministic concurrency/cancellation tests (slot reuse after
  cancel, late-finish eviction, 8-way dedup, queued deadline, shutdown),
  staging never-chmod/symlink/private-create tests, cache record-exact
  invalidation tests.
- Local isolated suite at this commit: 1098 tests, OK (skipped=1).
- Performance: earlier M1 gains preserved (imports −17…−26 %, repeat
  inventory −80 %, idle CPU 0.0–0.1 %); idle RSS (~146–150 MiB) and
  portable ≤250 KiB targets remain unmet and are documented in
  `docs/V2_M1_CLOSEOUT.md` — not forced.

Final M1 commit `bc0f54b`; hosted `tests.yml` 49547906074 and
`portable-source.yml` 49547911913 both success at that exact commit.

## M2 — Unified installation engine: PASS (genuine local evidence; hosted at M2 commit)

- New `install_engine.py`: content-first detection (ELF/AppImage marker, ar
  DEB incl. debian-binary evidence, RPM lead magic, INI Flatpak ref/repo,
  archive listings for Arch `.pkg.tar.*`/portable archives/own-distribution
  and OSTree-layout Flatpak bundles, squashfs Snap, shebang installers as
  inspection-only). Routing in the bash CLI delegates to the engine when
  content is recognized; extension fallback preserves the legacy smoke
  contract and backends still validate internal structure.
- Passive inspection for every kind (no package code executed): DEB/RPM via
  the proven container preview parser, AppImage via ELF machine + squashfs
  offset (+ optional unsquashfs preview), Flatpak ref/repo via INI metadata,
  Arch via `.PKGINFO`, portable archives via bounded member listing and
  desktop-entry parsing with symlink/traversal warnings.
- Planning selects native (apt/dnf) vs container backends by host family,
  explains the choice, and keeps Arch/portable mutation blocked until M4
  (M6), Snap/`.run`/`.bin` blocked pending separate owner approval.
- Execution delegates to existing backends (appimage_backend, flatpak,
  native_backend, container Engine) and verifies the result before
  returning success; a declined confirmation installs nothing.
  `manager.reinstall_app` AppImage path now routes through the engine.
- Tests: `tests/test_install_engine.py` — misleading-extension magic tests,
  real tar.gz/xz/zip fixtures (portable, Arch, own-distribution, symlink
  flagging), genuine mksquashfs AppImage install+verify and cancellation,
  genuine dpkg-deb DEB inspection (skipped locally: dpkg-deb absent on this
  Arch host; runs in Debian CI). Local suite: 1109 tests OK (skipped=2).

M2 commit `18d21c8`; hosted `tests.yml` 49548791249, `debian-package.yml`
49548798357 and `portable-source.yml` 49548804164 all success at that commit.

## M3 — Identity and desktop integration: PASS

- Canonical identity fields on every inventory record: `architecture`,
  `component_id`, `scope`, `owner`, `update_source`, `location`, real
  `install_date` where recorded (never invented), `icon_valid`.
- Per-field registry merge: container records win package fields,
  launch-monitor-only fields fill gaps instead of being dropped.
- Desktop-entry authority fill for missing name/icon/comment only.
- One icon policy (`catalog_artwork.valid_icon_bytes`): PNG/WebP by full
  decode, SVG by bounded structural checks (no scripts/handlers), XPM by
  header. Applied to AppImage install icons, container preview icons and
  inventory records (invalid icons flagged, UI falls back instead of a
  null pixmap). Existing dummy-byte icon fixtures replaced with real PNGs.
- AppImage installation previews now read the embedded desktop entry:
  `package_meta.display_metadata` returns the real name/comment and a
  validated persisted preview icon instead of the download filename.
- Tests: `tests/test_identity.py` (policy, identity fields, merge, genuine
  mksquashfs preview). Local suite: 1116 tests OK (skipped=2).
M3 commit `051560c`; hosted `tests.yml` 49549426965 success.

## M4 — Transactional recovery: PASS

- Durability: launcher scripts and rewritten desktop entries are fsync'd
  before replace and parent directories synced after (launch_monitor);
  AppImage manifest/entry publishes sync their parent directories;
  catalog artwork cache syncs after atomic replace.
- New read-only `recovery.journal_report`: classifies source-transaction,
  container-export and portable-update journals, quarantines, interrupted
  container operations and possible orphaned AppImage generations without
  mutating anything; lock ordering documented in the module.
- Fault injection (`tests/test_recovery.py`): real subprocess `os._exit`
  mid-publish against SourceTransaction recovers both originals
  byte-exact on reopen; AppImage `wrap_appimage` failure rolls back entry,
  manifest and generation leaving the destination clean; corrupt image
  extracted install leaves nothing behind. Power-loss itself remains
  NOT TESTED (no VM by policy); fsync ordering is by construction.
- Existing per-subsystem journals (source, container export, signed
  portable evidence) are unchanged and remain authoritative; no new-format
  mutating backend was enabled before this acceptance.
- Local suite: 1121 tests OK (skipped=2).

M4 commit `2b5864e`; hosted `tests.yml` 49550021928,
`real-filesystem-recovery.yml` 49550027573 and `portable-source.yml`
49550035634 all success at that commit. **M4 acceptance recorded; M6 mutating
backends are now unblocked (still disabled until implemented and tested).**

## M5 — Diagnostics / doctor / repair: PASS

- New `doctor.py`: `appinstall doctor [--json] [--app ID]` (read-only —
  registry readability, journal classification via M4 recovery, storage
  reserve, container-tool presence without starting containers, passive
  FUSE facts, per-app launcher/manifest/icon/architecture/status checks
  from the canonical identity records) and
  `appinstall repair [--check|--dry-run|--apply --yes] [--app ID]`.
- Repair is plan-first: guided findings are instructions only; the one
  executable repair (regenerating a managed launcher from its recorded
  original desktop text) runs solely on `--apply --yes` (or the GUI
  confirm) and is verified by re-running doctor for that app.
- GUI: the Diagnostics dialog gains Run Doctor / Repair Selected
  (Doctor Plan) actions sharing the same engine; QML delegates to this
  dialog as before. Launch wording unchanged (no success claimed without
  evidence; `detached_or_exited_unverified` stands).
- Tests: `tests/test_doctor.py` — genuine broken-launcher fixture repaired
  and verified, dry-run purity, CLI JSON/exit codes, corrupt registry and
  unknown app reporting. Local suite: 1126 tests OK (skipped=2).

M5 commit `c097d56`; hosted `tests.yml` 49550636851 success.

## M6 — Format expansion: PASS (genuine portable lifecycle locally; Arch lifecycle hosted)

- Arch `.pkg.tar.zst`/`.pkg.tar.xz`: content detection via `.PKGINFO`
  listing, passive inspection, install through `pacman -U --noconfirm`
  (single package transaction, never `-Syu`/partial upgrade; pkexec when
  non-root, direct as root in disposable containers), verified with
  `pacman -Q`. Genuine install/update/remove proof runs in the new
  `arch-package.yml` disposable Arch container via
  `tools/ci_arch_package.py`.
- Portable archives (tar.gz/xz/bz2/zst, zip): safe streaming extraction
  (traversal and link members refused, 4 GiB cap, setuid stripped,
  fsync'd files, reserve check), main-executable/desktop discovery,
  validated icon publication, standalone launcher via the existing
  launch-monitor wrapping, inventory recognition as `portable-archive`,
  and verified removal through diagnostics uninstall (generation confined
  under the portable-apps root). Archive scripts are never executed.
- AppInstall's own portable distribution remains distinct
  (`appinstall-portable`) and goes through the signed updater only.
- Snap/`.run`/`.bin`: detection and inspection only, pending separate
  owner approval (unchanged).
- Tests: `tests/test_portable_arch.py` genuine portable lifecycle +
  traversal/symlink refusal, Arch plan/refusal/argv wiring. Local suite:
  1132 tests OK (skipped=2).

M6 commit `4b63431` plus Arch fixture fixes `e040fc7`, `f95684c`; hosted
`tests.yml` 49551417636 and `portable-source.yml` 49551422513 success at
`4b63431`, and the genuine Arch lifecycle (install v1 -> run -> update v1.1
-> run -> pacman -R) **passed** in disposable-container run 49553321667 at
`f95684c` after correcting the fixture to the current makepkg `.PKGINFO`
dialect (full `pkgver`, `size` key).

## M7 — Downloads, updates, storage: PASS

- Resumable downloads (`url_install.download_url`): `resume_from` sends a
  Range request and continues only on 206 with a matching Content-Range;
  a 200 reply restarts cleanly; size/SHA-256 always cover the complete
  file. `keep_partial` preserves a cancelled/interrupted partial and
  exposes `partial_path` on the exception. TLS pinning, redirect
  validation, size cap and the streaming storage-reserve check are
  unchanged and apply to the remaining bytes.
- Managed updates beyond the existing upstream AppImage (zsync) and
  Flatpak paths: `install_engine.update_managed` installs the new
  AppImage/portable file as a new verified generation first, then removes
  the previous generation/manifest/launcher under the same confinement
  and ownership checks as uninstall; failures in cleanup are reported,
  never hidden, and user data outside generations is untouched.
- Storage intelligence: `staging.usage_report` (portable-apps, containers,
  backups, launch history, staging, artwork cache, free vs reserve) is
  exposed read-only via `appinstall doctor --storage [--json]`, including
  leftover download-staging cleanup *candidates* (listed, never deleted).
- Self-update trust machinery untouched (pinned key, verify-before-parse,
  anti-replay, rotation/retirement).
- Tests: `tests/test_updates_storage.py` — resume splicing/restart/offset
  refusal, keep-partial on cancel, genuine two-version managed AppImage
  update, storage counts/candidates. Local suite: 1138 tests OK
  (skipped=2).

## M8 — CachyOS/KDE hardening: PENDING

M7 commit `fc5ecf4`; hosted `tests.yml` 49554401302 success. M8 commit
`461cb71`; hosted at that commit: Arch lifecycle 49554933060, PyQt6 probe
49554933390 (PyQt6-only fallback + QML smoke), Dolphin MIME smoke
49555000424, Wayland (Weston) smoke 49555005559, X11 GUI smoke 49555012953
and `tests.yml` 49555020226 — all success. These are hosted/headless
evidences; physical CachyOS/KDE rows in `docs/V2_M8_OWNER_CHECKLIST.md`
remain NOT TESTED, and Dolphin dispatch stays intermittent/undiagnosed
(hosted pass does not close it).

## M9 — Independent security/reliability audit: PASS (findings fixed)

Two independent reviews (security + reliability) of the v2 diff produced
1 CRITICAL, 2 HIGH (security) + 4 HIGH (reliability), 5+9 MEDIUM and
15 LOW findings. All CRITICAL/HIGH/MEDIUM are fixed and regression-tested:

- **CRITICAL bsdtar option injection**: member names from untrusted
  packages could be parsed as bsdtar options (`--use-compress-program`)
  executing during passive inspection. Members starting with `-` are
  rejected and `--` terminates options in `container_backend.archive`
  and `install_engine._member_bytes`; regression fixtures assert no
  marker command runs (`tests/test_m9_hardening.py`).
- **Portable desktop injection**: all archive desktop metadata now goes
  through the AppImage-grade sanitizers (flattened control chars,
  category allowlist, Terminal whitelist, desktop-quoted Exec, validated
  or themed-only Icon); duplicate archive members refused.
- **Icon validation**: strict magic dispatch (PNG/WebP never fall through
  to text checks), SVG parsed as XML with DOCTYPE/entities, scripts,
  styles, foreignObject, event handlers and external references refused,
  XPM headers bounded; Qt-unavailable falls back to header bounds only.
- **Resource bounds**: bsdtar listings stream with entry caps (no
  over-cap fallback re-list), ZIP entry count pre-checked from EOCD,
  AppImage preview extraction guarded by the same extracted-size/free
  check as install.
- **Arch/native/flatpak trust**: root-level `.PKGINFO` in a real
  `.pkg.tar.{zst,xz}` name required (no nested decoys), pkgname
  validated, and privileged installs execute only a staged copy whose
  re-computed SHA-256 equals the inspected hash.
- **Resume**: strict Content-Range arithmetic, exact-size completion,
  partials bound to URL/size/prefix-hash sidecars (If-Range sent),
  single-fd O_NOFOLLOW seeding with byte counting, source partial
  consumed on success, empty temp dirs no longer leaked.
- **Phantom-record family**: uninstall checks launcher ownership and
  confinement *before* deleting payloads (all formats), tolerates
  already-removed generations, and always clears the registry record on
  completed removals; managed-update cleanup steps are independent with
  registry removal always attempted; doctor only offers executable
  launcher repair when the payload exists and the format is not a
  container re-export, and verifies *all* app failures afterwards.
- **Cache integrity**: registry reads are single-snapshot (fd fstat +
  bytes + hash), returns are deepcopy-isolated, `manager.repair_launcher`
  re-reads fresh records; flatpak list memoized (5s, env-scoped).
- **Workers/catalog**: dedup hits register their own deadline,
  `run_bounded` normalizes expiry to TimeoutError, shutdown from a
  worker downgrades instead of raising, icon fetches share one bounded
  pool with per-chunk deadline checks.
- **Durability/misc**: staged package/preview-icon caches revalidate
  content and publish atomically; fsync before replace in AppImage
  publish, portable extraction directory syncs, temp-file cleanup on
  launcher write failures, staging ancestors/parent-symlink and fchmod
  hardening, container Engine close discipline, portable-update staging
  errors become clean PortableUpdateErrors, doctor sections degrade to
  findings instead of crashes, GUI job cleanup, bounded shell detection
  with accurate pre-confirm rejection of unhandled kinds, Flatpak bundle
  appid derivation with adoption warnings.

Residual accepted limitations (documented, LOW): `inspect_package`
still reads a selected local package into memory (local file chosen by
the user; listings are now capped) and update/doctor operations rely on
single-user GUI serialization rather than cross-process locks beyond
the existing registry locks.

Local suite at this commit: 1148 tests OK (skipped=2). New regression
coverage in `tests/test_m9_hardening.py`, `tests/test_workers.py`,
`tests/test_updates_storage.py`.

M9 commit `b774d67`; hosted Arch lifecycle 49559973997 and PyQt6 probe
49559974022 success at that commit (plus `tests.yml` at every prior
milestone commit cited above).

## M10 — Final qualification and release preparation: PASS (candidate ready)

- Final benchmarks vs the frozen v1.10.4 baseline in
  `docs/V2_RELEASE_CANDIDATE.md` with raw samples in
  `docs/V2_M10_BENCHMARKS.json` (CLI 0.0056 s / 12,568 KiB PASS; idle CPU
  0.1 % PASS; repeat inventory 1.23 ms; idle RSS 150,772 KiB and portable
  347,171 B NOT MET — documented with the measured Qt baseline, not
  forced; interactive readiness NOT TESTED).
- Release docs: `CHANGELOG.md` 2.0.0 candidate section, README format/CLI
  coverage (doctor/repair, Arch, portable, engine updates),
  `docs/V2_RELEASE_CANDIDATE.md` (matrices, limitations, owner procedure).
- Publication-gate scripts (`verify_owner_tag.py`,
  `verify_release_assets.py`) made directly executable from the repo root
  (no PYTHONPATH), verified by `--help` probes and the release test suite.
- Hosted matrix at candidate commit `2aa87fb` — all success:
  arch-package 49564412248, pyqt6-probe 49564412242, tests 49564483452,
  release-candidate 49564490253, stable-readiness 49564497287,
  portable-source 49564505296, debian-package 49567733797,
  fedora-rpm 49567739155, arm64-native 49567747871, dolphin-mime-smoke
  49567756083, wayland-smoke 49567761827, x11-gui-smoke 49567767840,
  real-filesystem-recovery 49567772792. (An earlier matrix at `023c87f`
  exposed stale PKGBUILD sums for the edited README/CHANGELOG; fixed in
  `2aa87fb` and the full matrix rerun at that exact commit.)
  Release-candidate artifact sizes (GitHub artifact archives):
  arch 377,481 B, portable 348,767 B, rpm 317,936 B, deb 309,220 B.
  This closing docs commit follows `2aa87fb` and changes documentation
  and benchmark evidence only.
- No signing, tagging, merging, or publishing performed. v2.0.0 is a
  candidate for owner review and owner-operated publication only.

## Final release preparation (post-M10) — candidate `8eff068`

- Version migration complete: `appinstall` VERSION, PKGBUILD `pkgver`,
  `install.sh` INSTALLER_VERSION, README/INSTALL/TRUST examples and
  RELEASE_NOTES all declare 2.0.0 (historical v1.10.4 references preserved
  in baseline/history docs); GUI About now displays the version read from
  the CLI declaration. PKGBUILD checksums regenerated; version-consistency
  tests pass.
- Publication infrastructure: new `publication-gate-v2.0.0.yml`
  (verify-only; pinned key, signed-tag owner check, exact merge commit,
  automatic push-triggered main build required, all four attestations,
  signed-manifest size/SHA-256 verification, sequence asserted ==101
  and >100 after signature verification) and `docs/RELEASE_PROCEDURE_V2.md`
  (automatic push build — manual dispatch explicitly rejected; separate
  `release-evidence/v2.0.0` branch for manifest+signature; draft-first
  publication with post-upload verification). The gate workflow is not
  dispatchable until it lands on the default branch (GitHub API 404
  pre-merge, verified); the historical v1.10.4 gate is unchanged.
- GUI/MIME routing finished: Arch/portable archive MIME types declared
  consistently across desktop entry, installer, integration and desktop
  probe (14 total); drag-drop classification is content-first; the bash
  double-click dispatcher confirms then routes arch/portable through the
  engine (genuine bash-routing test). Snap/AUR/executable installers
  remain inspection-only.
- Upgrade evidence: genuine signed v1.10.4 (sequence 100) -> v2.0.0
  (sequence 101) portable upgrade through the installed signed updater
  with a disposable key — launcher reports 2.0.0, floor advances,
  launchers/user files preserved (`tests/test_v2_upgrade.py`; skips only
  under root containers where the updater refuses root by design).
- Final matrix at exact candidate `8eff068` — all 13 success:
  arch 49590009526, pyqt6 49590009194, tests 49590099759, portable
  49590107792, debian 49590116345, fedora 49590124294, arm64 49590131385,
  release-candidate 49590139644, stable-readiness 49590148924, dolphin
  49590157665, wayland 49590165960, x11 49590174084, real-filesystem
  49590183303. Artifacts downloaded and verified locally: SHA256SUMS OK;
  portable internal VERSION=2.0.0, Arch .PKGINFO pkgver=2.0.0-1, DEB
  control Version 2.0.0-1, RPM header 2.0.0-1 (sizes: arch 378,590 B,
  portable 349,553 B, rpm 331,316 B, deb 309,796 B).
- Local suite at `8eff068`: 1169 tests OK (skipped=2).
- Owner physical acceptance procedure: `docs/V2_FINAL_OWNER_TESTING.md`
  (isolated profile, disposable fixtures; physical rows NOT TESTED).
  No signing, tagging, merging, or publishing performed.

## Owner physical acceptance (2026-12-15) — 19/19 confirmed PASS

Owner-confirmed on the physical CachyOS/KDE Wayland device against the
accepted candidate (`8eff068`): GUI 8/8 PASS (startup, responsiveness,
navigation, search), AppImage installation 5/5 PASS (correct preview
name and icon, installation), application lifecycle 6/6 PASS (inventory
access/accuracy in the confirmed scope, launching, uninstall, inventory
removal). Recorded in `docs/V2_FINAL_OWNER_TESTING.md` §5.

Still NOT TESTED (not performed, not claimed): KDE menu appearance,
KRunner, taskbar grouping, Dolphin dispatch, physical lifecycles for
DEB/RPM/Flatpak/Arch/portable formats, timed interactive startup,
themes/scaling, session persistence, and physical doctor/repair rows.

Final pull request `v2.0.0-development` -> `main` prepared from this
branch at the docs-only evidence commit following `8eff068` (accepted
code unchanged). No merge, signing, tagging, or publishing performed;
publication remains owner-operated per `docs/RELEASE_PROCEDURE_V2.md`.
