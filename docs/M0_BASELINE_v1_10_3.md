# M0 — v1.10.3 Baseline Verification and Architecture Baseline

Prepared: 2026-12-07
Baseline commit: `8eebd04f4a755867f59913e39c8315ed6609ab70` (v1.10.3, published 2026-12-06)
Branch: `release/v1.10.4` (created from that exact commit; no production behavior changes in M0)

## 1. Published-release verification (evidence captured read-only)

| Check | Result |
|---|---|
| `v1.10.3` tag -> commit | `8eebd04f...` (annotated tag `6c73d14...`) |
| Release state | draft=no, prerelease=no, published 2026-12-06T13:48:08Z |
| Four release payloads rebuilt from `8eebd04` | 53 portable / 35 pacman / 35 deb / 35 rpm files, byte-identical to tag |
| `sha256sum --check --strict SHA256SUMS` | all 4 artifacts OK |
| Portable payload version string | `1.10.3` |
| 40 GitHub check-runs on `8eebd04` | 40/40 success |
| Local isolated test suite at `8eebd04` | 893 tests, 1 skipped, 0 failures |
| `releases/latest` API | resolves v1.10.3; one-command installer dry-run on this host resolves v1.10.3 (no changes made) |
| Published v1.10.2 note | corrected to published-stable wording on 2026-12-06 (edit-only; tag and assets untouched) |

Release asset SHA-256:

```
0324525ff9e0d6cf5706ff27edf1a0091353c0cfa961e010a33d85675b5f4884  abood-appinstall-1.10.3-1-any.pkg.tar.zst
79e086d41b9e95cc036e1bc815b126f1c552431234439ba4513894fb531b9b2d  abood-appinstall_1.10.3-1_all.deb
975726a4e67590c284be4bd7aa59da6dbca6bc8e093260aa8224e05decf30f4b  abood-appinstall-1.10.3-1.noarch.rpm
895a53032f80f2e12375bc893c76a6415870516c073698da21f6e629bcfac5d0  appinstall-1.10.3-portable.tar.gz
```

## 2. Module map (deployment set from `integration.py`)

| Module | Lines | Role |
|---|---:|---|
| `manager_qml.py` | 2590 | QML bridge: models, catalog, updates, settings; backend for the Premium UI |
| `manager.py` | 2077 | Legacy QtWidgets manager (`--widgets`) |
| `launch_monitor.py` | 1212 | Registry, standalone launchers, export/migration, operation locks, launch monitoring, `classify()`, `preflight()` |
| `container_backend.py` | 1014 | DEB/RPM via rootless Distrobox; export transaction |
| `url_install.py` | 785 | URL download with DNS-rebinding protection and size caps |
| `diagnostics_core.py` | 252 | Health/repair primitives (history, dependency plan, container ensure) |
| `diagnostics_ui.py` | 232 | Standalone QtWidgets diagnostics windows |
| `appimage_backend.py` | 352 | AppImage install/extract/registration |
| `appimage_updates.py` | 364 | AppImage updates; ownership checks |
| `source_transaction.py` | 275 | Journaled multi-file publish; quarantine of corrupt journals |
| `integration.py` | 376 | Deployment manifest (format 2, SHA-256 per file), source install/uninstall |
| `runtime_probe.py` | 96 | Read-only static runtime probe |
| `portable_update.py` | 315 | Portable self-update; SHA-256 only, no signatures |

Support surfaces: `manager_ui/{main.qml,AppCard.qml,Theme.qml,qmldir}`, `appinstall` (bash CLI), `install.sh`, `install-user.sh`, `PKGBUILD`, `tools/build_*`, 18 GitHub workflows, 53 test modules / 893 tests.

## 3. Schemas and ownership boundaries

