#!/usr/bin/env python3
"""Per-user desktop registration with recoverable source-file updates."""
import configparser
import contextlib
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import stat
import subprocess
import sys

home = Path.home()
data = Path(os.environ.get('XDG_DATA_HOME', home / '.local/share'))
config = Path(os.environ.get('XDG_CONFIG_HOME', home / '.config'))
state = data / 'appinstall'
apps = data / 'applications'
service_menu = data / 'kio' / 'servicemenus' / 'io.github.aboodmohd.AppInstall.AppImageReview.desktop'
bindir = home / '.local/bin'
mime_path = config / 'mimeapps.list'
record = state / 'associations.json'
mimes = [
    'application/vnd.debian.binary-package', 'application/x-deb',
    'application/x-rpm', 'application/vnd.flatpak',
    'application/vnd.flatpak.ref', 'application/vnd.flatpak.repo',
    'application/vnd.appimage', 'application/x-iso9660-appimage',
    'application/x-quickdrop-appimage',
    'application/x-compressed-tar', 'application/x-xz-compressed-tar',
    'application/x-bzip2-compressed-tar', 'application/x-zstd-compressed-tar',
    'application/zip',
]
modules = (
    'integration.py', 'source_transaction.py', 'confirm.py', 'ember_ui.py', 'install_ui_flow.py',
    'package_meta.py', 'install_mode.py', 'ui_style.py', 'qt_compat.py', 'settings.py', 'appimage_backend.py', 'appimage_updates.py', 'fuse_probe.py',
    'native_backend.py', 'container_backend.py', 'container_ui.py', 'install_engine.py',
    'launch_monitor.py', 'lazy_imports.py', 'manager.py', 'manager_qml.py', 'result_ui.py',
    'runtime_probe.py', 'diagnostics_core.py', 'diagnostics_ui.py', 'doctor.py',
    'installation_audit.py', 'desktop_shortcuts.py', 'icon_resolver.py',
    'url_install.py', 'url_dialog.py', 'flathub_catalog.py',
    'catalog_metadata.py', 'catalog_artwork.py', 'catalog_browse.py',
    'repository_catalog.py', 'update_engine.py', 'repository_upgrades.py',
    'portable_update.py', 'release_manifest.py', 'staging.py', 'workers.py', 'recovery.py',
)
ICON_SIZES = (16, 24, 32, 48, 64, 128, 256, 512)
# Flat, makepkg-compatible source basenames; installed to hicolor destinations.
icon_sources = tuple(f'appinstall-{size}.png' for size in ICON_SIZES)
icon_destinations = tuple(
    data / 'icons' / 'hicolor' / f'{size}x{size}' / 'apps' / 'io.github.aboodmohd.AppInstall.png'
    for size in ICON_SIZES)
# QML files that manager_qml.py loads at runtime: Theme.qml, main.qml,
# AppCard.qml, and the qmldir import descriptor. manager_qml.py resolves
# QML_DIR = Path(__file__).parent / 'manager_ui', so these must land in
# $state/manager_ui/ alongside the deployed manager_qml.py.
qml_sources = ('install_ui/EmberSplit.qml', 'install_ui/Action.qml', 'install_ui/Glow.qml',
               'manager_ui/qmldir', 'manager_ui/Theme.qml',
               'manager_ui/main.qml', 'manager_ui/AppCard.qml')
qml_destinations = tuple(state / s for s in qml_sources)
uninstalling = sys.argv[1:] == ['--uninstall']
root = Path(__file__).resolve().parent

if not uninstalling:
    # Check every required file before writing any user-owned location.
    required = ('appinstall', 'io.github.aboodmohd.AppInstall.desktop',
                'io.github.aboodmohd.AppInstall.AppImageReview.desktop', *modules, *icon_sources,
                *qml_sources)
    missing = [name for name in required if not (root / name).is_file()]
    if missing:
        raise SystemExit(
            'Incomplete AppInstall source directory: missing '+
            ', '.join(missing)+'. No user files were changed.'
        )

