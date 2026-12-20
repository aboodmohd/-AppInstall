# AppInstall v2.0.1 — Desktop Reliability & UI Refresh: progress

Branch `v2.0.1-development` from published v2.0.0 production commit
`4a2f36fb2f49e6673e552494d0e3adc0ad37a4e3` (signed tag `v2.0.0`). The
v2.0.0 release and assets are preserved; nothing is merged to `main`.

## Final hardening round: shortcut race close + Exec escaping (`8b1b2de`)

The remaining findings on the shortcut path are closed in two commits on
top of `5a56d9b`, following the owner's physical acceptance recorded below
(AppImage installer 7/7; desktop shortcut creation and removal passed):

- `4841507` — `test(shortcuts): add race and Exec-escaping reproducers`:
  11 failing reproducers. Symlink, customized-file and in-place-edit swaps
  injected between validation and the atomic write/removal must be refused
  and preserved; post-write verification must not follow symlinks; Exec
  arguments must be quoted for all reserved characters, literal percents
  doubled, and launcher paths with control characters or `=` refused
  (Desktop Entry Spec 1.5 §7). RED verified before the fix.
- `8b1b2de` — `fix(shortcuts): close the validation/write race and complete
  Exec escaping`: writes and removals re-verify the target immediately
  before the atomic operation — `O_NOFOLLOW` opens with fstat validation,
  an inode-and-content re-check before rename/unlink, lstat-based
  post-write verification, and mkstemp-based records writes. A symlink,
  customized file, or in-place edit swapped in concurrently is refused and
  preserved instead of clobbered or deleted. Exec escaping now follows the
  spec: reserved-character quoting, backtick/dollar escaping, doubled
  literal percents, file-level value escaping, and refusal of launcher
  paths containing control characters or `=`. The PKGBUILD `b2sums` entry
  for `desktop_shortcuts.py` is refreshed and the checksum gate passes.

Tests: the shortcut suite is 30/30 green (19 existing + 11 new); the
affected surfaces (`test_uninstall_shortcut_cleanup`,
`test_adversarial_hardening`, `test_manager_qml`) are 152/152 green.

Full local suite on an isolated disk-backed TMPDIR (btrfs; this host's `/tmp`
is tmpfs): **1251 tests, OK (skipped=2), zero failures**. The 12 staging
tests that failed on tmpfs in the previous run all pass once `TMPDIR` points
at a disk-backed filesystem, confirming those failures were environmental
and not regressions; the 11 new shortcut reproducers pass in-suite.

### Artwork-provider smoke kit

`tools/smoke_artwork_provider.py` is an isolated physical smoke test for the
`163bc53` cached-image artwork provider. Run `python3
tools/smoke_artwork_provider.py` (exit 0 = PASS; needs mksquashfs, bsdtar,
zstd on PATH). It regenerates every Ember capture with the current tree via
the proven capture harness as a subprocess (disposable HOME/XDG tree, no
live-installation contact) and compares each PNG pixel-for-pixel against the
qualified baselines in `evidence/v201-ember` (captured at `13cf772`, before
the optimization). Deterministic rows — real AppImage/deb artwork and the
drawn worker/letter-tile UI — must match exactly and decide the verdict;
icon-theme-dependent review rows are reported for information only.

### Cross-dialog artwork leak (found by the kit, fixed)

