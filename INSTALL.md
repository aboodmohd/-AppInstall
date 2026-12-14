# AppInstall Installation Guide

The new package and launcher identity is `abood-appinstall`. For existing installations, see [migration and rollback](UPGRADE.md#migration-from-the-legacy-appinstall-package). Do not install the unrelated `appinstall` from the AUR.

## One-command installation

Run the installer as your regular desktop user:

```sh
curl -fsSL https://raw.githubusercontent.com/aboodmohd/-AppInstall/main/install.sh | bash
```

The installer selects the **native** package from the latest published
stable GitHub release and checks its SHA-256 before any package operation.
Arch Linux and CachyOS use pacman; Debian 13, Ubuntu 24.04/26.04 and Linux
Mint 22 use APT; and Fedora 44 x86_64 uses DNF when the release includes
the matching RPM. The installer rejects unsupported platforms or a missing
native asset, never substituting an Arch or Debian package. Ensure Python 3
and curl are available; Ubuntu needs the Universe repository enabled.

APT installs the selected `.deb` with `--no-install-recommends`. The package
declares alternative Qt bindings so APT can satisfy the dependency from the
distribution's repositories. Install optional backends separately as needed.
On Arch and CachyOS, the installer offers optional backends after setup.

Use `--dry-run` to inspect the package selection and `--uninstall` to remove
AppInstall. Use `--set-defaults` to opt into changing per-user file handlers
or `--no-defaults` to keep them. Previous defaults are backed up.

## Portable source route for other Linux distributions (v1.10.4)

**Use this route if the native one-command installer rejects your host.**
It is suitable for Linux desktop systems capable of running Python 3, Bash,
freedesktop xdg-utils and PySide6/Qt Quick. It does not need root for
AppInstall itself and does not attempt to run foreign package managers.
Not all distributions or desktop sessions are tested.

### Independently authenticated release installation (recommended)

The published release includes the portable archive and a signed manifest.
Download `appinstall-1.10.4-portable.tar.gz`, `appinstall-release.json`,
`appinstall-release.json.asc` and `SHA256SUMS` from the
[v1.10.4 release page](https://github.com/aboodmohd/-AppInstall/releases/tag/v1.10.4),
then install as your regular desktop user:

```bash
# Independently verify the manifest signature BEFORE running any downloaded
# installer code. Import the public key obtained from the repository or docs
# (never from the release download) into a throwaway keyring, and confirm the
# fingerprint out of band.
export GNUPGHOME="$(mktemp -d)"
gpg --import /path/to/AppInstall-release-key.asc
gpg --verify appinstall-release.json.asc appinstall-release.json
# Verify only the portable artifact you downloaded.
grep '  appinstall-1.10.4-portable.tar.gz$' SHA256SUMS | sha256sum -c -
tar -xzf appinstall-1.10.4-portable.tar.gz
cd appinstall-1.10.4
bash ./install-user.sh \
  --release-manifest ../appinstall-release.json \
  --release-signature ../appinstall-release.json.asc \
  --release-archive ../appinstall-1.10.4-portable.tar.gz
~/.local/bin/abood-appinstall --version
~/.local/bin/abood-appinstall --manage
```

The installer verifies the detached signature over the exact manifest bytes
with the pinned release key, validates the manifest and release identity,
compares the extracted tree and the archive size/SHA-256, and records the
verified release sequence only after the source transaction commits. Your
first signed update then works through the normal updater:

```bash
python3 "$HOME/.local/share/appinstall/portable_update.py" --desktop-check
```

If a release is newer, update from the manager or with
`--desktop-update <tag>`. If an update is interrupted after installation,
the CLI reports `recovery-required` and
`python3 "$HOME/.local/share/appinstall/portable_update.py" --recover-trust`
reconciles from retained local signed evidence.

### Manual source installation (not independently authenticated)

A checkout or extracted archive installed without the three `--release-*`
options is a manual source install:

```bash
git clone --depth 1 https://github.com/aboodmohd/-AppInstall.git
cd -- -AppInstall
bash ./install-user.sh
```

It is **not** independently authenticated: it establishes no trust floor and
cannot self-update. Reinstall from a signed release to enable updates.
Running it from an extracted pacman package is not supported.

Managed application launchers are standalone scripts under
`~/.local/share/appinstall/launchers/`. They need Python 3 (the system
`/usr/bin/python3` is used when available) and the application's own runtime:
Flatpak for Flatpak apps, Podman and Distrobox for container DEB/RPM apps,
FUSE 2 or an extracted AppImage directory for AppImages. Qt/PySide6 is only
required for AppInstall's own manager UI. Removing AppInstall's program files
does not remove managed applications or their launchers; native package
removal additionally detaches any older monitored launchers before deletion.

The portable route is user-local. Uninstall it using
`~/.local/bin/abood-appinstall-uninstall`, not `sudo dnf/pacman/apt remove`.
It warns and requests interactive permission if a native AppInstall is
installed by pacman, dpkg or RPM. If the PySide6/Qt Quick dependency is
absent, Discover Apps cannot open; KDialog/Zenity CLI fallback may still
work for some operations. Install graphical dependencies through your
host's package manager.

## What install-user.sh does

- Registers `io.github.aboodmohd.AppInstall.desktop` as the default handler for supported MIME types
- Copies AppInstall modules to `~/.local/share/appinstall/`
- Copies the launcher to `~/.local/bin/abood-appinstall`
- Creates `~/.local/bin/abood-appinstall-uninstall`
- Migrates existing launchers via `launch_monitor.synchronize()`

## Uninstall

See [the removal and purge contract](REMOVAL_AND_PURGE_CONTRACT.md) for exactly what is removed, what is preserved, and how blocked removals are handled.

For a source/user installation:

```sh
~/.local/bin/abood-appinstall-uninstall
```

This restores previous MIME associations that AppInstall still owns and removes the user-level registration. For a pacman-managed system package, run `install.sh --uninstall` instead. Do not run the source uninstaller as a substitute for removing the system package. Managed applications and their data are kept.

### If source recovery is quarantined

An interrupted update with a corrupt journal may have published only some
files. AppInstall stops subsequent source installs, updates, and removals
rather than trying to infer what to restore.

1. Stop AppInstall operations. Do not delete the quarantine, replace deployed
   files, or remove the adjacent `.appinstall-backup-*` and
   `.appinstall-stage-*` files.
2. Record the error and take a private backup of the quarantine directory,
   adjacent transaction files, and affected installation paths. The
   quarantine is under `${XDG_DATA_HOME:-$HOME/.local/share}/appinstall`.
3. Have the deployment and backups checked against a trusted AppInstall
   build. If ownership or the intended version cannot be verified, leave
   the installation blocked and seek support. Do not replay the corrupt
   journal or restore files solely by their backup name.
4. Only after the deployment has been verified and repaired, archive the
   quarantine outside AppInstall's state directory, retaining your copy
   and the backups. Then retry the source operation.

Normal uninstallation is not an application-data purge. Do not remove the
entire AppInstall data directory as a substitute: it can contain application
records, container data, and recovery evidence.

## Avoid mixed installations

A previous source installation in `~/.local/bin/abood-appinstall` can take precedence over the packaged `/usr/bin/abood-appinstall` depending on your `PATH`. After installing or upgrading, check:

```sh
type -a abood-appinstall
command -v appinstall
```

If both are listed, decide which installation to keep. Use the source uninstaller only when you intend to remove that user copy; it restores only associations that it still owns. `install-user.sh` warns and asks permission before creating a user copy when a pacman-managed package exists. Nothing is removed automatically.

## Double-click usage

After explicitly selecting AppInstall as the default handler, double-click a supported file (file-manager behavior can vary):
- `.AppImage` — AppImage installation
- `.flatpak` / `.flatpakref` — Flatpak installation
- `.flatpakrepo` — Flatpak repository addition
- `.deb` / `.rpm` — DEB/RPM installation via Distrobox container

Or run from the command line:
```sh
abood-appinstall FILE.AppImage
abood-appinstall --manage          # Installed Applications Manager
abood-appinstall --diagnostics     # Application Diagnostics
abood-appinstall --list            # List managed applications
abood-appinstall --remove NAME     # Remove a managed application
abood-appinstall --install-url https://example.com/releases/application.AppImage
```
