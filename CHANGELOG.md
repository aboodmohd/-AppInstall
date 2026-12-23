# AppInstall Changelog

## 2.0.2 — Update recovery, installation checks and manager shutdown

- Added authenticated trust recovery for native and portable installations.
  Doctor reports unresolved upgrades and inconsistent update trust records.
- Required confirmation for CLI installs, checked installed versions before
  native DEB/RPM upgrades and distinguished duplicate AppImages from updates.
- Bounded archive reads and container commands. Recognized Fedora's split
  `repo id` header without expanding the list of allowed repositories.
- Moved diagnostics and uninstall work off the UI thread. Cancelling a
  repository search now stops its subprocess group during manager shutdown.
- Included missing release verification and transaction modules in native
  packages. All 18 workflows passed on the pre-bump revision `b0794a7`,
  including native ARM64, Arch lifecycle and PyQt6 fallback checks.

## 2.0.1 — Ember Split install experience & hardening (published stable release)

- Ember Split installation flow hosted in native Qt Quick dialogs: literal
  package metadata and approval are presented before anything is installed,
  container stages are guarded, and results report the verified installed
  version — success is never reported before the installation is proven.
- URL downloads run through the same verified Ember workflow, including
  approval, replacement and cleanup handling; all thirteen format routes are
  qualified with paired benchmark samples.
- Duplicate-installation detection with a doctor check and safe migration of
  existing records.
- Desktop shortcuts are created through the XDG desktop directory with
  ownership safety, atomic writes (mkstemp, content-hash recheck and atomic
  replace) and complete Exec escaping; uninstalling an application removes
  its managed shortcut.
- Ember artwork is delivered as a cached image (no per-open PNG encode or
  base64): first paint improves 42–66 ms per dialog and idle/peak RSS drops
  roughly 9.5 MiB on the static dialogs; process-wide unique artwork keys
  stop cross-dialog pixel leaks.
- The approved Ember Split design is preserved exactly; all package formats
  and security safeguards are unchanged. Qualification: the full unittest
  suite plus the hosted matrix; the Ubuntu 24.04 Debian-container row is
  blocked by an external Canonical legacy-edge sync gap (documented with
  evidence; not an Arch/CachyOS blocker).

## 2.0.0 — Unified engine, recovery & diagnostics (published stable release)

- Unified installation engine (`install_engine.py`): content-based detection
  (magic bytes and archive listings, never extensions alone), passive
  inspection, explained backend selection (native apt/dnf, container
  DEB/RPM, AppImage FUSE/extracted, Flatpak --user, pacman, user-space
  portable archives) and verified results — success is never reported
  before the installation is proven.
- New formats: Arch packages (`.pkg.tar.zst`/`.pkg.tar.xz` via `pacman -U`,
  never a partial upgrade) and portable archives (`.tar.gz/.xz/.bz2/.zst`,
  `.zip`) with traversal/link/size-safe extraction and standalone
  launchers. Snap and `.run`/`.bin` remain inspection-only pending separate
  approval.
- Canonical application identity: stable component IDs, architecture,
  scope, ownership and update-source fields with per-field registry merge
  and desktop-entry authority fills; one validated icon policy for
  PNG/WebP (full decode), SVG (XML-parsed, no scripts/external references)
  and XPM, with deterministic generic fallback.
- Recovery foundation: fsync-ordered publishes, read-only journal
  discovery (`recovery.py`), and process-kill fault-injection coverage for
  source transactions, AppImage publication and signed updates.
- Diagnostics: `appinstall doctor [--json] [--app ID] [--storage]` is fully
  read-only; `appinstall repair [--check|--dry-run|--apply --yes]` is
  plan-first and verifies every applied repair. The Diagnostics dialog
  exposes the same engine.
- Downloads: resumable transfers (Range + verified partial sidecars),
  partial retention on cancel, streaming storage-reserve enforcement, and
  read-only storage usage reporting. Managed AppImage/portable updates
  install-then-replace generations atomically by ordering.
- Performance foundation: lazy catalog/backend imports, bounded worker
  pools with deadlines/deduplication, hash-safe inventory caching and
  disk-backed staging (repeat inventory load ~5x faster; idle CPU <1%).
  Idle GUI RSS remains dominated by the Qt baseline (~150 MiB measured)
  and the portable archive grew slightly with the new engine modules;
  both are documented with measurements rather than forced.