The kit's first run failed: every review row after the first rendered the
first dialog's artwork. Root cause: the scene graph caches `image://`
responses per URL, and each `EmberDialog` numbered its artwork keys from its
own dict (`art0` first). While an earlier dialog was still alive — the real
review → result flow rejects without draining `deleteLater()` — the next
dialog's `Image` was served the earlier dialog's cached pixmap. The
data-URI baseline never hit this because its URIs were unique per content.
Confirmed with a minimal two-dialog reproducer (AppImage → rpm rendered the
AppImage logo) and a 13-dialog loop (every row after the first inherited
row 1's pixels). Fix `f8df9e0` numbers artwork keys from a process-wide
counter; the RED reproducer `029a017` fails at that commit and passes with
the fix. The cached-image delivery is preserved: no PNG encode, no base64,
one provider request per artwork.

After the fix the kit passed, and it gained a `TEXT` status for the two
harness inputs that are not byte-reproducible across runs: the fixture's
random temp-directory path drawn in the SOURCE label, and the phase of the
indeterminate progress indicator at the 300 ms grab (an infinite
`SequentialAnimation` in `EmberSplit.qml`). Both bands were measured from
the diffs and confirmed harness-inherent by rerunning the `13cf772`
baseline in this environment, which shows the same two bands against the
stored baseline; rows without either input (success, failure, details) are
byte-identical. The artwork region and every other pixel stay fully strict.
Final result: 12/12 core rows (6 byte-identical, 6 text-band-only), 28
text-only rows, 0 differing review rows, exit 0.

### Final suite at `c2c57af` (final tip)

The leak fix (`f8df9e0`) changed `ember_ui.py`, and the full suite on the
changed tree caught the missing `b2sums` refresh via
`test_pkgbuild_source_checksums` (1252 tests, 1 failure, `ember_ui.py`).
Refreshed in `c2c57af` (`chore(pkgbuild)`); the checksum gate passes. Final
full suite on the final tip `c2c57af`, isolated disk-backed TMPDIR (btrfs):
**1252 tests, OK (skipped=2), zero failures** — the +1 over the earlier
1251 is the artwork-leak reproducer. Commit chain tip: `4fe529d` (kit +
docs) → `c2c57af` (b2sum refresh), pushed to `v2.0.1-development` only.

### Hosted matrix (non-publishing) at the final tip

All 13 workflows were dispatched on `v2.0.1-development` with every run's
head SHA verified. First dispatch at `4fe529d`: 11 of 13 `success` —
portable-source `49884651607`, fedora-rpm `49884662352`, arm64-native
`49884668842`, dolphin-mime-smoke `49884685587`, wayland-smoke
`49884692921`, x11-gui-smoke `49884699517`, real-filesystem-recovery
`49884705345`, arch-package `49884712549`, pyqt6-probe `49884717663` (all
green at `4fe529d`, which differs from the final tip only in the PKGBUILD
`b2sums` line none of these read). The two workflows that run the checksum
gate (`tests`, `stable-readiness`) and the pacman builder (`release-candidate`,
whose `makepkg` validates `b2sums`) failed at `4fe529d` on the stale digest
and were re-dispatched at `c2c57af`: tests `49887306857`, stable-readiness
`49887313510`, release-candidate `49891733376` — all `success`. Net: 12 of
13 workflows green; no release or signing job was dispatched, and `main`,
the signed v2.0.0 tag and the v2.0.0 release assets are untouched.

`debian-package` failed all three attempts on external infrastructure, each
root-caused with host-side evidence:

1. Attempts 1–2 (`49884656463`, `49891728051`): only the Ubuntu 24.04
   container fails, fetching
   `libpython3.12t64_3.12.3-1ubuntu0.19_amd64.deb` from
   security.ubuntu.com with HTTP 404 (CDN IPs 91.189.91.82/.83). Root cause,
   proven from the host: the .deb carries `Last-Modified: 2026-12-16
   15:05:00 GMT` (published hours before the runs), the noble-security index
   references it, the modern edge block 185.125.190.x serves it (HTTP 200 on
   all three IPs), while the legacy block 91.189.91.x returns a plain Apache
   404 on all three IPs that `Cache-Control: no-cache` does not bypass — the
   legacy nodes have not picked up the 15:05 publication, and GitHub runners
   resolve to that block. The other three matrix images (Ubuntu 26.04, Mint
   22, Debian 13) pass in both runs: package build, signed-repo install,
   launch, uninstall and user-data preservation are verified on three real
   distros.
2. Attempt 3 (`49901569157`): all four containers fail earlier, at image
   pull — `429 Too Many Requests` from `auth.docker.io` (Docker Hub
   anonymous-pull rate limiting; the same images pulled fine in both earlier
   runs). Transient and external.

Noble coverage stands in the matrix regardless: `wayland-smoke` and
`x11-gui-smoke` run on `ubuntu-24.04` runners and are green. Retry path for
the blocked row once both upstream conditions clear:
`gh workflow run debian-package.yml --ref v2.0.1-development`. No code-side
fix exists or is appropriate on the frozen branch: the 404 is an origin-side
gap on Canonical's legacy edge, and pinning IPs or swapping mirrors would be
an invasive workaround for someone else's sync bug.

### Limitations (final hardening round)

- A residual microsecond window remains between the final inode/bytes
  re-check and the `rename`/`unlink` itself; this is inherent to POSIX
  rename/unlink and cannot be closed without a lock the filesystem does not
  offer. It is documented here, not silent.
- The owner's physical acceptance predates this race-closing fix. The fix
  preserves the user-visible creation/removal behaviour and only adds
  refusal of concurrently-swapped files, so the acceptance stands; the new
  race-refusal and Exec-escaping paths are verified with fixtures and
  injected swaps, not on a physical desktop.
- Physical KDE Wayland and GPU rendering of the optimized artwork path remain
  NOT TESTED. The smoke kit verifies pixel-identity offscreen on the owner's
  machine (catching environment-specific regressions in their Qt, fonts and
  icon theme); a real Wayland/GPU session is still the only full physical
  check and remains pending owner review.
- The `debian-package` Ubuntu 24.04 container row is unverified: blocked by
  two upstream conditions outside this repository (Canonical's legacy edge
  missing the `libpython3.12t64` .deb published 2026-12-16 15:05 UTC, and
  Docker Hub anonymous-pull 429s). The other three distro rows and the
  noble-runner GUI workflows are green; re-run the workflow once both clear.

## v2.0.1 production hardening: shortcuts, uninstall, Ember performance

After the owner's physical acceptance (AppImage installer 7/7 checks;
desktop shortcut creation and removal passed, with the entry created mode
755) and approval of the Ember Split visual design (unchanged by the work
below), three commits harden the branch on top of the qualified candidate:

- `e607e1cb2eaad70d7b7d1a5227daeba667829050` —
  `feat(shortcuts): harden desktop shortcut creation`: symlinks are
  refused (never written through), paths are traversal-contained,
  desktop-entry fields are injection-free, Exec quoting handles spaces,
  writes are atomic with an ownership check; customized shortcuts are
  preserved. 19 hardening/helper tests.
- `139a23ac62191a8a3cb9d47702abdb606aaad1d5` —
  `feat(uninstall): remove the managed desktop shortcut on uninstall`:
  idempotent, never-raises cleanup wired into the deb/rpm uninstall
  paths; a customized shortcut is left in place and reported as pointing
  to a removed app. 3 end-to-end + 2 container tests.
- `163bc53d5db0286b08744a6e3e0a7502e670bd03` —
  `perf(ui): deliver Ember artwork as a cached image`: the scene receives
  the exact pixmap through a QQuickImageProvider (`image://` URL) instead
  of a base64 PNG data URI — no PNG encode, no base64 round-trip, no
  QML-side decode; icon lookups are cached (bounded LRU) so the failure
  path no longer repeats metadata inspection; the platform name is read
  once per dialog. The approved design is unchanged: identical pixels,
  layout and motion gating.

### Measurements (host, offscreen software rendering, five runs)

- Re-qualification at the exact candidate (`139a23a` vs v2.0.0 `4a2f36f`):
  all four dialogs keep the qualified profile — review 545→758 ms paint,
  70952→116404 KiB peak; progress 559→728 ms; success 498→727 ms;
  failure 536→709 ms
  (`evidence/v201-ember/ember-recert-139a23a.json`).
