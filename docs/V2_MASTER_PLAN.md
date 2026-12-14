# AppInstall v2.0.0 master plan

Status: plan only. No implementation starts until the owner approves this document.

## 1. Starting point

**Frozen v2 baseline: the actual final accepted v1.10.4 release, published
2026-12-14** — merge commit `a105063ae07577ddfc8dde4f51231d3e6527d4ca`,
annotated tag `v1.10.4` (tag object `0d6c5f01dacfa092657c5913f6a63b1ea2ba26b6`,
Good signature under the pinned production key), release sequence 100, all
seven asset hashes frozen and re-verified in `docs/V2_M0_BASELINE.md` §1.
The earlier candidate references (`5b838fa`, `55ebd27`) are superseded by
that published commit, which is the permanent v2 reference point. No v2
implementation work starts until M0 (baseline freeze, profiling, audit) is
accepted by the owner. The v1.10.5, v1.11.0, v1.12.0 and v2.0.0 roadmap
entries are consolidated into this one program with **no intermediate public
releases required**; M0–M10 below are internal engineering milestones, not
release trains. Nothing in v2 work reopens completed M3 trust work. Baseline
evidence is in `docs/M4_ACCEPTANCE_REPORT.md` and
`docs/UPSTREAM_COMPATIBILITY.md`.

This section was amended at M0 (2026-12-14) exactly as the candidate text
required: the published merge commit and tag above are the frozen baseline.
M0 evidence, measurements and carry-forward limitations are in
`docs/V2_M0_BASELINE.md`; the M1 implementation plan is in
`docs/V2_M1_PLAN.md`.

## 2. Performance baseline (measured 2026-12-14, this host, x86_64)

| Metric | v1.10.4 measured | v2.0.0 target | Kind |
|---|---|---|---|
| CLI `--version` wall | 0.008-0.012 s | < 0.030 s | warm/cold headless |
| CLI peak RSS | 12.3 MiB | < 15 MiB | `ru_maxrss` |
| QML `--smoke` wall | 1.217-2.532 s | interactive < 1 s | offscreen smoke, warm/cold |
| QML peak RSS | 145.0-147.7 MiB | idle < 100 MiB | `ru_maxrss` |
| QML idle RSS | 149,908 KiB steady (6 threads) | < 100 MiB | sampled VmRSS |
| Idle CPU | ~0.0 % (observed) | < 1 % | sampled |
| Portable archive (compressed) | 312,423 bytes | <= 250 KiB where practical | artifact bytes |
| Installed footprint (portable) | NOT MEASURED | report with installed size | extracted tree bytes |
| Runtime dependency footprint | NOT MEASURED | report per distribution | system packages the portable route requires (python3, PySide6/Qt, xdg-utils, gnupg) plus bytes already present |
| Container storage | existing homes 1.6 GiB observed on the owner device | report, never auto-prune | `podman system df` |
| Module imports (median) | manager 0.593 s, repository_catalog 0.598 s, update_engine 0.406 s, launch_monitor 0.317 s, portable_update 0.286 s, release_manifest 0.132 s | halved manager/catalog | cold import |

Offscreen smoke is not interactive readiness. Interactive startup remains
owner-observed.

**M0 re-measurement (2026-12-14, isolated profiles; full method and per-run
data in `docs/V2_M0_BASELINE.md` §2):** CLI `--version` median 0.0049 s cold
and warm, peak RSS 12,544 KiB median; QML `--smoke` true-cold first run
1.923 s, warm median 1.151 s, peak RSS median 143,436 KiB; idle RSS
143,836 KiB steady (offscreen, empty profile, update timer disabled),
idle CPU 0.1%/10 s; import medians — manager_qml 447 ms, manager 267 ms,
repository_catalog 117 ms, update_engine 121 ms, launch_monitor 86 ms,
portable_update 142 ms, release_manifest 74 ms. Installed footprints now
measured: portable extracted 1,023,968 B, DEB payload 1,083,345 B, RPM
1,077,435 B, Arch 1,098,653 B. M1 targets are computed from these M0 values.

## 3. Architecture audit

~15,400 lines across 32 Python modules. Largest: `manager_qml.py` (2,603),
`manager.py` (2,077), `launch_monitor.py` (1,261), `container_backend.py`
(1,014), `release_manifest.py` (836), `url_install.py` (785),
`portable_update.py` (609).

Retain: journaled source transactions; signed release verification and parity
tests; launch independence (standalone launchers under the app runtime root);
native upgrade/rollback via pacman/APT/DNF; authenticated portable installs and
retained-evidence recovery; genuine CI for FUSE (x86_64/ARM64), AppImage
updates, DEB/RPM/Flatpak fixtures and lifecycles.

