#!/usr/bin/env python3
"""Duplicate/legacy AppInstall installation detection and safe migration.

v2.0.1 M0/M1. Read-only detection by default; migration is opt-in,
ownership-verified, backup-backed and never touches trust state,
containers, managed-application registries or user data.

Detects:
- native package installs (pacman/dpkg/rpm)
- source/portable installs (~/.local/bin launcher + deployment.json)
- desktop entries in system and user scopes (menu shadowing)
- stale Exec targets and version mismatches
- legacy leftovers (old uninstaller name, generic Exec names)

All roots and the subprocess runner are injectable so disposable
fixtures can reproduce every conflict without touching the host.

CLI:
    installation_audit.py [--json]            # read-only report
    installation_audit.py --migrate [--yes]   # plan; apply with --yes
"""
import argparse
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import time

DESKTOP_ID = 'io.github.aboodmohd.AppInstall'
REVIEW_ID = DESKTOP_ID + '.AppImageReview'
PACKAGE = 'abood-appinstall'
_VERSION_RE = re.compile(rb'^VERSION="([0-9][0-9.]*)"$', re.M)
_SEMVER_RE = re.compile(r'[0-9]+\.[0-9]+\.[0-9]+')
_FIELD_CODES = set('%fFuUdDnNickvm')


def _default_run(command, **kwargs):
    return subprocess.run(command, capture_output=True, text=True,
                          timeout=60, **kwargs)


def _version_from_package_output(manager, output):
    match = _SEMVER_RE.search(output.strip())
    return match.group(0) if match else ''


def detect_native(run):
    """Return a list of NativeInstall dicts from every available query."""
    installs = []
    which = shutil.which
    if which('pacman'):
        try:
            result = run(['pacman', '-Q', PACKAGE])
            if result.returncode == 0:
                installs.append({'manager': 'pacman', 'version':
                                 _version_from_package_output('pacman', result.stdout)})
        except (OSError, subprocess.SubprocessError):
            pass
    if which('dpkg-query'):
        try:
            result = run(['dpkg-query', '-W', '-f=${Version}', PACKAGE])
            if result.returncode == 0:
                installs.append({'manager': 'dpkg', 'version':
                                 _version_from_package_output('dpkg', result.stdout)})
        except (OSError, subprocess.SubprocessError):
            pass
    if which('rpm'):
        try:
            result = run(['rpm', '-q', '--queryformat', '%{VERSION}-%{RELEASE}', PACKAGE])
            if result.returncode == 0:
                installs.append({'manager': 'rpm', 'version':
                                 _version_from_package_output('rpm', result.stdout)})
        except (OSError, subprocess.SubprocessError):
            pass
    return installs


def detect_source(home, data_home, state_home=None):
    """Return the source/portable install descriptor, or None."""
    launcher = Path(home) / '.local/bin' / PACKAGE
    deployment = Path(data_home) / 'appinstall' / 'deployment.json'
    if not launcher.exists() and not deployment.exists():
        return None
    version = ''
    owned = ()
    try:
        match = _VERSION_RE.search(launcher.read_bytes())
        if match:
            version = match.group(1).decode()
    except OSError:
        pass
    if deployment.is_file():
        try:
            record = json.loads(deployment.read_text())
            if isinstance(record, dict) and record.get('format') == 2:
                owned = tuple(sorted(record.get('files', {})))
        except (OSError, ValueError):
            pass
    return {'launcher': str(launcher), 'deployment': str(deployment),
            'version': version, 'owned_files': owned,
            'launcher_exists': launcher.exists()}


def _parse_desktop_entry(path):
    text = path.read_text(errors='replace')
    exec_value = ''
    name = ''
    for line in text.splitlines():
        if line.startswith('Exec=') and not exec_value:
            exec_value = line[len('Exec='):].strip()
        elif line.startswith('Name=') and not name:
            name = line[len('Name='):].strip()
    return exec_value, name