- Security audit (M9): two independent reviews; the critical bsdtar
  option-injection flaw, desktop-entry injection, icon-validation bypass,
  resume splicing and phantom-record defects found there are fixed with
  regression tests. Signed-release verification is unchanged (pinned key,
  verify-before-parse, anti-replay, rotation retirement).


## 1.10.4 — Signed Releases & Trust Recovery (published 2026-12-08)

- Release manifests are GPG-signed and verified before parsing; artifacts are
  checked for exact name, size and SHA-256 against the authenticated manifest.
- A monotonic anti-replay sequence floor and a security-era marker are stored
  privately and never reset silently.
- Legacy unsigned-era migrations use an explicit unauthenticated zero floor;
  signed-era installations with missing state require recovery.
- Fresh portable installs are authenticated before installation and record
  their verified sequence after the source transaction commits.
- Interrupted native and portable updates recover from retained signed
  evidence, with distinct `recovery-required` reporting.
- Key rotation is dual-signed, stores the authorized replacement key and
  retires the original signing authority.
- Build attestations and an owner-only publication gate verify the exact
  repository, workflow, source ref, digest, signed tag owner and artifacts.

## 1.10.3 — Lifecycle Reliability & Cleanup (published 2026-12-06)

- Application runtime assets now live outside the AppInstall manager data tree.
  AppImage launchers are stored with their managed generation; DEB/RPM export
  launchers live under `$XDG_DATA_HOME/appinstall-apps/launchers`.
- Existing v1.10.2 launchers migrate on next registration; only byte-verified
  AppInstall-generated desktop entries and scripts are moved. Modified launchers
  are reported and left untouched.
- Source uninstall removes verified manager executable files, QML, icons and
  generated bytecode. Lock files are retained to keep operations synchronized. Managed
  applications, containers, registries, settings, launch logs and launcher
  backups are preserved.
- Uninstall during an active container operation returns a clear retry state
  instead of a raw `BlockingIOError`; no files are changed in that state.
- Corrupt source-transaction journals are quarantined with evidence and never
  executed; malformed JSON and missing fields produce recoverable errors.
- Failed extracted AppImage installs roll back newly created hicolor icons.
- AppImage metadata missing `[Desktop Entry]` no longer aborts installation with
  a raw parser exception.
- Release documentation distinguishes the v1.10.3 development candidate
  from the published v1.10.2 stable release.

## 1.10.2 — Incomplete installation recovery (published stable release)

- Container export no longer reads broken or non-regular desktop entries as
  newly created exports (the cause of `Errno 2` for a stale Flatpak symlink).
- Partially completed exports are recovered: verified AppInstall-generated
  launchers and icons are recorded as owned instead of being refused as
  unrelated on retry; unverified partial files are still removed.
- Retries skip package reinstallation when the exact package version is
  already present in the container.
- Export scans desktop and icon directories once instead of twice.

## 1.10.1 — Application Independence, Reliability & Security Update (release candidate)

- Newly managed launchers are standalone per-app scripts in user-owned data:
  they use the launch monitor when available and run the recorded command
  directly when AppInstall program files or its registry are absent.
- Existing v1.10.0 monitored launchers migrate automatically; customized
  desktop entries are detected by hash and left untouched.
- Native package removal detaches launchers via `prerm`/`%preun`/`pre_remove()`
  before package files disappear. Detach retries and missing registries are
  recoverable from private backups and desktop metadata.
- Extracted AppImage environment (`APPDIR`, `APPIMAGE`,
  `APPIMAGELAUNCHER_DISABLE`) is preserved by standalone launchers.
- Hardened state-file writes, uninstall guards, update cancellation and
  repeated-inspection caching; added regression tests for each.

## 1.10.0 — Native ARM64 support (release candidate)

- Accept `aarch64` hosts in the one-command installer; x86_64 remains supported and no architecture emulation is enabled.
- Verify native amd64/arm64 DEB and x86_64/aarch64 RPM package matching, with `all`/`noarch` preserved.
- Add native ARM64 CI: architecture gates, portable/PySide6/Qt QML lifecycle, real arm64 DEB/RPM apps, AppImage, Flatpak, Podman and Distrobox.
- Document ARM64 support in README, INSTALL and docs/ARM64_NATIVE_SUPPORT.md.