# The source installer imports from the checkout; the installed uninstall
# helper imports from the deployed user directory.
from source_transaction import SourceTransaction, SourceTransactionError
import release_manifest

deployment = state / 'deployment.json'
manager_files = [
    *(state / name for name in modules),
    *icon_destinations,
    *qml_destinations,
    bindir / 'abood-appinstall',
    bindir / 'abood-appinstall-uninstall',
    apps / 'io.github.aboodmohd.AppInstall.desktop',
    service_menu,
]
destinations = [
    *manager_files,
    deployment,
    record,
    mime_path,
]


def deployment_manifest_targets():
    """Return manager-owned files from the deployment manifest.

    Unknown or unsafe paths are ignored: application payloads, registries,
    containers, settings, launch logs and launcher backups are never manager
    executable files and must survive uninstall.
    """
    known = {str(path.absolute()): path for path in manager_files}
    try:
        if deployment.resolve() != deployment.absolute():
            raise ValueError('redirected deployment manifest')
        recorded = json.loads(deployment.read_text(encoding='utf-8'))
        if not isinstance(recorded, dict) or recorded.get('format') != 2:
            raise ValueError('unsupported deployment manifest version')
        entries = recorded.get('files')
        if not isinstance(entries, dict):
            raise ValueError('invalid deployment file list')
    except (OSError, ValueError) as error:
        print(f'Preserving unverified deployment files: {error}', file=sys.stderr)
        return set()
    verified = set()
    for name, digest in entries.items():
        path = known.get(name)
        if path is None or not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest):
            continue
        try:
            if (path.resolve() == path.absolute() and path.is_file()
                    and hashlib.sha256(path.read_bytes()).hexdigest() == digest):
                verified.add(path)
            elif path.exists() or path.is_symlink():
                print(f'Preserving modified deployment file: {path}', file=sys.stderr)
        except OSError as error:
            print(f'Preserving unverified deployment file {path}: {error}', file=sys.stderr)
    # Already absent destinations need no ownership check or deletion. This
    # lets a later retry finish after the user reviews a preserved file.
    if all(name in known and (known[name] in verified
                             or not remaining_manager_file(known[name]))
           for name in entries):
        verified.add(deployment)
    return verified


def remaining_manager_file(path):
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    except OSError as error:
        print(f'Cannot inspect manager path {path}: {error}', file=sys.stderr)
    return True


@contextlib.contextmanager
def registration_transaction():
    """Run source updates while turning journal faults into clean CLI exits."""
    try:
        with contextlib.ExitStack() as guards:
            container_guard = None
            if uninstalling:
                import launch_monitor
                try:
                    container_guard = guards.enter_context(launch_monitor.container_operation_lock())
                except BlockingIOError:
                    raise SystemExit(
                        'Another AppInstall container operation is active. '
                        'Wait for it to finish, then retry uninstall.') from None
                try:
                    guards.enter_context(launch_monitor.appimage_operation_lock())
                except RuntimeError as error:
                    raise SystemExit(str(error)) from None
            transaction = guards.enter_context(SourceTransaction(state, destinations))
            yield transaction, container_guard
    except SourceTransactionError as error:
        raise SystemExit(
            'AppInstall source update stopped: ' + str(error)
        ) from error


def current_mode(target, default):
    return stat.S_IMODE(target.stat().st_mode) if target.is_file() else default


def cleanup_manager_directories():
    """Remove only known, empty manager-owned directories.

    ``__pycache__`` is manager-generated bytecode. Other directories must be
    empty after the manifest-driven file deletions; unknown contents are left
    untouched and reported, never recursively deleted.
    """
    directories = (
        state / 'manager_ui',
        state / 'install_ui',
        state / 'launchers',
        state / '__pycache__',
    )
    for directory in directories:
        try:
            if directory.is_symlink() or not directory.is_dir():
                continue
            if directory.name == '__pycache__':
                for module in modules:
                    if not module.endswith('.py'):
                        continue
                    for optimization in ('', '1', '2'):
                        cache = Path(importlib.util.cache_from_source(
                            str(state / module), optimization=optimization))
                        # A cache prefix may point outside the deployment.
                        if cache.parent != directory or cache.is_symlink() or not cache.is_file():
                            continue
                        with cache.open('rb') as handle:
                            bytecode = handle.read(4) == importlib.util.MAGIC_NUMBER
                        if bytecode:
                            cache.unlink()
            directory.rmdir()
        except OSError:
            print('Left unrelated directory for review: ' + str(directory),
                  file=sys.stderr)