def _exec_target(exec_value):
    """Resolve the executable token of an Exec= line (field codes removed)."""
    if not exec_value:
        return ''
    try:
        tokens = shlex.split(exec_value)
    except ValueError:
        return ''
    tokens = [t for t in tokens if t and t.strip('%') not in _FIELD_CODES]
    if not tokens:
        return ''
    token = tokens[0]
    if token.startswith('/'):
        return token
    resolved = shutil.which(token)
    return resolved or token


def detect_entries(home, data_home, system_app_dirs):
    """Desktop entries for this product in system and user scopes."""
    entries = []
    scopes = []
    for directory in system_app_dirs:
        scopes.append((Path(directory), 'system'))
    scopes.append((Path(data_home) / 'applications', 'user'))
    scopes.append((Path(data_home) / 'kio' / 'servicemenus', 'user'))
    for directory, scope in scopes:
        if not directory.is_dir():
            continue
        try:
            candidates = sorted(p for p in directory.iterdir()
                                if p.name.startswith(DESKTOP_ID) and p.suffix == '.desktop')
        except OSError:
            continue
        for path in candidates:
            if path.is_symlink():
                continue
            try:
                exec_value, name = _parse_desktop_entry(path)
            except OSError:
                continue
            target = _exec_target(exec_value)
            version = ''
            if target and Path(target).is_file():
                try:
                    match = _VERSION_RE.search(Path(target).read_bytes())
                    if match:
                        version = match.group(1).decode()
                except OSError:
                    pass
            entries.append({'path': str(path), 'scope': scope, 'name': name,
                            'exec': exec_value, 'exec_target': target,
                            'target_exists': bool(target) and Path(target).is_file(),
                            'version': version})
    return entries


def detect_legacy(home, data_home):
    leftovers = []
    old_uninstaller = Path(home) / '.local/bin' / 'appinstall-uninstall'
    if old_uninstaller.is_file():
        leftovers.append({'kind': 'legacy-uninstaller', 'path': str(old_uninstaller)})
    return leftovers


def detect(run=None, home=None, data_home=None, config_home=None,
           state_home=None, system_app_dirs=None):
    """Full read-only audit. Every root is injectable for fixtures."""
    run = run or _default_run
    home = Path(home) if home else Path(os.environ.get('HOME', Path.home()))
    data_home = Path(data_home) if data_home else Path(
        os.environ.get('XDG_DATA_HOME', home / '.local/share'))
    config_home = Path(config_home) if config_home else Path(
        os.environ.get('XDG_CONFIG_HOME', home / '.config'))
    state_home = Path(state_home) if state_home else Path(
        os.environ.get('XDG_STATE_HOME', home / '.local/state'))
    if system_app_dirs is None:
        system_app_dirs = ['/usr/share/applications', '/usr/local/share/applications']

    native = detect_native(run)
    source = detect_source(home, data_home, state_home)
    entries = detect_entries(home, data_home, system_app_dirs)
    legacy = detect_legacy(home, data_home)

    conflicts = []
    if native and source:
        conflicts.append({
            'kind': 'duplicate-installation',
            'detail': (f'AppInstall is installed natively ({native[0]["manager"]} '
                       f'{native[0]["version"] or "unknown"}) and from source/portable '
                       f'({source["version"] or "unknown"}). The menu shows one entry but '
                       'the user-scope desktop file can shadow the native one, so the '
                       'launcher may open the older copy.')})
    by_id = {}
    for entry in entries:
        by_id.setdefault(Path(entry['path']).name, []).append(entry)
    for name, group in by_id.items():
        scopes = {entry['scope'] for entry in group}
        if 'system' in scopes and 'user' in scopes:
            conflicts.append({
                'kind': 'shadowed-desktop-entry',
                'detail': (f'{name} exists in both system and user scope; the user copy '
                           'shadows the system entry in the application menu.'),
                'paths': [entry['path'] for entry in group]})
    for entry in entries:
        if entry['exec_target'] and not entry['target_exists']:
            conflicts.append({
                'kind': 'stale-exec',
                'detail': (f'{entry["path"]} runs {entry["exec_target"]}, which no '
                           'longer exists.'),
                'paths': [entry['path']]})
        elif entry['exec_target'] and not entry['exec_target'].startswith('/'):
            conflicts.append({
                'kind': 'generic-exec',
                'detail': (f'{entry["path"]} runs the generic name '
                           f'{entry["exec_target"]}; it resolves through PATH and can '
                           'point at an unexpected copy.'),
                'paths': [entry['path']]})
    newest = max([n['version'] for n in native] + [source['version'] if source else ''],
                 key=lambda v: tuple(int(p) for p in v.split('.')) if v and v[0].isdigit() else (0,)) if (native or source) else ''
    if newest:
        for entry in entries:
            if entry['version'] and entry['version'] != newest and entry['target_exists']:
                conflicts.append({
                    'kind': 'version-mismatch',
                    'detail': (f'{entry["path"]} opens AppInstall {entry["version"]} '
                               f'while the newest installation is {newest}.'),
                    'paths': [entry['path']]})
    conflicts.extend(legacy)

    healthy = not conflicts
    return {'healthy': healthy, 'native': native, 'source': source,
            'entries': entries, 'conflicts': conflicts,
            'roots': {'home': str(home), 'data_home': str(data_home),
                      'state_home': str(state_home)}}