- Optimization delta (`139a23a` → `163bc53`): first paint improves
  42–66 ms on every dialog (review 692.7→647.0, progress 682.4→637.7,
  success 679.3→613.1, failure 673.2→630.9 ms); idle/peak RSS drops
  ~9.5 MiB on the three static dialogs (review −9656/−9692 KiB, success
  −9476/−9444, failure −9472/−9400); progress idle is unchanged within
  noise (+172 KiB); CPU flat or lower
  (`evidence/v201-ember/ember-opt-163bc53.json`).

### Duplicate-installation verification

`tests/test_duplicate_installation.py` (11 tests) passes with disposable
fixtures and injected package-manager queries: native+source duplication,
shadowed and stale entries, the legacy uninstaller, and repeated source
installs staying single-entry are all detected; migration is
ownership-verified only, keeps timestamped backups, preserves trust state,
never removes modified/foreign entries, and guides (never auto-removes)
when the source is newer. Doctor reports duplicate installations as fail
with the `migrate-duplicates` repair.

### Hosted matrix (non-publishing) at `163bc53`

All 13 runs report `success` with head SHA `163bc53` (verified per run):
tests `49869873708`, portable-source `49869882727`, debian-package
`49869893243`, fedora-rpm `49869905216`, arm64-native `49869915741`,
release-candidate `49869924652`, stable-readiness `49869934438`,
dolphin-mime-smoke `49869944558`, wayland-smoke `49869953466`,
x11-gui-smoke `49869963769`, real-filesystem-recovery `49869974794`,
arch-package `49869985636`, pyqt6-probe `49869994577`. No release or
signing job was dispatched; `main`, the signed v2.0.0 tag and the v2.0.0
release assets are untouched; only `v2.0.1-development` is pushed.

### Local suite at `163bc53`

1240 tests; only the 12 known environmental failures remain (all
`No disk-backed staging directory with enough free space` — this host's
`/tmp` is tmpfs; proven pre-existing on the clean tree). No regressions.

### Limitations (post-hardening)

- Physical KDE Wayland, hardware rendering and real window management
  remain NOT TESTED for the optimized artwork path (offscreen only); the
  pixels are identical by construction and the QML scene is unchanged.
- The PyQt6 provider path is exercised by the hosted `pyqt6-probe` run
  (success); no local PyQt6 install was available.
- Duplicate-install diagnostics on the owner's own machine were not run
  (live installation untouched by design; fixtures only).

## Ember Split — qualified at `13cf772`, physical owner acceptance PASSED

The selected A interface supersedes the earlier Widgets visuals. RED → implementation:
host `2691848` → `8431948`; deployment `f7147dd` → `0eceab2`; review
`8ecd8ee` → `b01a6b0`; container `aedc306` → `72feadd`; dispatch
`f8e1962` → `44295d9`; URL `23545fd` → `becc19f`; matrix `d2c38ce` → `13cf772`.
Candidate: `13cf7727d0b4c7f69ecb678e60696926537fe77d`.

### Hosted matrix (non-publishing) at the candidate

All 13 runs report `success` with head SHA `13cf772` (verified per run). Run
IDs: tests `49810427570`, portable-source `49810520437`, debian-package
`49810520767`, fedora-rpm `49810520244`, arm64-native `49810519897`,
release-candidate `49810520424`, stable-readiness `49810520449`,
dolphin-mime-smoke `49810520189`, wayland-smoke `49810520071`, x11-gui-smoke
`49810525045`, real-filesystem-recovery `49810525409`, arch-package
`49810520292`, pyqt6-probe `49810527104`. No release or signing job was
dispatched. `main`, `origin/main`, the signed v2.0.0 tag, sequence 101 and the
v2.0.0 release assets are untouched; only `v2.0.1-development` is pushed.

### Evidence and measurements

- Captures: [evidence/v201-ember](../evidence/v201-ember/README.md) — review for
  all 13 formats plus worker, verified result, missing-identity failure and
  expanded details, dark and light, PySide6 6.12.1 software-rendered offscreen
  940×620 at scale 1; [index.json](../evidence/v201-ember/index.json) pairs each
  PNG with its fixture hashes. No prototype strings, no hidden warnings.
- Benchmarks: [dialogs.json](../evidence/v201-ember/dialogs.json), baseline
  `4a2f36f` (v2.0.0) vs candidate; five alternating paired runs. All four dialogs
  regressed first-paint latency and idle/peak RSS (e.g. review 594→1136 ms,
  71292→116628 KiB idle); progress used less CPU (2.543→1.890 %); static dialogs
  stayed below 0.1 % CPU. Recorded at `becc19f`, before the `13cf772`
  qualification fixes (zstd portable extraction, deb installed-status
  verification, a source-label accessibility/elide tweak, a Glow comment); those
  changes do not touch the dialog paint path, so the figures represent the
  candidate's UI cost. Re-run on request.

### Limitations

- Physical KDE Wayland, hardware rendering, real window management and real
  HiDPI/fractional scaling remain **NOT TESTED** (offscreen captures only).
- Duplicate-install diagnostics on the owner's own machine were not run
  (live installation untouched by design; fixtures only).
- Idle RSS and portable-size targets remain as documented for v2.0.0.

### Physical owner acceptance checklist

- [ ] Install/launch each of the 13 package formats on a real desktop; confirm
      review → progress → verified result, and that declined, unknown-identity or
      unverified-remote paths never show success.
- [ ] Ember Split matches Prototype A (artwork rail, glow, amber action, warning
      and footer, typography, visible focus) in light and dark.
- [ ] Keyboard traversal, Enter/Space, Escape via host policy, focus movement on
      stage change, and reduced-motion (animations stop when inactive).
