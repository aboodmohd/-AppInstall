# AppInstall v2.0.1 — Desktop Reliability & UI Refresh: progress

Branch `v2.0.1-development` from published v2.0.0 production commit
`4a2f36fb2f49e6673e552494d0e3adc0ad37a4e3` (signed tag `v2.0.0`). The
v2.0.0 release and assets are preserved; nothing is merged to `main`.

## Ember Split — qualified at `13cf772`, awaiting physical owner acceptance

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