def describe(report):
    lines = []
    if report['native']:
        for install in report['native']:
            lines.append(f"Native package: {install['manager']} {install['version'] or 'unknown'}")
    else:
        lines.append('Native package: none detected')
    source = report['source']
    if source:
        lines.append(f"Source/portable install: {source['version'] or 'unknown'} "
                     f"({source['launcher']})")
    else:
        lines.append('Source/portable install: none detected')
    for entry in report['entries']:
        state = 'ok' if entry['target_exists'] else 'STALE (target missing)'
        lines.append(f"Desktop entry [{entry['scope']}]: {entry['path']} -> "
                     f"{entry['exec_target'] or '??'} ({state})")
    if report['conflicts']:
        lines.append('Conflicts:')
        for conflict in report['conflicts']:
            lines.append(f"  - {conflict['kind']}: {conflict['detail']}")
    else:
        lines.append('No duplicate-installation conflicts detected.')
    return '\n'.join(lines)


# ── migration (M1) ─────────────────────────────────────────────────────────

def migration_plan(report, home=None, data_home=None):
    """Ownership-verified cleanup steps. Never touches trust state,
    containers, registries, managed-app launchers or user data."""
    home = Path(home) if home else Path(report['roots']['home'])
    data_home = Path(data_home) if data_home else Path(report['roots']['data_home'])
    native = report['native']
    source = report['source']
    steps = []
    if not native or not source:
        # Only orphan/stale desktop entries are auto-cleanable here.
        for conflict in report['conflicts']:
            if conflict['kind'] == 'stale-exec' and conflict.get('paths'):
                steps.append({'action': 'remove-stale-desktop-entry',
                              'path': conflict['paths'][0],
                              'reason': conflict['detail'], 'verified': True})
        for leftover in report['conflicts']:
            if leftover['kind'] == 'legacy-uninstaller':
                steps.append({'action': 'remove-legacy-uninstaller',
                              'path': leftover['path'],
                              'reason': 'Legacy v1.10.x uninstaller name',
                              'verified': True})
        return steps
    native_version = native[0]['version']
    source_version = source['version']

    def _semver(value):
        try:
            return tuple(int(part) for part in value.split('.'))
        except ValueError:
            return (0,)

    if source_version and native_version and _semver(source_version) > _semver(native_version):
        steps.append({'action': 'keep-source-remove-native-guided',
                      'path': '',
                      'reason': (f'The source/portable install ({source_version}) is '
                                 f'newer than the native package ({native_version}). '
                                 'Remove the native package with your package manager, '
                                 'or run the portable updater to match; AppInstall will '
                                 'not uninstall system packages for you.'),
                      'verified': False})
        return steps

    # Native is newest (or equal): retire the user-scope duplicates.
    owned = set(source['owned_files']) if source else set()
    for entry in report['entries']:
        if entry['scope'] != 'user':
            continue
        path = entry['path']
        if path in owned:
            steps.append({'action': 'remove-user-desktop-entry', 'path': path,
                          'reason': 'User-scope duplicate of the native installation '
                                    '(ownership recorded in deployment.json)',
                          'verified': True})
        else:
            steps.append({'action': 'report-modified-desktop-entry', 'path': path,
                          'reason': 'User-scope entry not recorded in deployment.json '
                                    '(modified or foreign); left untouched.',
                          'verified': False})
    if source['launcher_exists']:
        steps.append({'action': 'remove-source-launcher', 'path': source['launcher'],
                      'reason': 'Source/portable launcher retired in favour of the '
                                'native package', 'verified': True})
    for leftover in report['conflicts']:
        if leftover['kind'] == 'legacy-uninstaller':
            steps.append({'action': 'remove-legacy-uninstaller',
                          'path': leftover['path'],
                          'reason': 'Legacy v1.10.x uninstaller name',
                          'verified': True})
    return steps