**Two different DEB/RPM paths exist and must not be conflated:**
- *Native transactions:* AppInstall's own package and native `.deb`/`.rpm`
  third-party installs use the host package manager (`apt-get install`,
  `dnf install`, `pacman -U`) inside one managed transaction, with package
  ownership checked before and after.
- *Managed containers:* third-party DEB/RPM applications on non-native hosts
  run inside rootless Podman/Distrobox containers owned by AppInstall; the
  host package manager is never involved, and exports are AppInstall-managed
  launchers. Their rollback, storage and identity semantics differ, and each
  path is tested separately.

Debt to reduce: heavy unconditional imports; two manager implementations
sharing behavior by convention; duplicated container lifecycle code; icon bytes
trusted without decoding; RAM-backed `/tmp` and cache retention governed by
documentation rather than enforced checks.

No rewrite. Python + Qt/QML stays. A Rust helper is allowed only where
profiling shows a measurable gain, never as a wholesale conversion.

## 4. Architecture

Detection by content (magic bytes and manifests), never filename alone:

```
Detect -> Validate -> Metadata -> Compatibility -> Plan -> Confirm
-> Stage (temp, bounded) -> Verify -> Install
-> Desktop integration -> Verify installed app -> Success
        ^-- Recovery journal --^
```

Backend contracts per format own detection, metadata extraction without
untrusted execution, staging, execution, artifacts, rollback and removal.
Identity model: stable ID plus display name, icon ID, version, arch, format,
scope, location, launcher, owner, update source, status, history.

Metadata authority is per-field, not one global order:

| Field | Authority (first match wins) |
|---|---|
| Display name | AppStream `name`, then desktop entry `Name`, then package database |
| Icon | AppStream icon, then desktop entry `Icon` resolved in the icon theme, then the packaged icon file, then a deterministic generated fallback |
| Version | native package database / package manifest, then AppStream `releases`, then desktop entry |
| Architecture | package metadata (DEB control, RPM header, `.PKGINFO`, AppImage ELF header) |
| Ownership | the package manager database that owns the files (never inferred from paths) |
| Installation path | the backend registry record, cross-checked against the files actually present |

Icons are decoded and validated (PNG/SVG); malformed images get a deterministic
fallback. Every mutating backend publishes through a journaled transaction, and
**no new-format backend may mutate state until the M4 transactional recovery
foundation is accepted**.

## 5. Format support matrix

| Format | Detection | Install | Update | Remove | Status |
|---|---|---|---|---|---|
| DEB native | content + dpkg metadata | apt transaction | apt | apt | Supported |
| RPM native | content + rpm metadata | dnf transaction | dnf | dnf | Supported |
| Arch `.pkg.tar.zst` | content + `.PKGINFO` via bsdtar | pacman -U | pacman | pacman | M6, genuine tests first |
| Arch `.pkg.tar.xz` | as above | pacman -U | pacman | pacman | M6 |
| AppImage | ELF + type-2 runtime | FUSE or extraction | upstream appimageupdatetool (zsync) proven; **AppInstall-managed** update transactions (identity, launcher, rollback) are a separate M7 deliverable | file removal | Supported; managed updates not yet claimed |
| Flatpak `.flatpak` | bundle magic | `flatpak install --user` | flatpak | flatpak | Supported |
| Flatpakref/repo | URL + remote metadata | flatpak | flatpak | flatpak | Supported |
| AppInstall portable tar.gz (own distribution) | listing only | authenticated SourceTransaction install | signed portable updater | user uninstaller | **Not** general third-party archive support; it is AppInstall's own release vehicle |
| Portable third-party tar.gz/xz/bz2/zst | archive listing only, never executed for inspection | staged user-space copy | per-app source | per-app removal | M6, genuine tests required |
| ZIP bundles | listing only | staged copy | per-app | per-app | M6 |
| Snap | metadata only | only via existing Snapd | snapd | snapd | Optional, separately approved; same inspection-only boundary as every other backend |
| `.run` / `.bin` | magic only | only after explicit informed consent naming the exact file | vendor path | vendor path | Optional, separately approved; metadata inspection never executes the installer |
| AUR | libalpm metadata | established Arch tooling after PKGBUILD review of the exact checkout that is built | paru | pacman | Optional, opt-in, separately approved; no partial upgrades, no silent PKGBUILD changes |

No format is claimed until genuine installation, execution, update (where
applicable) and removal tests pass. Native Arch packages use pacman safely and
never partial upgrades.