- [ ] My Applications, duplicate detection/migration and desktop shortcuts intact.
- [ ] No continuous rendering / idle CPU on older Intel integrated graphics.
- [ ] No merge, tag, signing or publication occurred; branch-only work.

## M0 — Investigation & baseline: PASS (`e976a76`)

- Root causes recorded in `docs/V2_0_1_M0_FINDINGS.md`: user-scope
  desktop-id shadowing of the native entry, stale Exec targets after
  partial removal, legacy `appinstall-uninstall` leftovers; KDE
  symlink/trust overlay behaviour (path-based mitigation, no global
  setting touched).
- Before-screenshots: `evidence/v201-before/` — 22 PNGs (confirm review
  for 7 formats, container preview, URL installer, success/failure;
  light+dark), captured by `tools/capture_v201_dialogs.py` in isolated
  profiles. No live installation was modified.

## M1 — Duplicate prevention & migration: PASS (`6ebfd94`)

- `installation_audit.py`: injectable read-only detection of native
  (pacman/dpkg/rpm), source/portable (launcher + deployment.json),
  system/user desktop entries, stale/generic Exec targets, version
  mismatches and the legacy uninstaller.
- Doctor: `duplicate-installation` check (pass/fail/unknown) with a
  guided `appinstall migrate-duplicates` repair.
- Migration: ownership-verified only (deployment.json-recorded files),
  timestamped backups under state home, trust state/containers/
  registries/user data untouched; newer-source installs are guided,
  never auto-removed; repeated installs stay single-entry (tested).

## M2 — Clean desktop shortcuts: PASS (`ea50053`)

- My Apps menu: **Add to Desktop** / **Remove Desktop Shortcut**
  (visible when a standalone launcher exists; new `hasStandaloneLauncher`
  model role + bridge slots).
- `desktop_shortcuts.py`: regular executable `.desktop` files (never
  symlinks) in `XDG_DESKTOP_DIR` from `user-dirs.dirs` (localized names
  honored), real icon/name/standalone launcher preserved, content-hash
  ownership records, duplicate retirement, user-customized shortcuts
  never overwritten or removed.

## M3 — Installation confirmation UI: PASS (`eb335cb`)

- `confirm.py` redesigned in the shared design system (`ui_style.py`:
  detail cards, metadata chips, amber security banner, section labels,
  detail toggles): large icon (real, themed, or letter-tile fallback),
  prominent name, format/size chips, grouped Installation Details card,
  visible security warning, collapsible Advanced details, subtle
  Diagnostics access, one primary Install + ghost Cancel, keyboard
  focus on Install, accessible names, native accent color (no purple
  default), palette-derived light/dark.
- Applied consistently: AppImage, Flatpak bundle/ref/repo, DEB/RPM
  (confirm + container_ui banner/cards), Arch and portable archive
  (engine flows already routed through confirmation in v2.0.0).
  All safeguards retained (exit codes 0/1/2/3, probe mode, strategy and
  container warnings text unchanged).

## M4 — Progress & results: PASS (`08cbf96`)

- `result_ui.py` redesigned: SuccessDialog (icon+name, green verified
  banner, Open Application primary + Done), FailureDialog (icon,
  headline, category chip, red banner, collapsible Technical details,
  View Logs/Copy Details, Retry only when caller-proved safe).
- `ProgressPanel`: stage label + determinate-or-indeterminate bar
  (percentages never faked) + optional real cancel callback; adopted by
  `container_ui.Workflow` (stage text/bar preserved via compatibility
  aliases). URL installer progress page shares the design stylesheet.
  Success shown only after backend verification (unchanged contract).

## M5 — Performance & regression: PASS

- Full isolated suite: **1195 tests OK (skipped=2)** at the M5 test
  commit set; redesign robustness (`tests/test_redesign_robustness.py`):
  long names, missing icons (letter tile), small screens, 1.5x scaling,
  light/dark stylesheet application, progress-panel honesty modes.
- Measurements (host, `tools/benchmark_m0.py --populated`, 3 runs):
  CLI warm 0.005 s / 12,608 KiB peak; QML smoke warm 1.117 s / 151,288 KiB;
  idle CPU 0.1 % (timer enabled); idle RSS 152,172 KiB; first/repeat
  inventory 26.0 ms / 1.2 ms. No regression vs v2.0.0 baseline
  (0.0056 s, 1.22 s, 0.1 %, ~150,772 KiB); dialog code paths are not
  startup hot paths. Raw JSON: `/tmp/opencode/v201-bench.json` (host-local).
- After-screenshots: `evidence/v201-after/` (22 PNGs, same fixtures).
- Hosted matrix at exact candidate `305263c85b399ec29f3d066d3d5ad5753b7ccec1`
  — all 13 success: tests 49788506425, portable 49788512355, debian
  49788517179, fedora 49788522340, arm64 49788527499, release-candidate
  49788531997, stable-readiness 49788537155, dolphin 49788541164,
  wayland 49788545652, x11 49788551019, real-filesystem 49788556884,
  arch 49788562876, pyqt6 49788568317. (An earlier matrix at `847352b`
  exposed a host-dependent `which()` gate in native detection and a
  dialog-subclass signature mismatch in the lifecycle tool; both fixed
  and the full matrix rerun at `305263c`.)
  Local suite at `305263c`: 1195 tests OK (skipped=2).

## Limitations

- Physical KDE trust/menu behaviour for the new shortcuts, and the
  redesigned dialogs on a real Wayland session, remain **NOT TESTED**
  pending owner review (offscreen captures only).
- Duplicate-install diagnostics on the owner's own machine were not run
  (live installation untouched by design; fixtures only).
- Idle RSS and portable-size targets remain as documented for v2.0.0.

## UI direction reset — Qt Quick prototypes (resolved: A selected, shipped as Ember Split)

