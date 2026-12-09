# Upstream compatibility review

CachyOS KDE is AppInstall's primary real-desktop acceptance platform. This
document records the upstream projects reviewed for compatibility, the exact
reference studied, their licenses and the concrete requirements AppInstall
keeps. **No upstream code was copied.** Where upstream code was read, it was
used only to understand documented behavior.

Reviewed on 2026-12-09. References are repository commits unless noted.

| Project | Reviewed reference | License | What was studied |
|---|---|---|---|
| CachyOS/packageinstaller | `d4dd983b7947f028df75d8a435f37b7bb9188043` | GPL-3.0 | README; `libpi/src/alpm.cpp` repository/architecture handling |
| CachyOS/CachyOS-PKGBUILDS | `50d6a75b282bc9317c7c4196b54669399bb53267` | No SPDX file reported | README and packaging conventions |
| CachyOS/CachyOS-Settings | `984681c7d143641944ab7caf50817017bcd2af8d` | GPL-3.0 | README: udev, sysctl, zram and scheduler defaults |
| CachyOS/cachyos-kde-settings | `717481de49f3ca21f7b885b3cf11bac58bd160b8` | No SPDX file reported | KDE defaults repository layout |
| CachyOS/cachyos-hooks | `fd76d46dd01ba7512dc6ccfc3ebfabbbefa9a881` | No SPDX file reported | README and pacman hook names/semantics |
| CachyOS/pacman | `45c4eef61de33bcdf3efcc2e97dc5eefb29e97b4` | GPL-2.0 | README and patched tree (CachyOS pacman) |
| AppImage/type2-runtime | `fedfad51acc2860b2916a1eef32ba4a500ff31ef` | NOASSERTION (see repo) | README: statically linked runtime, FUSE mount, no libfuse2 dependency |
| AppImage/AppImageUpdate | `a211784dfc746fdb6d8d32d6bb39add451c1ddeb` | MIT | README: embedded update information, zsync delta updates, signature validation |
| flatpak/flatpak | `7f83d9ed987b3bc00aeff005cca4ff7df09f635a` | LGPL-2.1 | Install locations and export behavior |
| rpm-software-management/rpm | `b87011b8945fa7a323a48a3717598b1b28595357` | NOASSERTION (GPL/LGPL mix) | Transaction semantics |
| dpkg/dpkg | tag `1.23.12` (cgit `main`) | GPL-2.0 (verify at source) | Package management model |
| 89luca89/distrobox | `aace0cb034782bfd8490953c2ac4caf95485fb33` | GPL-3.0 | Container and export locations |
| containers/podman | `1530eaae691fc7dff0fbecc08678915e1191bb70` | Apache-2.0 | Rootless storage and locking |
| freedesktop specifications | Desktop Entry, shared-mime-info, XDG Base Directory specs | Specification texts are freely available | Entry keys, Exec field codes, MIME registration, directory layout |

Licenses were read from each repository's metadata; entries marked "No SPDX
file reported" or "NOASSERTION" must be checked in the repository before any
reuse. Nothing from these projects is vendored into AppInstall.

## Concrete compatibility requirements

### 1. Package detection and architecture validation
- Read repository metadata through libalpm semantics (`alpm_option_get_physical_architectures`, default `SigLevel`) without root, as packageinstaller does.
- Accept only native x86_64/aarch64 hosts (`supported_arch`); a foreign package is refused, never emulated (ARM64 gate tests).
- Detect the distro family from `os-release` data treated as inert text, never sourced.
- Distinguish a repository-owned package from a local `pacman -U`/`apt install ./file`/`dnf install ./file`: only repository packages inherit the distribution keyring.

### 2. Crash-resistant installation transactions
- Publish multi-file changes through `SourceTransaction` (journal + fsync + recovery); never partially replace the manager tree.
- Native installs stay inside one package-manager transaction; never mix pacman and apt/dnf state.
- Trust state advances only after the package/source transaction commits.

### 3. Safe cancellation, interruption and recovery
- Staged downloads in a private `0700` temp directory; no resume into the install path.
- Interruption after install but before the floor write retains signed evidence and reports `recovery-required` (exit 6); recovery re-verifies locally.
- Never remove a package-manager database lock; recover through the package manager.

### 4. Application names, icons and identities
- Follow the Desktop Entry Specification: `Name`, `Icon`, `Exec` with `%f/%F/%u/%U`, `MimeType`, `TryExec`, `StartupWMClass`, `NoDisplay`, `Categories`.
- Prefer AppStream metadata when present; fall back to the icon theme and a generated tile (packageinstaller's model).
- Use stable per-app identities (`appimage:<hash>`, `deb:<pkg>`) rather than display names.

### 5. Backend-specific installation locations
- AppImages: `~/Applications/<generation>` with launchers under the application runtime root (`$XDG_DATA_HOME/appinstall-apps/launchers`).
- Flatpak: system `/var/lib/flatpak`, user `~/.local/share/flatpak`, exports under `exports/share/applications`.
- DEB/RPM third-party apps: inside the AppInstall-managed Distrobox container, with export launchers outside the manager data tree.
- Manager files: `$XDG_DATA_HOME/appinstall`; trust state: `$XDG_STATE_HOME/appinstall`; never mix them.

### 6. Dolphin, KRunner, menu and taskbar integration
- Install a desktop entry advertising every handled MIME type in `MimeType=`, plus a KIO service menu; rely on `update-desktop-database` and `kbuildsycoca`.
- Use `StartupWMClass`/correct `Exec` so KRunner and taskbar grouping identify one window.
- Dolphin dispatch is known to be **intermittent and undiagnosed**; passing reruns are not a fix.

### 7. Package-manager ownership and transaction boundaries
- Never overwrite files owned by another package; verify package identity (`name`, `Homepage`, `Version`, `Architecture`) before install.
- Respect pacman hook conventions (CachyOS hooks run after transactions); do not run hooks by hand.
- Native removal must detach managed launchers before package files disappear.

### 8. Minimal RAM, CPU, dependencies and storage
- Keep the manager importable without PySide6 for CLI work; QML/PySide6 only for the GUI.
- No mandatory new dependencies beyond the distribution's python3, Qt/PySide6, xdg-utils, gpgv/gnupg for signed updates.
- Baselines for v1.10.5: CLI 0.006–0.026 s / 12.3 MiB peak; offscreen QML smoke 1.1–2.8 s / 145–148 MiB peak, ~146 MiB idle; portable archive ~312 KB.

### 9. Asynchronous download, installation and icon loading
- Never block the Qt event loop while downloading, installing or loading icons; use worker processes with teardown that survives crashes (container UI lifecycle tests).
- Bound downloads by size and time; verify before publishing.

### 10. Genuine regression tests
- Every compatibility change needs a genuine test: real packages, real GPG keys, real filesystems, or hosted native runners. Mocks are not accepted as runtime evidence.
- Keep the existing gates: Debian, Ubuntu, Mint, Fedora, Arch and native ARM64 workflows.

## Confirmed issues worth remembering
- zsync2 (used by `appimageupdatetool`) requires an HTTP server with **Range** support; a server without it makes updates fail even though the download completes.
- `appimageupdatetool` needs FUSE for mounted execution; in containers without `/dev/fuse` the update path fails.
- A revoked sibling signing subkey must not invalidate a signature made by another subkey of the same primary key (`gpgv` reports `REVKEYSIG` for the keyring entry, not necessarily the signer).
- `gpgv` `VALIDSIG` field 1 is the signing key; the primary key fingerprint is field 11. Pins must compare the primary key.