## 1.9.5 — Native update routing hotfix (candidate)

- Route native Arch/DEB/RPM installations to their package-backed updater even when stale portable source modules remain.
- Repair stale user-level AppInstall desktop entries that point to removed temporary portable launchers.
- Add regression tests reproducing the exact portable-updater refusal on a native installation.

## 1.9.4 — Update check reliability (candidate)

- Classify AppInstall self-update failures (network, timeout, HTTP/rate-limit, TLS, dependency, backend) and show actionable messages.
- Add a self-update check timeout so the Premium UI never waits indefinitely.
- Isolate application update providers so one failing backend cannot stop the scan; broaden error handling to every provider exception.

## 1.9.3 — Compatibility and migration (candidate)

- Migrate legacy monitored Flatpak launchers to live native exports without overwriting user edits.
- Expand disposable compatibility and security testing.
- Accept legitimate Flatpak export symlinks only when they resolve inside the Flatpak installation root; refuse external redirection. See `docs/V1_9_3_COMPATIBILITY_AUDIT.md`.

## 1.9.2 — Reliability & Stability (published 2026-11-26)

- Repair local DEB repository handling, launcher lifecycle, AppImage staging and identity, and URL diagnostics. Harden APT source selection, uninstall record handling and URL log retention. See [the audit](docs/V1_9_2_RELIABILITY_AUDIT.md).

## 1.9.1 — Package identity maintenance