- Owner review rejected the M3/M4 Qt Widgets dialog redesign as still
  reading as a traditional Qt utility. That work remains on the branch,
  but it does **not** have visual sign-off and must not be treated as
  final.
- Before any production dialog is replaced, three genuinely different
  Qt Quick/QML directions were built from scratch under
  `prototypes/v201_ui/` (throwaway, untracked payload, demo data only;
  no Python backend, security check, confirmation gate or exit-code
  contract is connected to them):
  - **A — Ember Split** (940 × 620): artwork rail + content pane,
    vertical progress checklist.
  - **B — Halo Focus** (760 × 760): centered column with a halo ring
    carrying progress/outcome state.
  - **C — Studio Canvas** (1000 × 660): hero band + tonal control deck
    that rises upward when technical details expand.
- Review captures: `evidence/v201-ui-prototypes/` — 36 offscreen Qt
  Quick software-renderer PNGs (all variants × four stages × dark/light,
  plus expanded technical details) and `index.html` gallery. Reproduce
  with `python3 prototypes/v201_ui/run_prototype.py --variant A|B|C
  --theme dark|light --stage review|installing|success|failure
  [--details] --screenshot <png>`.
- Checked offscreen: no Qt warnings for any variant/stage; interactive
  installing→success animation, variant switching and resize, and
  theme/details bindings. **NOT TESTED:** physical KDE Wayland
  appearance, hardware-rendered captures, real window-manager behavior.
- No merge, tag, signing or publication. Owner selected direction A, which
  is implemented as Ember Split (see the qualification record at the top of
  this log); physical owner acceptance of the shipped UI remains pending.

## Arch/CachyOS release qualification (v2.0.1, owner hardware) — PASS

- Version bump `3d1a3f6`: PKGBUILD `pkgver`, `appinstall` `VERSION`,
  `install.sh` `INSTALLER_VERSION` and the RELEASE_NOTES heading aligned on
  2.0.1; b2sums refreshed via `updpkgsums` (78 entries verified, only the
  four edited sources changed). Gates: `ci_release_notes_gate` PASS,
  `test_release_version` + `ReleaseMetadataTests` 6/6, parameterized
  `test_v2_upgrade` 19/19 OK (genuine signed v1.10.4 -> 2.0.1 upgrade).
- Native `makepkg` build on the CachyOS host (Intel HD 6000 machine):
  `abood-appinstall-2.0.1-1-any.pkg.tar.zst` (372 KB) built cleanly.
- Real-package lifecycle in a disposable `archlinux` podman container on
  the owner host kernel: installed the **published v2.0.0 asset**, planted
  user data, upgraded with `pacman -U` to the locally built **2.0.1**,
  user data survived, offscreen launch smoke alive at timeout (rc 124),
  CLI `--version`/`--help` PASS, `pacman -R` removed the package.
- Removal audit: all 109 package-owned paths removed by `pacman -R`
  (desktop file, KIO service menu, icons, binary, lib dir); the only
  residue was root-created `__pycache__` from the container's launch smoke
  — impossible in the owner's unprivileged session.
- Hosted CI re-dispatched at `3d1a3f6`: Release Metadata, release-candidate
  (all four formats, bundle named `appinstall-v2.0.1-release-candidate`),
  installer-tests and arch-package lifecycle **green**; tests and
  stable-readiness running. debian-package remains externally blocked
  (Canonical legacy-edge sync + Docker Hub rate limit), unchanged.
- Live-host survey (read-only) recorded for physical owner testing:
  a 10-byte `~/.local/bin/abood-appinstall` stub shadows `/usr/bin` in
  PATH; a stale user-scope KIO service menu (Exec into a removed `/tmp`
  path) shadows the package's system entry; a source install exists under
  `~/.local/share/appinstall`. The new M1 duplicate detection reports all
  three and its `migrate-duplicates` plan retires the stub launcher —
  exactly the guided repair the physical test exercises.
- Physical KDE Wayland acceptance (Ember Split responsiveness, RAM/idle
  CPU on Intel HD 6000, shortcuts, Dolphin menu, uninstall cleanup) is
  the remaining owner gate; copy-paste commands delivered with the
  release report. No merge, tag, signing or publication performed.
## Owner physical-test bug fixes (v2.0.1, CachyOS KDE Wayland) — PASS

The owner physically tested `abood-appinstall 2.0.1-1` on CachyOS KDE
Wayland and reported six issue categories. Each was fixed on
`v2.0.1-development` test-first; the owner's live application data and
existing installations were never modified (verified read-only after
every fix; live doctor ends at 9 pass / 0 warn / 0 fail across the four
registered apps).

1. **Doctor false-positive orphan generations** — `recovery.journal_report()`
   now cross-references AppImage generation directories against completed
   install manifests and launcher records before flagging orphans;
   referenced generations are never flagged, genuine-abandonment detection
   is preserved, and the scan stays advisory (nothing is ever deleted
   automatically). RED `52ecf77`, fix `d4863ec`. The three false-positive
   WARN entries on the owner host are gone.

2. **`--container-info ID` broken** — managed IDs are resolved through a
   new Qt-free, strictly read-only `container_backend.registry_record()`
   (no Engine, no operation lock, no pending-export resume, no
   needs-repair marking, no mutation). Package-file inspection is
   preserved as the fallback for real `.deb`/`.rpm` paths, and an
   unknown name yields one clear, operation-specific error. RED
   `f12eb15`, fix `f14bdf4`.

3. **Duplicate failure dialogs** — `Workflow.failure()` and
   `Installation.completed()` each presented the Ember failure stage AND
   opened a second native `FailureDialog`. Both now present exactly one
   failure dialog: the operation's own window becomes the Ember failure
   stage with the full data contract (category, artwork with fallback
   icon, copy/logs/retry actions), and headlines are operation-specific —
   a failed info lookup reads "Could not show package details", never
   "Installation failed". `tests/test_ember_results.py` had pinned the
   old double-dialog contract (the second dialog was mocked, masking the
   bug); updated per the owner's finding. Same commits as (2).