## 6. Security and recovery design

Preserved: pinned production key in all three verifiers; signed manifests
verified before parsing; exact size/SHA-256; monotonic anti-replay floor;
dual-signed rotation with authority retirement; journaled publication;
symlink/ownership checks; secure temp directories; subprocess argument arrays;
no root GUI. Optional integrations (Snap, AUR, executable installers) inherit
these boundaries unchanged: inspection never executes untrusted code, consent
names the exact file, and failure of any security check refuses the whole
operation rather than degrading to a weaker path.

New: a read-only health engine (`doctor`, `doctor --json`, `doctor --app ID`)
detecting missing files, broken launchers, invalid icons, missing
dependencies, corrupt metadata, interrupted transactions, incomplete updates,
stale registry entries, lock presence (reported, never deleted), container
availability, disk-space and FUSE capability, and architecture mismatches.
`repair --check` and `--dry-run` publish a plan before any mutation; mutating
repair is enabled only on the verified transactional foundation. Recovery is
journaled, fsync'd, ownership-checked and confirmed by the user. Storage
intelligence: free-space estimation with a configurable reserve, RAM-backed
`/tmp` detection with disk-backed staging, visible usage, explicit cleanup
previews, bounded logs and evidence. Nothing unrelated is deleted automatically.

## 7. Milestones and dependencies

| Milestone | Deliverable | Depends on | Acceptance |
|---|---|---|---|
| M0 baseline | frozen baseline, profiling, audit | - | this plan approved |
| M1 performance foundation | lazy imports, async metadata/icons, bounded workers, inventory cache, streaming | M0 | measured improvements, no feature loss |
| M2 installation engine | unified pipeline, content detection, planning, backend contracts | M1 | genuine hosted installs per backend |
| M3 identity and integration | unified identity/metadata, icon validation/caching, launcher dedup | M2 | My Apps/menu/Dolphin/KRunner/taskbar evidence |
| M4 recovery foundation | journals, interruption handling, verified rollback | M2 | failure-injection tests in disposable environments |
| M5 diagnostics and Repair Center | `doctor`/`repair` CLI plus QML Repair Center | M4 | read-only first; mutating repair after M4 |
| M6 format expansion | Arch packages, portable xz/bz2/zst, ZIP; optional formats separately approved | M2, M3, **M4** | genuine install/update/remove per format; no mutating backend before M4 acceptance |
| M7 downloads, updates, storage | resume/range, atomic updates, caches, estimation, cleanup previews | M2-M4 | genuine updates per backend |
| M8 CachyOS hardening | KDE/Wayland/Dolphin/KRunner/taskbar/FUSE/rolling-release fixes | M3-M7 | owner physical acceptance |
| M9 security audit | adversarial tests, failure injection, independent review | M1-M8 | ACCEPT, no high/medium findings |
| M10 v2.0.0 qualification | physical CachyOS acceptance, cross-distro + ARM64, measurements, docs | all | owner approval |

Every milestone report includes changed files and decisions, before/after
measurements, test results, runtime evidence, known defects and untested
scenarios, security implications, remaining work and the exact commit hash.

## 7b. Known limitations carried into v2 (non-blocking)

- **Preview metadata:** the installation preview can show the filename and a
  generic icon when backend preview extraction cannot read desktop metadata;
  the installed application shows the correct name and icon. Milestone M3.
- **Installation dates and versions in inventory:** short-lived CLI probes can
  show `unknown`; richer history is an M3 identity-model improvement.
- **Launch verification:** the monitor deliberately reports
  `detached_or_exited_unverified` for non-terminal launches; output is captured
  to logs for privacy. Clearer user-facing wording is an M5 diagnostics item.
- **Managed Flatpak installs from the CLI** need the graphical confirmation
  flow; a headless attempt timed out with no state change. M7.
- **Managed AppImage updates:** upstream updater execution is proven; complete
  AppInstall-managed update transactions are an M7 deliverable.
- **Dolphin dispatch:** intermittent and undiagnosed; never closed by a rerun.

## 8. Targets and honesty rules

Targets (not guarantees): interactive startup < 1 s, idle GUI < 100 MiB, CLI
< 30 ms, CLI < 15 MiB, idle CPU < 1 %, portable <= 250 KiB where practical.
Startup is reported cold and warm; memory as peak and idle. Offscreen smoke is
never presented as interactive readiness. Mocks never count as runtime
evidence, and NOT TESTED stays NOT TESTED with its reason. Destructive testing
stays in disposable hosted environments; the live CachyOS device is used only
with explicit owner approval.
