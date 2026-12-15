# AppInstall v2.0.0 — release candidate (M10 qualification)

Status: **candidate for owner review. Not published.** No signing, tagging,
merging to `main`, or publication has been performed by the development
process; those remain owner-operated steps in `docs/RELEASE_PROCEDURE_V2.md`
(adapted: sequence and version are the owner's to set at publication).

## Performance vs frozen v1.10.4 baseline (M0 `a3ee344`)

Measured on the owner's CachyOS host (x86_64) with
`tools/benchmark_m0.py --populated` (5 runs; raw samples in
`docs/V2_M10_BENCHMARKS.json`). "Cold" means bytecode-cold, never
page-cache-evicted. Offscreen smoke is not interactive readiness.

| Metric | v1.10.4 (M0) | v2.0.0 candidate | Verdict |
|---|---:|---:|---|
| CLI `--version` warm wall / peak RSS | 0.0049 s / 12,544 KiB | 0.0056 s / 12,568 KiB | PASS (<30 ms, <15 MiB) |
| QML `--smoke` warm wall | 1.151 s | 1.220 s | NOT TESTED interactively; offscreen only |
| Idle GUI RSS (timer enabled) | 143,836 KiB (timer off) | 150,772 KiB | NOT MET (<100 MiB); QtWidgets-only baseline 43,476 KiB, interpreter 12,812 KiB |
| Idle CPU (timer enabled, 10 s) | not measured | 0.1 % | PASS (<1 %) |
| Repeat inventory load (24 apps) | 4.69 ms | 1.23 ms | improved ~4x |
| manager_qml import median | 447 ms | 429 ms (host-load noisy) | modest |
| manager import median | 267 ms | 355 ms (host-load noisy) | no gain claimed this run |
| repository_catalog import | 117 ms | 144 ms (host-load noisy) | no gain claimed this run |
| Portable archive | 312,423 B | 347,171 B | NOT MET (≤250 KiB); +35 KB of engine/doctor/recovery modules, nothing removed to chase the number |

Import medians on this shared 8 GiB host vary run-to-run (M1 measured
−17…−26 % under quieter conditions); the honest claim is the M1
measurement set in `docs/V2_M1_CLOSEOUT.md`, not a halving.

## Supported-format matrix (genuine evidence)

| Format | Detect | Inspect | Install | Update | Remove | Evidence |
|---|---|---|---|---|---|---|
| DEB native (apt) | content | dpkg-deb/control parse | engine native path | apt | apt | hosted Debian workflows + unit fixtures |
| DEB container | content | container preview parser | rootless container export | reinstall path | container uninstall | hosted ARM64/x86 container lifecycles |
| RPM native (dnf) | content | rpm header parse | engine native path | dnf | dnf | hosted Fedora workflow |
| RPM container | content | container preview parser | rootless container export | reinstall path | container uninstall | hosted lifecycles |
| Arch `.pkg.tar.zst/.xz` | root `.PKGINFO` listing | `.PKGINFO` parse | `pacman -U` staged+hash-verified | `pacman -U` again | `pacman -R` | genuine disposable-container lifecycle (install v1, run, update v1.1, remove) |
| AppImage | ELF+AI marker | passive squashfs preview | FUSE/extracted backend | upstream zsync + managed file replacement | generation removal | genuine local + hosted FUSE lifecycles |
| Flatpak bundle/ref/repo | content/INI/OSTree listing | ref/repo metadata | `flatpak --user` | `flatpak update` | `flatpak uninstall` | hosted Flatpak lifecycles |
| Portable archives | listing | listing+desktop parse | safe user-space extraction | managed replacement | verified generation removal | genuine local lifecycle + traversal/link/symlink refusal tests |
| Snap / `.run` / `.bin` | content | minimal read-only | **disabled** (separate owner approval) | — | — | inspection only |

## Distribution/architecture evidence

- Hosted matrix at candidate commit `2aa87fb` — all 13 workflows success
  (run IDs in `docs/V2_PROGRESS.md` M10): `tests.yml`,
  `portable-source.yml`, `debian-package.yml`, `fedora-rpm.yml`,
  `release-candidate.yml`, `stable-readiness.yml`, `arch-package.yml`
  (disposable Arch container), `arm64-native.yml`, `pyqt6-probe.yml`
  (PyQt6-only fallback + QML smoke), `dolphin-mime-smoke.yml`,
  `wayland-smoke.yml`, `x11-gui-smoke.yml`, `real-filesystem-recovery.yml`.
  Release-candidate artifact sizes (GitHub artifact archives): Arch
  377,481 B, portable 348,767 B, RPM 317,936 B, DEB 309,220 B.
- PySide6 exercised throughout locally; PyQt6 fallback proven only by the
  hosted probe. Physical CachyOS/KDE rows remain NOT TESTED
  (`docs/V2_M8_OWNER_CHECKLIST.md`); Dolphin dispatch remains
  intermittent/undiagnosed.

## Known limitations

- Idle GUI RSS ~150 MiB > 100 MiB target (Qt/QML baseline dominates;
  documented, not hidden).
- Portable archive 347,171 B > 250 KiB target.
- Interactive startup/readiness, scaling, themes, session restore:
  startup/responsiveness/navigation/search owner-confirmed PASS
  2026-12-15 (GUI 8/8); timed startup, scaling/themes and session rows
  remain NOT TESTED. Owner-confirmed total: 19/19 (GUI 8/8, AppImage
  installation 5/5, lifecycle 6/6) — see
  `docs/V2_FINAL_OWNER_TESTING.md` §5. KDE menu, KRunner, taskbar
  grouping, Dolphin dispatch and other-format physical lifecycles
  remain separately unverified (NOT TESTED).
- Managed Flatpak CLI installs still need the graphical confirmation flow.
- New-format (Arch/portable) installs go through `install_engine.py`;
  the double-click dispatcher accurately rejects them before confirmation
  rather than pretending (Dolphin/MIME wiring for them is future work).
- Power-loss durability is by fsync construction + process-kill tests;
  true power-loss testing was not performed (no VM by policy).

## Owner-operated publication (summary)

Exact steps are in `docs/RELEASE_PROCEDURE_V2.md`. For v2.0.0: review this
candidate, merge `v2.0.0-development` to `main` only when checks are green
on the exact merge head, run the production `release-candidate` build on
`main`, verify artifacts/attestations, then sign/tag/publish personally.
Verification scripts (`tools/verify_owner_tag.py`,
`tools/verify_release_assets.py`, `tools/verify_attestation.py`) are now
directly executable from the repo root (no PYTHONPATH needed).