4. **Stale managed records after external uninstall** — Flatpaks removed
   outside AppInstall stayed registered forever, because records are
   only cleared by a successful AppInstall uninstall and uninstalling an
   absent Flatpak fails. New explicit `Forget Record` path
   (`f449c5f`): `diagnostics_core.forget_record()` confirms absence
   first (Flatpak inventory says gone; every recorded AppImage/portable
   payload path is gone), then removes only the registry entry, the
   unchanged managed launcher, the install manifest and the managed
   desktop shortcut — personal application data is never touched and
   generation directories are never deleted. Indeterminate Flatpak
   queries, live payloads, edited launchers and all container (deb/rpm)
   records refuse, leaving record and data untouched. Gated by
   `manager.can_forget` (confirmed-missing non-container entries only),
   with doctor guidance and a QML menu item behind an explicit
   confirmation dialog.

5. **Test isolation audit** — `1b1d2ff`. Attribution of the live-registry
   contamination: the `deb:example` record (sha256 `"abc"`,
   `/tmp/example.deb`, `docker.io/library/debian:13`) matches the
   fixtures in `tests/test_container_health.py` /
   `tests/test_uninstall_cleanup.py`, and reached the real registry on
   Nov 30 together with a live xterm export quarantine (evidence
   preserved in the retired container directory) during the v1.10.2
   export-recovery acceptance runs — six days BEFORE the disposable
   sandbox in `tests/__init__.py` was added (#101, Dec 6). Every test
   module is isolated today: the sandbox redirects HOME and all XDG roots
   before any test imports (disk-backed, cleaned at exit, remote-Podman
   variables stripped), per-file patches double-cover the mutating
   backends, the remaining backend-importing tests are pure-function or
   mocked-engine by design, and every CI tool builds its own isolated
   subprocess environments. The Dolphin contamination traces to live
   installer runs (KIO service menu / legacy entries), retired by the
   owner's duplicate migration; installer tests use a temporary HOME.
   Added a runtime write-probe guard (`test_aaa_gc_guard.py`) proving
   writes through the standard XDG roots land inside the disposable
   sandbox.

6. **Final qualification** — full suite on the disk-backed TMPDIR
   (`/var/tmp`, never tmpfs): **1280 tests OK (skipped=2) in 289 s**, up
   from 1252 at the version-bump tip — the 28-test delta is the new
   regressions for these five fixes (container-info resolution,
   single-failure-dialog contract, Forget Record, sandbox write probe).
   Native `makepkg` on the owner's CachyOS host rebuilt
   `abood-appinstall-2.0.1-1-any.pkg.tar.zst` (375 KB, sha256
   `5a24665a9efd0d1a52dcf693f235ea810f017429fa38c054c0b785c6fb2d8343`)
   cleanly with the refreshed b2sums (only the edited sources changed).
   Release-metadata gate and `test_release_version` pass. Live-host
   doctor on the final tree: 9 pass / 0 warn / 0 fail across the four
   owner applications; no live application data was modified at any
   point. Hosted CI re-dispatched on `v2.0.1-development` at `c7ed217`
   and **all seven runs green**: arch-package lifecycle, tests,
   stable-readiness, installer-tests, release-candidate (four formats),
   release-metadata, and the previously externally-blocked
   debian-package (upstream sync gap cleared; the retry passed). The
   disposable-container package lifecycle is qualified by the hosted
   arch-package run, which executes `ci_arch_package.py` (v1 → 2.0.1
   upgrade, removal audit) — that tool is CI-container-only by design
   and was never run on the owner device.

No merge, tag, signing or publication performed; the branch stops at
owner review.

## Final QML focus correction (v2.0.1, CachyOS KDE Wayland) — PASS

After the six-category bugfix round above, the owner's physical retest
on CachyOS KDE Wayland confirmed the doctor at 9 pass / 0 warn / 0
fail, the correct container-information failure headline and the
single failure dialog with fallback artwork, with one remaining
runtime warning and one misleading error category. Both were fixed
test-first on `v2.0.1-development`; no additional features, no visual
redesign, and the approved Ember Split design is untouched.

1. **QQuickItem activeFocusOnTab warning** — root cause: the only two
   reactive `activeFocusOnTab` bindings in the install UI
   (`Action.qml`: `visible && enabled`; the Ember Split scroll body:
   `contentHeight > height`) drop to false while the control is still
   the active focus item. Qt does not drop focus on hide, so a stage
   transition that hides a focused button, a disabled focused button,
   or content that stops overflowing under a focused scroll body trips
   `QQuickItem: Cannot set activeFocusOnTab to false once item is the
   active focus item.` Both controls now release the active focus as
   they leave the tab chain — this is the focus-lifecycle fix, not a
   suppression: nothing disables the `qt.qml.focus` category, and the
   regression tests turn it on and fail on any such warning. Tab
   navigation, the visible focus ring, re-show `forceActiveFocus` and
   arrow-key scrolling are preserved; `ember_ui.py` was investigated
   and needed no change, and `manager_ui` uses only literal bindings.
   RED `e7020dc`, fix `dee7cb9`. Five subprocess regression tests
   (`tests/test_ember_focus.py`) pin the lifecycle: stage transitions
   release and restore focus, Tab/Enter keyboard navigation, the
   technical-details toggle, failure Retry/Close, and the scroll-body
   release.

2. **Missing-record classification** — a `--container-info` lookup
   for a record that simply does not exist was headlined "Package or
   compatibility problem" (or, for looked-up paths containing
   "container"/"disk", a storage category). `container_ui.classify()`
   now maps the resolver message to **Record not found** before the
   generic keyword checks; the existing categories are unchanged. RED
   `8fe86e4`, fix `c22e73a`. Three regression tests pin the new
   category, its precedence over path keywords, and the unchanged
   existing classifications.