def quoted(p):
    # Some xdg-mime versions cannot resolve a quoted Exec even without spaces.
    if re.fullmatch(r'/[A-Za-z0-9_./-]+', str(p)):
        return str(p)
    return '"' + str(p).replace('\\', '\\\\\\\\').replace('"', '\\\\\\"').replace('`', '\\\\\\`').replace('$', '\\\\\\$').replace('%', '%%') + '"'

def bootstrap_portable_replacement():
    """Capture the old portable identity while the source transaction is locked."""
    from portable_update import installed_version
    import release_manifest

    launcher = bindir / 'abood-appinstall'
    if not os.path.lexists(launcher):
        return
    old = installed_version(launcher)
    incoming = installed_version(root / 'appinstall')
    if tuple(map(int, incoming.split('.'))) <= tuple(map(int, old.split('.'))):
        return
    registry = state / 'launchers.json'
    evidence = {
        'installed_version': old, 'transaction_context': 'portable-migration',
        'launcher': str(launcher), 'registry': str(registry), 'deployment': str(deployment),
    }
    release_manifest.validate_legacy_evidence(evidence)
    recorded = json.loads(deployment.read_text(encoding='utf-8'))
    if (not isinstance(recorded, dict) or recorded.get('format') != 2
            or not isinstance(recorded.get('files'), dict)
            or recorded['files'].get(str(launcher)) != hashlib.sha256(launcher.read_bytes()).hexdigest()):
        raise release_manifest.TrustStateError('Legacy deployment does not match the installed launcher.')
    if not isinstance(json.loads(registry.read_text(encoding='utf-8')), dict):
        raise release_manifest.TrustStateError('Legacy launcher registry is not an object.')
    if not release_manifest.bootstrap_trust_state(evidence):
        release_manifest.read_trust_state()