- Fix the collision where Yay offered unrelated AUR `appinstall` 2.0.8-1 as an upgrade to official AppInstall 1.9.0-1.
- Use `abood-appinstall` for native packages and the CLI, and `io.github.aboodmohd.AppInstall` for desktop integration. The product is still AppInstall.
- Check package ownership and origin before version checks or removal; leave unrelated legacy packages untouched.
- Migrate from v1.9.0 without renaming data or container registry paths. See [the migration guide](UPGRADE.md#migration-from-the-legacy-appinstall-package).

## 1.9.0 — Premium UI/UX redesign (published 2026-11-18)

- Redesign the Qt Quick/QML desktop shell with one horizontal navigation bar and a single Install app menu.
- Group My Applications into Installed and Needs attention, keep Open/Review actions safe, and move secondary maintenance actions into contextual menus.
- Streamline Discover with search, source tabs, responsive catalog cards, three-at-a-time Featured navigation, and source-aware categories, sorting, and View more.
- Add model-backed Updates summaries and compact update rows while preserving existing update review, cancellation and confirmation.
- Correct initial catalog scroll positions, preserve scroll during pagination/metadata refresh, and reserve scrollbar gutters for library and update cards.
- Provide light/dark themes, keyboard access and responsive Qt layouts tested on CachyOS KDE; preserve existing Python backends and native/portable package behavior.
- Published four native/portable artifacts with a verified SHA256SUMS manifest after 29/29 post-merge checks and upgrade/rollback acceptance from v1.8.0. The source is the accepted QML redesign merged via PR #89.

## 1.8.0 — Updates manager and richer Discover (published 2026-11-17)

- Add read-only source-aware update detection and an Updates tab with manual,
  available, unsupported, up-to-date and error states.
- Review and confirm individual Flatpak updates pinned to a verified target
  commit; reject changed source/version and disclose dependency uncertainty.
- Review exact DEB/RPM APT/DNF5 simulations for AppInstall-owned repository
  packages inside existing Distrobox containers; refuse foreign imports and
  changed transactions; preserve repair/recovery diagnostics.
- Support optional eligible AppImage zsync update staging and separately
  confirmed atomic replacement with recovery, when upstream metadata and the
  external helper are present.
- Improve AppStream metadata and safe cached PNG/WebP logos with fallback
  initials; preserve provider-qualified package identity.
- Add actual provider-backed category filters and a live Flathub Featured shelf.
- Add a redesigned, responsive Application Details page with a compact header,
  verified metadata, readable license labels, optional publisher website and
  existing reviewed install actions. Preserve My Applications and preferences.
- Publish v1.8.0 native packages for Arch/CachyOS, Debian/Ubuntu/Mint,
  Fedora 44 and a portable source archive with a matching checksum manifest.
- Support explicit, checksum-verified self-updates of portable user-source
  installations across Linux distributions with a working Python/Bash/XDG
  environment. Keep native self-updates on the host package manager path;
  refuse native/source conflicts and do not install missing dependencies.


## 1.7.0 — Discover Apps and a portable source route

- Discover Apps now browses and searches Flathub Flatpaks and AppImageHub
  AppImages, and the real Debian 13 APT and Fedora 44 DNF5 repository indexes.
- Use a multi-column card layout with **View more** pagination (24 at a time,
  up to 240 per query) and source-specific installation review.
- DEB/RPM repository setup is opt-in. Search is read-only; installing requires
  an explicit package and dependency transaction review/confirmation.
- Correct Fedora DNF5 record delimiting and regression-test actual Fedora
  repository browse results. Real application icons are best-effort metadata;
  dependency packages can keep letter placeholders.
- Retain the My Applications interface, managed-app records, favorites,
  menu, default associations, and explicit uninstall cleanup.
- Release builds retain native pacman/APT/DNF package paths on **verified
  distributions only**. Add a separate, non-root portable **source archive**
  for other Linux desktop environments with Python/Qt and freedesktop
  prerequisites; compatibility is not universal.
- Source installs now detect and ask before shadowing native pacman, dpkg,
  or RPM AppInstall installations. Add portable-archive and cross-distro CI.


## 1.6.0 — Fedora 44 native RPM and one-command installation

- Package AppInstall in three host-native formats: Arch/CachyOS `.pkg.tar.zst`,
  Debian/Ubuntu/Linux Mint `.deb`, and Fedora 44 `.noarch.rpm`.
  Each package derives its version and shared file inventory from PKGBUILD.
- Add a Fedora 44 native RPM built with `rpmbuild` by an unprivileged user,
  with Fedora distribution dependencies for PySide6 and Qt Quick. AppInstall's
  Python/QML modules remain co-located for reliable manager startup.
- The stable-release one-command installer identifies Fedora 44 (x86_64),
  selects only a release-matched native RPM, validates its SHA-256 checksum and
  RPM metadata, and invokes DNF for installation, update, or removal.
- Refuse unsupported Fedora versions, missing RPM assets, duplicate or
  untrusted download URLs, and incorrect package metadata instead of
  installing a package intended for another distribution.
- Add Fedora 44 CI for RPM build, DNF installation/removal, GUI smoke and
  preservation of unrelated user files/MIME defaults. The previous Arch
  and Debian-family CI paths remain covered.
- Compatibility is based on CI environments unless independently verified
  on a Fedora desktop; AppImage/Flatpak/DEB/RPM application behavior varies.

## 1.5.0 — QML manager becomes the default

- The redesigned Qt Quick/QML **My Applications** interface is now the default
  for `appinstall --manage` and launching AppInstall without file arguments.
  Use `appinstall --manage --widgets` for the legacy Widgets interface.
- Preserve the existing installer backends, managed applications, favorites,
  desktop integration and user settings when switching interfaces.
- Correct KDE Wayland QML runtime problems with delegate indices, hover state,
  unavailable icon paths and custom control content.
- Replace the unresponsive status and sort ComboBoxes with explicitly clickable
  popup menus supporting mouse and keyboard selection; filter and sorting
  changes update the inventory.
- Fix accidental bright-yellow hovered application cards by correcting Qt's
  `#AARRGGBB` color tokens, and use restrained neutral hover styling.
- Add QML/Wayland smoke and dropdown interaction regression tests, verify
  packaged QML resources and preserve the Widgets fallback.
- Release qualification is limited to tested samples; AppImage, Flatpak,
  DEB/RPM and desktop behavior depend on the user's system and packages.

## 1.4.0

- AppInstall checks for its own stable updates on startup (about every 12 hours) and on demand.
- Managed Flatpak apps can be updated individually from My Applications.
- Desktop notifications for available updates (notify-send, headless-safe).
- Settings module, theme toggle (auto/light/dark), favorites, package size.
- Drag-and-drop batch install with per-file results and cancel.
- Container health & repair for DEB/RPM container apps.
- Uninstall cleanup with explicit per-path checkboxes; nothing silently deleted.

## 1.3.0

- Check for stable updates from My Applications.
- Install the verified native package with desktop authentication.
- Show release notes after verifying the installed version.

## 1.2.2

- Repair a managed launcher directly from the launch failure dialog, then choose Retry Open.
- Retry failed URL downloads with the same URL and expected SHA-256.
- See which DEB/RPM backend tools are missing and how to install them on your distro.

## 1.2.1

- Add Install from File to My Applications and provide Qt fallback dialogs.
- Exercise GUI startup under Sway, i3 and Xfwm in CI.

## 1.2.0

- Add a native AppInstall Debian package for Debian 13, Ubuntu 24.04 and
  26.04, and Linux Mint 22.
- Select the host package automatically in the one-command installer. APT
  installs required dependencies only.

## 1.1.2 (published)

### KDE moved-launcher bug fix
- Verified managed desktop launchers relocated to the configured user Desktop
  using the recorded SHA-256 and AppInstall launch ID; reject mismatches and
  symlinked launchers.
- Recognized matching relocated AppImage and Distrobox DEB/RPM launchers in
  My Applications without modifying other application records.
- Regression tests added via PR #45 for valid, modified, unrelated and custom
  XDG desktop-location cases.

### Validation and known limits
- PR #46 release preparation merged as `5044b748` with 8/8 successful
  post-merge GitHub checks; source/package integrity and published-v1.1.1
  upgrade/rollback tested in disposable Arch CI.
- On a real CachyOS KDE device, the owner reported qBittorrent shortcut,
  Installed status, My Applications Open, Diagnostics and package-file
  integrity checks passing with the v1.1.2 candidate installed.
- Broader fresh desktop manual tests of all four package formats, Install
  from URL, and rollback on the active KDE system have not been repeated.
- The published v1.1.1 release and independently versioned `install.sh`
  v1.1.0 remain unchanged. Publication needs explicit owner authorization.
- Any documentation or packaging follow-up that changes `main` requires
  new final build/CI and checksum verification; previous artifact hashes
  do not identify that new build.

## 1.1.1 (published 2026-11-12 as [`v1.1.1`](https://github.com/aboodmohd/-AppInstall/releases/tag/v1.1.1))

- Shipped the owner's official blue-folder/download/checkmark AppInstall icon
  in eight freedesktop hicolor PNG sizes for Arch and source installations.
- Connected AppInstall's KDE launcher, service menu and native Qt windows to
  the icon name `appinstall` without replacing third-party application icons.
- Enforced the packaged icon allowlist through release-evidence checks.
- Published the verified `appinstall-1.1.1-1-any.pkg.tar.zst`, SHA256SUMS and
  RELEASE_VERIFICATION.txt from source commit
  `311a7785f050c0a04b6d03bfee7ddb46692eced0`, after 8/8 post-merge CI
  and a reported real CachyOS KDE logo preview.
- `install.sh` remains independently versioned v1.1.0 and chooses the latest
  published stable application release.

## 1.1.0 (published 2026-11-12 as [`v1.1.0`](https://github.com/aboodmohd/-AppInstall/releases/tag/v1.1.0))

- Added secure Install from URL with HTTPS progress, cancellation, package
  review, content-format detection and optional SHA-256 integrity comparison.
- Added CLI `appinstall --install-url URL`; existing AppImage, Flatpak and
  Distrobox DEB/RPM installation and management workflows were preserved.
- Added TLS/hostname validation, public-IP pinning, private-address and unsafe
  redirect blocking, size limits and temporary-download cleanup.
- Released from `f93ccd9c9f2cd9f4a473f92fe2323e248fd8ddda`; 8/8 post-merge CI.
  Full CachyOS KDE desktop end-to-end acceptance remained an explicitly
  documented owner-accepted exception.
- The separate `install.sh` is also numbered 1.1.0 but independently versioned
  and installs the latest *published stable* application package.

## 1.0.0 (published 2026-11-10 as [`v1.0.0`](https://github.com/aboodmohd/-AppInstall/releases/tag/v1.0.0))

Release notes for the published Stable 1.0 source and package (`adf44eb`,
approval chain in [issue #14](https://github.com/aboodmohd/-AppInstall/issues/14)).

- Unified My Applications and Diagnostics interfaces, launch monitoring and
  repair flows for representative AppImage, Flatpak, DEB and RPM packages.
- Passive AppImage inspection, desktop-entry sanitation and source update
  recovery against isolated ENOSPC and SIGKILL faults.
- Retained original AppImageLauncher payloads, unrelated icons, application
  records and user MIME defaults during the tested operations.
- Real fresh CachyOS KDE Wayland acceptance on 2026-11-10: owner-reported
  44/44 representative four-format lifecycle checks, plus verified Pacman
  package removal/reinstallation and user settings preservation.
- Current Arch packaging includes the MIT notice and separate declared
  dependencies. Third-party technical findings and remaining human
  licensing scope are recorded in DEPENDENCY_LICENSE_AUDIT.md.
- Final rebuilt release artifacts and checksums, CI and owner approval are
  release-time gates; this changelog does not certify arbitrary compatibility.

## 1.0.0-rc.1 (release candidate — NOT PUBLISHED)

This is a test build for verifying the eventual stable 1.0.0 release. Do not
mistake this branch or its CI artifact for an approved stable release.

### Security and reliability
- Import AppImage metadata without executing application runtimes.
- Sanitize embedded launcher metadata and reject paths escaping AppDir.
- Preserve other applications' themed icons and the original
  AppImageLauncher AppImage files during shortcut migration.
- Protect user source upgrades with staged, fsynced writes, backups and a
  recovery journal; verify rollback through disk-full and abrupt-exit tests.
- Preserve existing source install data, MIME defaults and managed records.

### Testing
- Cross-distribution headless tests on Ubuntu, Arch and Fedora.
- Arch package build/reinstall/removal tested in disposable CI container.
- CachyOS isolated AppImage security and source-recovery tests passed.
- Real KDE, arbitrary DEB/RPM/Flatpak/AppImage compatibility and physical
  power-loss recovery remain release gates.

---

## 1.0.0-beta.1 (released 2026-11-02)

### Added
- Installed Applications Manager (`manager.py`, `appinstall --manage`)
  - Unified inventory across AppImage, Flatpak, DEB, and RPM backends
  - Search and package-format filtering (All / AppImage / Flatpak / DEB / RPM)
  - Per-application cards with icon, name, version, format, container, status
  - Application actions: Open, Details, Reinstall, Uninstall, Repair Launcher,
    Check for Updates (Flatpak only)
  - AppDetailsDialog with launch history, error details, compatibility notes
  - Light and dark theme support via `ui_style.maybe_dark()`
  - `--screenshot PATH` evidence-capture hook for offscreen rendering
- `result_ui.py`: shared SuccessDialog and FailureDialog windows
- Passive AppImage preview (`PreviewUnavailable`, `unsquashfs` offset scan)
  - AppImage is NEVER executed merely to display metadata
  - Degrades to generic identity (`package-x-generic` icon) with honest notice
- `result_ui.py` integrated into `container_ui.py` workflow
- Screenshot evidence runner (`tools/ui_evidence.py`)
- Phase 4 + Phase 5 GUI evidence screenshots (`evidence/phase4/`)

### Changed
- `confirm.py`: split window construction into `review_window()` function
- `ui_style.py`: added `maybe_dark(app)` and `ghost_button_stylesheet()`
- `container_ui.py`: restyled with info grid, indeterminate progress, stage
  labels, duplicate-click guard, result-dialog hooks
- `appinstall` bash: added `--manage` entry point; VERSION 0.2.0 → 1.0.0-beta.1
- `appinstall.desktop`: comment updated to include DEB/RPM
- PKGBUILD: pkgver 0.2.0 → 1.0.0beta1; added `result_ui.py` and documentation
  to source; added `pyside6` to depends; added `squashfs-tools` to optdepends

### Fixed
- Inventory status inference: container records resolve managed launchers via
  `exports[0].path` when the recorded desktop path is missing
- AppImage target path read from manifest when absent from launch registry
- Unknown status with no problems now reported as "installed"
- `manager.py` b2sum mismatch in PKGBUILD

### Removed
- AppImage runtime-execution fallback (Priority 1 security fix)

## 0.2.0 (previous release)

See git history for prior changes.