3. **Qualification** — full suite on the disk-backed TMPDIR
   (`/var/tmp`, btrfs): **1288 tests OK (skipped=2) in 296 s**, up
   from 1280 — the 8-test delta is the new focus-lifecycle and
   classification regressions. Native `makepkg` on the owner's
   CachyOS host rebuilt `abood-appinstall-2.0.1-1-any.pkg.tar.zst`
   (376 KB, sha256
   `2e55ddbc966a8c82e7282e453cf88df06115fdf58801683f945c1190eb4a503b`)
   cleanly; PKGBUILD b2sums refreshed via `updpkgsums` — exactly the
   three edited sources changed (`install-ui-Action.qml`,
   `install-ui-EmberSplit.qml`, `container_ui.py`) — and the packaged
   copies were verified byte-identical to the tree. Hosted CI
   re-dispatched on `v2.0.1-development` at `5cdec3f` and **all seven
   runs green**: arch-package lifecycle, tests, stable-readiness,
   installer-tests, release-candidate (four formats), release-metadata
   and debian-package.

No merge, tag, signing or publication performed; the branch stops at
owner review.

## Real icons & native-Flatpak desktop shortcuts (v2.0.1, CachyOS KDE Wayland) — code-qualified, pending owner physical acceptance

Owner physical-test finding: a natively installed Flatpak application
(Stremio, `com.stremio.Stremio`) showed the letter-placeholder avatar
instead of its real icon in My Applications, and its card menu offered no
Add to Desktop — because a shortcut required a standalone launcher, which
a native Flatpak does not have, and an icon was trusted only as a plain
absolute non-symlink file. Both were fixed test-first on
`v2.0.1-development`; no feature beyond the finding, no visual redesign,
the approved Ember Split design is untouched, and every existing security
safeguard is preserved.

1. **Shared validated icon resolver** — new `icon_resolver.py` is the one
   safe implementation reused by the QML list (`IconUrlRole`), the widget
   details (`manager.icon_pixmap`), record validation (`build_app_record`'s
   `icon_valid`) and the desktop shortcuts. It resolves a record's real
   icon from the recorded path, the theme icon name, or — for Flatpak — the
   application ID, in priority order. Flatpak export symlinks are resolved
   to their real target and accepted only when that target is a regular
   file inside an allowed metadata root (the XDG data home, which contains
   `~/.local/share/flatpak`, plus `/var/lib/flatpak` and the system share
   trees) whose bytes pass `catalog_artwork`'s strict icon validation.
   Malformed, relative, control-character or out-of-root content is
   rejected and never rendered; a letter avatar (QML) or the themed generic
   (widget) is used only when no valid icon exists. Results, including
   misses, are cached in a bounded 256-entry LRU keyed by candidate and
   root list, so repeated UI queries never re-scan the icon directories and
   the cache cannot grow without limit. RED `5a10cad`, fix `1791e7c`; 17
   icon regressions (15 in `tests/test_icon_resolver.py` plus the two
   identity symlink cases) pin path/theme/export-symlink resolution,
   rejection, fall-through and the cache bound.

2. **Native-Flatpak shortcuts and independent menu gating** —
   `desktop_shortcuts.shortcut_launch_target()` returns the standalone
   launcher when one exists, or — for a native Flatpak without one — the
   exact argv of its validated desktop-entry `Exec=` line through
   `launch_monitor.flatpak_exec_argv`. That argv is written verbatim into
   the shortcut: Desktop Entry field codes (`%u` and friends) are
   preserved, reserved characters are quoted per the spec, and no stray
   `%U` is appended after the application ID. An unvalidated Exec — a
   foreign binary, a mismatched application ID, an unavailable `flatpak` —
   is refused, so a desktop-entry command is never executed unvalidated.
   Shortcut eligibility (`can_add_shortcut`) depends only on a safely
   launchable target, never on icon availability; a new `has_shortcut(key)`
   helper reports whether a managed shortcut exists, independent of the
   launcher state. The shortcut `Icon=` is the validated real path, then
   the theme name, then the generic. The card menu gates Add to Desktop on
   `canAddShortcut` and Remove Desktop Shortcut on `hasDesktopShortcut`
   (new `AppModel` roles), no longer both on `hasStandaloneLauncher`. RED
   `5a10cad`, fix `1791e7c`; 25 shortcut, eligibility, QML-role and
   menu-contract regressions pin validated-Exec creation, field-code and
   quoting preservation, refusal, icon-independent eligibility, the
   managed-shortcut lifecycle and the menu gating.

3. **Qualification** — full suite on the disk-backed TMPDIR (`/var/tmp`,
   btrfs): **1330 tests OK (skipped=2) in 294 s**, up from 1288 — the
   42-test delta is the new resolver, shortcut, identity-symlink, QML-role
   and menu-contract regressions. The targeted resolver, shortcut,
   identity, manager-QML, container, uninstall-cleanup, forget-record,
   manager-list, monitor, container-info, manager, QML-resource, installer
   and source-upgrade suites all pass. Native `makepkg` on the owner's
   CachyOS host rebuilt `abood-appinstall-2.0.1-1-any.pkg.tar.zst`
   (370 KB, sha256
   `3e3705d6e07263835344db6b0f0213ca5e615fbfcd4f04738a6e64ad3f80fc04`)
   cleanly; PKGBUILD b2sums refreshed via `updpkgsums` (79 sources), the
   new `icon_resolver.py` shipped through `integration.py` and `package()`,
   and the packaged copies were verified byte-identical to the tree. Hosted
   CI re-dispatched on `v2.0.1-development` at `a7aa9de` and **all seven
   runs green**: arch-package lifecycle, tests, stable-readiness,
   installer-tests, release-candidate (four formats), release-metadata and
   debian-package.

   **NOT TESTED:** physical KDE Wayland rendering of the resolved icons and
   the new menu gating on the owner's hardware. The offscreen QML and
   source-contract tests pass, but live icon-theme resolution under a
   running KDE session and the physical Add/Remove Desktop Shortcut menu
   confirmation remain pending owner review.