def apply_migration(report, plan, run=None, state_home=None, backup=True):
    """Execute verified cleanup steps with timestamped backups.

    Only steps marked verified are executed; guided steps are reported.
    Trust state, containers, registries and user data are never touched.
    """
    run = run or _default_run
    state_home = Path(state_home) if state_home else Path(report['roots']['state_home'])
    results = []
    backup_dir = None
    if backup:
        backup_dir = state_home / 'duplicate-migration-backup' / time.strftime('%Y%m%d-%H%M%S')
        backup_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    for step in plan:
        path = Path(step['path']) if step['path'] else None
        if not step['verified']:
            results.append({**step, 'status': 'guided'})
            continue
        try:
            if step['action'] in ('remove-user-desktop-entry', 'remove-stale-desktop-entry',
                                  'remove-source-launcher', 'remove-legacy-uninstaller'):
                if path is None or not path.exists():
                    results.append({**step, 'status': 'already-absent'})
                    continue
                if backup_dir is not None:
                    shutil.copy2(path, backup_dir / path.name)
                path.unlink()
                results.append({**step, 'status': 'removed'})
            else:
                results.append({**step, 'status': 'guided'})
        except OSError as error:
            results.append({**step, 'status': 'failed', 'error': str(error)})
    if backup_dir is not None and any(r['status'] == 'removed' for r in results):
        results.append({'action': 'backup', 'path': str(backup_dir),
                        'status': 'created',
                        'reason': 'Originals preserved for rollback'})
    if shutil.which('update-desktop-database'):
        try:
            run(['update-desktop-database', str(Path(report['roots']['data_home']) / 'applications')])
        except (OSError, subprocess.SubprocessError):
            pass
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(description='AppInstall duplicate-installation audit')
    parser.add_argument('--json', action='store_true')
    parser.add_argument('--migrate', action='store_true',
                        help='print the migration plan (add --yes to apply)')
    parser.add_argument('--yes', action='store_true', help='apply verified cleanup steps')
    args = parser.parse_args(argv)
    report = detect()
    if args.migrate:
        plan = migration_plan(report)
        if args.yes:
            results = apply_migration(report, plan)
            if args.json:
                print(json.dumps({'plan': plan, 'results': results}, indent=2))
            else:
                for result in results:
                    print(f"{result['status']:>14}  {result['action']}: "
                          f"{result.get('path', '')} {result.get('reason', '')}".rstrip())
            return 0
        if args.json:
            print(json.dumps({'plan': plan}, indent=2))
        else:
            print(describe(report))
            print('\nMigration plan (nothing changed; re-run with --migrate --yes):')
            for step in plan:
                print(f"  - {step['action']}: {step.get('path', '(guided)')} — "
                      f"{step['reason']}")
            if not plan:
                print('  (nothing to migrate)')
        return 0
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(describe(report))
    return 0 if report['healthy'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