# Recovery and publication are serialized across two source installers.
# The metadata journal is recovered before reading MIME defaults, otherwise
# we could reuse values from a partially applied previous attempt.
with registration_transaction() as (transaction, container_guard):
    if not uninstalling:
        import release_manifest
        from portable_update import PortableUpdateError
        floor = release_manifest.trust_state_path()
        try:
            if (release_manifest.read_security_era() is not None
                    or os.path.lexists(floor)):
                release_manifest.read_trust_state(floor)
            else:
                bootstrap_portable_replacement()
        except (OSError, ValueError, release_manifest.TrustStateError, PortableUpdateError) as error:
            raise SystemExit('AppInstall source update stopped: ' + str(error)) from error
    legacy_uninstaller = bindir / 'appinstall-uninstall'
    if not uninstalling and record.is_file() and legacy_uninstaller.is_file():
        legacy_command = ('#!/bin/sh\nexec python3 ' +
                          shlex.quote(str(state / 'integration.py')) +
                          ' --uninstall\n')
        if legacy_uninstaller.read_text(encoding='utf-8', errors='replace') == legacy_command:
            raise SystemExit(
                'A legacy portable AppInstall shares this data directory. '
                'Follow the portable migration in UPGRADE.md before continuing.'
            )
    parser = configparser.RawConfigParser(
        strict=False, delimiters=('=',), interpolation=None)
    parser.optionxform = str
    if mime_path.exists():
        parser.read(mime_path)
    if not parser.has_section('Default Applications'):
        parser.add_section('Default Applications')
    defaults = parser['Default Applications']
    old = json.loads(record.read_text()) if record.exists() else {}
    changes = {}

    if uninstalling:
        import launch_monitor
        detached = launch_monitor.restore_launchers(
            preserve_records=True, container_guard=container_guard)
        active = [item for item in detached['skipped_modified']
                  if 'container operation is active' in str(item).lower()]
        if active:
            raise SystemExit(
                'Another AppInstall container operation is active. Close it and '
                'retry uninstall; no AppInstall files were changed yet.'
            )
        if detached['skipped_modified']:
            raise SystemExit('Review or repair these managed launchers before uninstalling:\n' +
                             '\n'.join(str(item) for item in detached['skipped_modified']))
        for mime, previous in old.items():
            if defaults.get(mime) == 'io.github.aboodmohd.AppInstall.desktop;':
                if previous is None:
                    defaults.pop(mime, None)
                else:
                    defaults[mime] = previous
        # E-F17: if associations.json is missing/partial, a mime that AppInstall
        # still owns must not keep AppInstall's desktop as its default after
        # uninstall — clear it so no stale managed default is left behind.
        for mime in mimes:
            if mime not in old and \
                    defaults.get(mime) == 'io.github.aboodmohd.AppInstall.desktop;':
                defaults.pop(mime, None)
        # Do not remove managed application records, data, or launch logs.
        # Lock inodes are stable rendezvous points. Unlinking one even while
        # unlocked can split a waiter and a new operation across two inodes.
        for target in deployment_manifest_targets():
            if not target.is_symlink() and (target.exists() or target.parent.exists()):
                changes[target] = None
        changes[record] = None
    else:
        for mime in mimes:
            if mime not in old:
                old[mime] = defaults.get(mime)
            defaults[mime] = 'io.github.aboodmohd.AppInstall.desktop;'
        if service_menu.exists() and not service_menu.is_symlink():
            # Never overwrite an unrelated user's same-named service menu.
            existing = service_menu.read_text(encoding='utf-8')
            if 'X-AppInstall-Managed=true' not in existing.splitlines():
                raise SystemExit('An unrelated AppImage service menu already exists at '+
                                 str(service_menu)+'. Nothing was installed.')
        changes[record] = (json.dumps(old).encode(), 0o600)
        for name in modules:
            source = root / name
            changes[state / name] = (
                source.read_bytes(), stat.S_IMODE(source.stat().st_mode))
        app = root / 'appinstall'
        changes[bindir / 'abood-appinstall'] = (
            app.read_bytes(), stat.S_IMODE(app.stat().st_mode))
        desktop = (root / 'io.github.aboodmohd.AppInstall.desktop').read_text().replace(
            'Exec=appinstall %F',
            'Exec=' + quoted(bindir / 'abood-appinstall') + ' %F')
        changes[apps / 'io.github.aboodmohd.AppInstall.desktop'] = (desktop.encode(), 0o644)
        review_menu = (root / 'io.github.aboodmohd.AppInstall.AppImageReview.desktop').read_text().replace(
            'Exec=appinstall %f',
            'Exec=' + quoted(bindir / 'abood-appinstall') + ' %f')
        changes[service_menu] = (review_menu.encode(), 0o755)
        for size in ICON_SIZES:
            src_icon = root / f'appinstall-{size}.png'
            dst_icon = data / 'icons' / 'hicolor' / f'{size}x{size}' / 'apps' / 'io.github.aboodmohd.AppInstall.png'
            changes[dst_icon] = (src_icon.read_bytes(), 0o644)
        for src in qml_sources:
            source = root / src
            changes[state / src] = (
                source.read_bytes(), stat.S_IMODE(source.stat().st_mode))
        uninstall = (
            '#!/bin/sh\nexec python3 '+
            shlex.quote(str(state / 'integration.py'))+
            ' --uninstall\n')
        changes[bindir / 'abood-appinstall-uninstall'] = (
            uninstall.encode(), 0o755)
        changes[deployment] = (json.dumps({
            'format': 2,
            'files': {
                str(path.absolute()): hashlib.sha256(changes[path][0]).hexdigest()
                for path in manager_files
            },
        }).encode(), 0o600)

    with io.StringIO() as buffer:
        parser.write(buffer, space_around_delimiters=False)
        changes[mime_path] = (
            buffer.getvalue().encode(),
            current_mode(mime_path, 0o600))
    try:
        transaction.apply(changes)
    except (OSError, RuntimeError) as error:
        raise SystemExit(
            'AppInstall source registration failed: ' + str(error)
        ) from error
    if not uninstalling:
        # A fresh signed install records its trust floor only after the source
        # transaction committed; it never replaces an existing floor.
        evidence = release_manifest.authenticated_install_path()
        if os.path.lexists(evidence):
            # E-F11: a missing/unparseable VERSION line must produce a clean
            # error, not a TypeError from indexing a None match.
            version_match = re.search(rb'(?m)^VERSION="([0-9]+\.[0-9]+\.[0-9]+)"$',
                                      (root / 'appinstall').read_bytes())
            if not version_match:
                raise SystemExit(
                    'AppInstall authenticated install could not read the release '
                    'version from the packaged launcher; nothing was recorded.')
            incoming = version_match[1].decode()
            try:
                recorded = release_manifest.initialize_authenticated_trust(evidence, incoming)
                if not recorded:
                    # False means the floor/era already existed. The evidence is
                    # only redundant when the existing floor matches it; a
                    # differing floor must never silently destroy the proof.
                    floor = release_manifest.read_trust_state()
                    try:
                        retained = json.loads(evidence.read_text(encoding='utf-8'))
                    except (OSError, ValueError):
                        retained = {}
                    matches = (isinstance(retained, dict)
                               and floor.get('sequence') == retained.get('sequence')
                               and floor.get('manifest_sha256') == retained.get('manifest_sha256')
                               and floor.get('release') == retained.get('release'))
                    if not matches:
                        raise release_manifest.TrustStateError(
                            'A differing trust floor already exists; '
                            'authenticated install evidence was preserved.')
                os.unlink(evidence)
            except release_manifest.TrustStateError as error:
                raise SystemExit(
                    'AppInstall authenticated install could not record its trust floor: '
                    + str(error)) from error