No merge, tag, signing or publication performed; the branch stops at
owner review.

## AppImage generation-icon regression fix (v2.0.1, CachyOS KDE Wayland) — code-qualified, pending owner physical acceptance

The owner's physical retest of `ed23c59` confirmed the Flatpak side
(Stremio real icon, Add to Desktop, Remove Desktop Shortcut all PASS)
and reported one regression: the three previously working AppImages
(ArtCraft Launcher, Hayase, qBittorrent) displayed letter placeholders
with "invalid icon", "Needs attention" and Review instead of Open,
although they launch successfully. Fixed test-first on
`v2.0.1-development`; RED `60b520b`, fix `2323a8c`. No live application
records or personal data were modified; every reproduction used
disposable HOME/XDG trees.

1. **Root cause** — those AppImages were installed into the owner's
   custom directory, so their recorded icons live in
   `~/Applications/.appinstall-*/icon.{png,svg}` generation directories
   named by the record's manifest (`~/.local/share/appinstall/<hash>.json`
   → `generation`). `icon_resolver._allowed_targets()` trusted only the
   static metadata roots, so the resolver rejected the icon,
   `build_app_record` flagged `invalid icon`, the any-problem demotion
   turned the record stale, and the card's `canLaunch`
   (`canOpen && status === "installed"`) fell to Review.

2. **Fix** — `icon_resolver.record_generation_roots()` resolves the
   generation directories recorded by each application's own manifest:
   the manifest must be an absolute, regular, non-symlink, user-owned JSON
   file, and the generation an absolute, non-symlink, user-owned
   `.appinstall-*` directory (mirroring
   `launch_monitor._managed_generation`, plus the ownership check this
   resolver requires); runtime `generation`/`generation_path` candidates
   are accepted the same way. Custom install locations are trusted only
   through that recorded chain — HOME and the install directory are never
   trusted broadly, unrecorded custom directories, symlinked generation
   roots or manifests, escaping icon symlinks, malformed bytes inside a
   trusted generation, missing generation directories and pre-upgrade
   stale generations are all rejected, and byte validation plus symlink
   containment apply inside a trusted generation exactly as everywhere
   else. `manager.build_app_record` passes the registry record to
   `valid_icon_source`, and an `invalid icon` problem alone no longer
   demotes an otherwise healthy record: it stays installed, keeps Open
   and stays out of the attention group while the problem is listed;
   genuine breakage still demotes as before. The Flatpak export-symlink
   resolution and the shortcut work are unchanged. Verified read-only
   against the live registry: all three owner AppImages resolve their
   real generation icons and Stremio's Flatpak icon still resolves.

3. **Tests** — 18 regressions (11 failing at RED, 7 containment guards):
   resolver generation trust and rejection chains, record identity
   validity and non-demotion, QML generation icon, broken-icon-keeps-Open,
   a mixed AppImage+Flatpak+DEB library, and the shortcut keeping the
   recorded generation icon. Full suite on the disk-backed TMPDIR
   (`/var/tmp`, btrfs): **1348 tests OK (skipped=2) in 383 s**, up from
   1330. Native `makepkg` on the owner's CachyOS host rebuilt
   `abood-appinstall-2.0.1-1-any.pkg.tar.zst` (371 KB, sha256
   `08db8ba7c8f210c78e950669bcebabf8f87cff6cec7962abbad699b2e651760c`)
   cleanly; PKGBUILD b2sums refreshed via `updpkgsums` (exactly the two
   edited sources changed) and the packaged copies were verified
   byte-identical to the tree. Hosted CI re-dispatched on
   `v2.0.1-development` at `c4b141a` and **all seven runs green**:
   arch-package lifecycle, tests, stable-readiness, installer-tests,
   release-candidate (four formats), release-metadata and debian-package.

4. **"AppInstall update recovery required" investigation** — read-only;
   no trust protection was reset, bypassed or weakened. The recorded
   trust floor (`~/.local/state/appinstall/trust-state.json`) is the
   **signed release 2.0.0** (manifest_sha256 `74f91033…`, sequence 101)
   with the security-era marker present, while the installed package is
   **`abood-appinstall 2.0.1-1` — a locally built candidate**. No signed
   release manifest for 2.0.1 exists anywhere (v2.0.1 has never been
   published or signed) and no `native-update-pending` recovery evidence
   is on the host, so `install.sh`'s `native-status` check
   (`current['release'] == installed`) fails and emits
   `APPINSTALL_UPDATE_ERROR=recovery-required` — exactly the protection
   working as designed: an installed version differing from the signed
   trust floor without signed recovery evidence must not silently
   advance trust. **Answer: yes, the locally built 2.0.1 candidate
   differs from the recorded signed release**, and this warning will
   appear for every local candidate build (including this round's
   `08db8ba7…`) until an official signed v2.0.1 exists. `--recover-trust`
   cannot help either: there is no local signed evidence to reconcile
   ("No local signed native recovery evidence is available"). Resolution
   belongs to the owner's release process — install an officially signed
   v2.0.1 through the trusted installer flow once published, or stay on
   the signed v2.0.0 release.

   **NOT TESTED:** physical KDE Wayland rendering of the restored
   AppImage generation icons on the owner's hardware. The offscreen QML,
   identity and read-only live-registry checks pass, but the physical
   confirmation (real icons, Open restored, no "Needs attention" for the
   three AppImages) remains pending owner review.

No merge, tag, signing or publication performed; the branch stops at
owner review.