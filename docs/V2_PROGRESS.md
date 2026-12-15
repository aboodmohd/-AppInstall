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

## M3 — Identity and desktop integration: PENDING

## M4 — Transactional recovery: PENDING

## M5 — Diagnostics / doctor / repair: PENDING

## M6 — Format expansion: PENDING (mutating backends blocked until M4)

## M7 — Downloads, updates, storage: PENDING

## M8 — CachyOS/KDE hardening: PENDING

## M9 — Independent security/reliability audit: PENDING

## M10 — Final qualification and release preparation: PENDING