if uninstalling:
    cleanup_manager_directories()

if not uninstalling:
    # Launcher migrations are deliberately post-commit: the source modules
    # are ready before modifying existing managed application launchers.
    sys.path.insert(0, str(state))
    import launch_monitor
    for message in launch_monitor.synchronize():
        print('Launcher migration:', message, file=sys.stderr)
    for message in launch_monitor.migrate_export_launchers()['skipped']:
        print('Export launcher migration skipped:', message, file=sys.stderr)
    # Older versions tracked user Flatpaks through local export overrides.
    for entry in apps.glob('*.desktop'):
        try:
            meta = launch_monitor.desktop_values(entry.read_text())
            if meta.get('X-Flatpak'):
                launch_monitor.adopt_flatpak(meta['X-Flatpak'])
        except (OSError, ValueError, RuntimeError, configparser.Error):
            pass
    try:
        migration = launch_monitor.migrate_flatpak_launchers()
        for name in migration['migrated']:
            print('Flatpak launcher migrated to native export: '+name, file=sys.stderr)
        for name in migration['skipped']:
            print('Flatpak launcher review needed (left unchanged): '+name, file=sys.stderr)
    except (OSError, ValueError, RuntimeError, configparser.Error) as error:
        print('Flatpak launcher migration skipped: '+str(error), file=sys.stderr)

if shutil.which('update-desktop-database'):
    subprocess.run(['update-desktop-database', str(apps)], check=False)
if uninstalling:
    remaining = [path for path in manager_files if remaining_manager_file(path)]
    if remaining:
        print('Incomplete AppInstall removal. Preserved modified, unverified or '
              'inaccessible manager paths:', file=sys.stderr)
        for path in remaining:
            print(f'  {path}', file=sys.stderr)
        print('Installed applications were kept. Review these paths and retry '
              'from a trusted source checkout with integration.py --uninstall.',
              file=sys.stderr)
        raise SystemExit(2)
    print('AppInstall manager removed. Installed applications and their data were kept.')
else:
    print('AppInstall desktop registration updated.')