| Store | Location | Ownership rule |
|---|---|---|
| `launchers.json` | `$XDG_DATA_HOME/appinstall/` | Hash-checked entries (`desktop_hash`); backups in `launcher-backups/`; user edits respected |
| Application runtime assets | `$XDG_DATA_HOME/appinstall-apps/` (override `APPINSTALL_APP_RUNTIME`) | Owned by the application; never removed with the manager |
| Deployment manifest | `…/appinstall/deployment.json` (format 2) | Delete only SHA-256-verified files; preserve modified; exit 2 if anything remains |
| Container registry | `…/appinstall/containers/registry.json` | Ownership via container name and per-export `sha256` |
| Source journal | `…/.source-update/journal.json` (format 2) | Preflighted before writes; corrupt → quarantine; never auto-rollback |
| Launch logs | `$XDG_STATE_HOME/appinstall/launches/` | Per-app; opt-in cleanup only |

Rule: **manager-owned files are deletable only after hash verification; application-owned files never are.**

## 4. Lock inventory and ordering

| Lock | File | Type | Acquired for |
|---|---|---|---|
| Registry | `data/appinstall/launchers.lock` | `flock` blocking | `update_registry()` |
| AppImage ops | `data/appinstall/appimage-updates.lock` | `flock` nonblocking, raises | AppImage install/update/remove/uninstall |
| Container ops | `data/appinstall/containers/operation.lock` | `flock` nonblocking, raises | DEB/RPM exports, migration, uninstall |
| Source update | `data/appinstall/.source-update.lock` | `flock` blocking | Source install/uninstall |

Uninstall order (`integration.py`): `container_operation_lock` → `appimage_operation_lock` → `SourceTransaction`. No other cross-cutting order exists; no test asserts ordering (gap for M7).

## 5. Reusable components

- `runtime_probe.inspect_runtime` → M5 health engine.
- `launch_monitor.history/latest/classify/preflight` → M5 verdicts, M6 repair evidence.
- `diagnostics_core` repair primitives → M6/M7 inputs.
- `source_transaction.SourceTransaction` → M7 journaling pattern.
- `appimage_backend` ownership checks → M2 FUSE strategy.
- `portable_update._fetch` + host allowlist → M3 signature delivery.
- `integration.deployment_manifest_targets` → M7 ownership preflight.
- `container_backend._export_plan/_resume_export` → DEB/RPM transaction reference.

## 6. Live environment record (read-only, 2026-12-06/07)

```
OS:        CachyOS Linux, kernel 7.3.6-3-cachyos
Session:   Wayland (plasma.desktop), DESKTOP=KDE, XDG_SESSION_TYPE=wayland
Desktop:   plasmashell 6.8.3, KWin 6.8.3, KRunner 6.8.3, Dolphin 26.08.3, KDE Frameworks 6.32.0
Python/Qt: Python 3.14.10, PySide6 6.12.0 (Qt 6.12)
Display:   1 × eDP-1, 1440×900 @ 60Hz, scale 1.0, sRGB, no HDR
Backends:  podman 6.2.1, distrobox 1.8.2.6, flatpak 1.18.6, fuse2 2.9.9, fuse3 3.18.3
FUSE:      /dev/fuse present; fuse and fusectl in /proc/filesystems
Flatpak:   12 runtime entries, 3 apps
Themes:    Breeze icons, noctalia color scheme
Wrappers:  18 in $XDG_DATA_HOME/appinstall-apps/launchers (counted only; not touched)
```

No packages were installed, removed, or reconfigured; no settings were changed. Live KDE is used for non-destructive acceptance only; destructive work belongs in disposable CachyOS VMs.

## 7. Confirmed gaps

1. No cryptographic signing anywhere; `portable_update.py` treats SHA256SUMS as integrity only, not maintainer authenticity.
2. No FUSE capability probe or verified strategy selection.
3. No whole-app health verdict, CLI JSON output, or GUI repair center.
4. Lock ordering is undocumented and untested.
5. No Plasma-shell acceptance automation in CI.
6. Release gating is version-aware but not signature-aware.

## 8. M0 artifacts

- This document
- `docs/RELEASE_PLAN.md`
- Branch `release/v1.10.4` at `8eebd04`

No production code, packaging, or tests changed. No release, tag or package published.
