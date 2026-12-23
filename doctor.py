#!/usr/bin/env python3
"""Read-only diagnostics (``appinstall doctor``) and plan-first repair
(``appinstall repair``). M5.

Doctor never mutates application state: it does not start containers,
delete locks, touch registries, or prune anything. (Reading launch history
may create the empty ~/.local/state/appinstall directory on a fresh
profile; no files are written into it by doctor.) Repair first publishes a plan
(``--check``/``--dry-run``); only ``repair --apply --yes`` executes the
executable repairs (currently: regenerating a managed launcher from its
recorded original desktop text, via the existing diagnostics_core path),
and every applied repair is verified by re-running doctor for that app.

Exit codes: doctor 0 = no failing checks, 1 = failing checks found,
2 = usage error. repair --check/--dry-run 0 = plan produced.
"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import sys


def _finding(checks, check_id, scope, status, detail, app=None, repair=None):
    checks.append({'id': check_id, 'scope': scope, 'status': status,
                   'detail': detail, 'app': app, 'repair': repair})


def _guided(text):
    return {'kind': 'guided', 'action': None, 'instructions': text}


def _executable(action):
    return {'kind': 'executable', 'action': action, 'instructions': ''}


def _registry_checks(checks):
    import manager
    for label, path in (('container', manager.container_registry_path()),
                        ('launch-monitor', manager.launch_registry_path())):
        path = Path(path)
        if not path.exists():
            _finding(checks, f'registry-{label}-readable', 'system', 'pass',
                     f'No {label} registry yet (nothing installed that way).')
            continue
        try:
            json.loads(path.read_text())
            _finding(checks, f'registry-{label}-readable', 'system', 'pass',
                     f'{label} registry is readable JSON.')
        except (OSError, ValueError) as error:
            _finding(checks, f'registry-{label}-readable', 'system', 'fail',
                     f'{label} registry is unreadable ({error.__class__.__name__}).',
                     repair=_guided('Preserve the file, then restore it from a backup '
                                    'or reinstall affected applications. Nothing was changed.'))


def _duplicate_installation_check(checks, run=None, roots=None):
    """Duplicate/legacy installation detection (v2.0.1 M1).

    Read-only. Migration stays explicit: `appinstall migrate-duplicates`
    (plan) and `--migrate --yes` (apply) in installation_audit.py.
    """
    import installation_audit
    try:
        if roots is not None:
            report = installation_audit.detect(run=run, **roots)
        else:
            report = installation_audit.detect(run=run)
    except Exception as error:
        _finding(checks, 'duplicate-installation', 'system', 'unknown',
                 f'Duplicate-installation audit unavailable: {error.__class__.__name__}.')
        return
    if report['healthy']:
        _finding(checks, 'duplicate-installation', 'system', 'pass',
                 'No duplicate AppInstall installations detected.')
        return
    details = '; '.join(f"{c['kind']}: {c['detail']}" for c in report['conflicts'])
    _finding(checks, 'duplicate-installation', 'system', 'fail',
             details,
             repair=_guided('Run `appinstall migrate-duplicates` to review the plan and '
                            '`appinstall migrate-duplicates --migrate --yes` to apply the '
                            'ownership-verified cleanup (backups are kept for rollback). '
                            'Trust state, containers and user data are never touched.'))


def _journal_checks(checks):
    import recovery
    report = recovery.journal_report()
    for entry in report['journals']:
        status = 'fail' if entry['status'] in ('corrupt', 'quarantined') else 'warn'
        _finding(checks, f"journal-{entry['kind']}", 'system', status,
                 f"{entry['kind']} journal: {entry['status']}. {entry['detail']}",
                 repair=_guided('Recovery runs automatically in the owning subsystem on its '
                                'next operation; quarantined evidence must be reviewed manually. '
                                'AppInstall will not delete it.'))


def _pending_upgrade_check(checks):
    """U-F4: surface an interrupted DEB/RPM package upgrade.

    A pending-upgrade marker is left behind only when an upgrade was started
    but never verified (a kill/power loss); a clean failure is already recorded
    as needs-repair on the registry record. Read-only detection with guidance.
    """
    try:
        import repository_upgrades
        pending = repository_upgrades.pending_upgrade()
    except Exception as error:
        _finding(checks, 'pending-upgrade', 'system', 'unknown',
                 f'Pending-upgrade check unavailable: {error.__class__.__name__}.')
        return
    if not pending:
        _finding(checks, 'pending-upgrade', 'system', 'pass',
                 'No interrupted package upgrade is pending.')
        return
    key = pending.get('key') or 'an application'
    target = pending.get('target_version') or 'a newer version'
    _finding(checks, 'pending-upgrade', 'system', 'fail',
             f'Package upgrade of {key} to {target} was started but never verified '
             '(interrupted). The record may need repair.',
             repair=_guided('Re-run the update for this application from the Updates tab to '
                            'complete or re-verify it, or mark it for repair. AppInstall will '
                            'not guess the package-manager state; the container and your data '
                            'are untouched.'))


def _installed_appinstall_version():
    """Best-effort installed AppInstall version ('' when none is detectable)."""
    home = Path.home()
    launcher = home / '.local/bin/abood-appinstall'
    if launcher.is_file() and not launcher.is_symlink():
        try:
            import portable_update
            return portable_update.installed_version(launcher)
        except Exception:
            pass
    native = Path('/usr/lib/abood-appinstall/appinstall')
    if native.is_file() and not native.is_symlink():
        match = re.search(rb'(?m)^VERSION="([0-9]+\.[0-9]+\.[0-9]+)"$',
                          native.read_bytes()[:131072])
        if match:
            return match.group(1).decode()
    return ''


def _trust_state_checks(checks):
    """U-F3: detect the trust-floor / installed-version mismatch (the trap state)
    that previously only surfaced as a failed update check, and point at the
    re-anchor remediation instead of the dead-end recover-trust path. Read-only.
    """
    import release_manifest
    try:
        floor = release_manifest.read_trust_state()
    except release_manifest.TrustStateError:
        _finding(checks, 'trust-floor', 'system', 'pass',
                 'No trust floor is established for this user (fresh or legacy install).')
        return
    except Exception as error:
        _finding(checks, 'trust-floor', 'system', 'unknown',
                 f'Trust floor could not be read ({error.__class__.__name__}).')
        return
    floor_release = floor.get('release') or ''
    installed = _installed_appinstall_version()
    if not installed:
        _finding(checks, 'trust-floor', 'system', 'pass',
                 'Trust floor present; no AppInstall installation was detected to compare against.')
        return
    if floor_release and floor_release != installed:
        _finding(checks, 'trust-floor', 'system', 'fail',
                 f'The trust floor is anchored to {floor_release} but AppInstall {installed} '
                 'is installed; signed updates are blocked until trust is re-anchored.',
                 repair=_guided('Re-anchor trust to the installed version\'s official signed '
                                'release — this re-verifies the release and advances the floor '
                                'without reinstalling. Both installers use --reanchor-trust '
                                '(the portable updater also accepts the --re-anchor-trust alias); '
                                'native runs it via install.sh. If a signed update is pending '
                                'recovery, run --recover-trust first.'))
    else:
        _finding(checks, 'trust-floor', 'system', 'pass',
                 f'Trust floor is consistent with the installed AppInstall version ({installed}).')


def _environment_checks(checks, inventory):
    import staging
    data_root = Path(os.environ.get('XDG_DATA_HOME', Path.home() / '.local/share'))
    try:
        available = staging.free_bytes(data_root if data_root.exists() else Path.home())
    except OSError:
        available = None
    if available is not None and available < staging.MIN_FREE_BYTES:
        _finding(checks, 'storage-reserve', 'system', 'fail',
                 f'Only {available} bytes free; AppInstall keeps a '
                 f'{staging.MIN_FREE_BYTES}-byte reserve for safe staging.',
                 repair=_guided('Free disk space, then retry. AppInstall never deletes '
                                'containers, runtimes or user data automatically.'))
    else:
        _finding(checks, 'storage-reserve', 'system', 'pass',
                 'Free disk space is above the staging reserve.')

    container_apps = [a for a in inventory if a['format'] in ('deb', 'rpm')]
    if container_apps:
        missing = [tool for tool in ('podman', 'distrobox') if not shutil.which(tool)]
        if missing:
            _finding(checks, 'container-tools', 'system', 'fail',
                     f"Container tools missing: {', '.join(missing)}. "
                     'Containers were not started by this read-only check.',
                     repair=_guided('Install the missing tools with your distribution package '
                                    'manager, e.g. podman and distrobox.'))
        else:
            _finding(checks, 'container-tools', 'system', 'pass',
                     'podman and distrobox are available (presence only; not started).')

    if any(a['format'] == 'appimage' for a in inventory):
        try:
            import fuse_probe
            facts = fuse_probe.facts()
            if facts.get('device_exists'):
                _finding(checks, 'fuse-device', 'system', 'pass',
                         'A FUSE device is present (passive check; a launch verifies it).')
            else:
                _finding(checks, 'fuse-device', 'system', 'warn',
                         'No FUSE device detected; AppImages can still run extracted.',
                         repair=_guided('Install/repair FUSE support, or uninstall and '
                                        'reinstall the AppImage with extracted launch.'))
        except Exception as error:
            _finding(checks, 'fuse-device', 'system', 'unknown',
                     f'FUSE probe unavailable: {error}')


def _app_checks(checks, record):
    key = record['key']
    raw = record.get('raw') or {}
    problems = record.get('problems') or []
    host = os.uname().machine
    arch = record.get('architecture') or ''
    allowed = {'x86_64': {'amd64', 'x86_64'}, 'aarch64': {'arm64', 'aarch64'}}.get(host, set()) | {'all', 'noarch'}
    if arch and arch not in allowed:
        _finding(checks, 'architecture', 'app', 'fail',
                 f"Package architecture {arch} does not match this computer ({host}).",
                 app=key, repair=_guided('Install the build for this architecture instead.'))
    for problem in problems:
        if problem == 'launcher missing':
            payload_missing = any(p in problems for p in
                                  ('application file missing', 'manifest missing'))
            if payload_missing:
                repair = _guided('The application payload is also missing; reinstall it first. '
                                 'Regenerating a launcher alone would point at nothing.')
            elif record['format'] in ('deb', 'rpm'):
                repair = _guided('Container launcher repair re-exports through the container '
                                 'engine (which may resume a pending export or start the '
                                 'container); use Application Diagnostics so that is explicit.')
            elif raw.get('original_text') and record.get('desktop'):
                repair = _executable('repair-launcher')
            else:
                repair = _guided('Reinstall the application, or use Application Diagnostics '
                                 'to re-export its launcher.')
            _finding(checks, 'launcher', 'app', 'fail',
                     'The managed desktop launcher is missing.', app=key, repair=repair)
        elif problem == 'invalid icon':
            _finding(checks, 'icon', 'app', 'warn',
                     'The recorded icon file is malformed or oversized; a generic icon '
                     'is shown meanwhile.',
                     app=key, repair=_guided('Reinstall the application so a validated icon is '
                                             'published, or replace the icon file with a valid '
                                             'PNG, WebP, SVG or XPM image.'))
        elif problem in ('manifest missing', 'application file missing'):
            repair = ('Reinstall the application from its original package file. '
                      'User data was not touched.')
            if record.get('status') == 'missing' and record['format'] not in ('deb', 'rpm'):
                # Owner physical-test finding (v2.0.1): the payload was removed
                # outside AppInstall, so the stale record can be forgotten.
                repair += (' If the application was removed on purpose, use Forget Record '
                           'on the entry to remove the stale record; personal application '
                           'data is kept.')
            _finding(checks, 'application-files', 'app', 'fail',
                     f'Managed application file is missing ({problem}).', app=key,
                     repair=_guided(repair))
        elif problem == 'container not recorded':
            _finding(checks, 'container-record', 'app', 'fail',
                     'No container is recorded for this package.', app=key,
                     repair=_guided('Use Application Diagnostics to retry the container, or '
                                    'uninstall and reinstall. AppInstall will not create or '
                                    'delete containers automatically here.'))
        elif problem == 'container record not installed':
            _finding(checks, 'container-record', 'app', 'warn',
                     f"Container record status is {record.get('status')}.", app=key,
                     repair=_guided('Open Application Diagnostics for this app to resume or '
                                    'repair the container operation.'))
        else:
            _finding(checks, 'record-problem', 'app', 'warn', problem, app=key)
    if record.get('status') == 'needs-repair' and 'launcher missing' not in problems:
        _finding(checks, 'needs-repair', 'app', 'warn',
                 'Recorded status is needs-repair.', app=key,
                 repair=_guided('Open Application Diagnostics for this app for guided repair.'))
    if not problems and record.get('status') == 'installed':
        _finding(checks, 'installed', 'app', 'pass',
                 f"{record.get('name')} ({record['format']}) is registered with its launcher present.",
                 app=key)


def run_doctor(app_id=None, include_storage=False):
    """Read-only health report. Never starts containers or mutates state."""
    checks = []

    def section(label, fn):
        try:
            fn()
        except Exception as error:  # a broken section degrades to a finding, never a crash
            _finding(checks, label, 'system', 'unknown',
                     f'{label} check unavailable: {error.__class__.__name__}.')

    section('registry', lambda: _registry_checks(checks))
    section('journals', lambda: _journal_checks(checks))
    section('trust-floor', lambda: _trust_state_checks(checks))
    section('pending-upgrade', lambda: _pending_upgrade_check(checks))
    section('duplicate-installation', lambda: _duplicate_installation_check(checks))
    inventory = []
    try:
        import manager
        inventory = manager.load_inventory()
    except Exception as error:
        _finding(checks, 'inventory', 'system', 'fail',
                 f'Inventory could not be built: {error.__class__.__name__}.')
    if app_id:
        matched = [a for a in inventory
                   if a['key'] == app_id or a.get('component_id') == app_id]
        if not matched:
            _finding(checks, 'app-found', 'app', 'fail',
                     f'No managed application matches {app_id!r}.', app=app_id)
        inventory = matched
    section('environment', lambda: _environment_checks(checks, inventory))
    for record in inventory:
        section('app-checks', lambda record=record: _app_checks(checks, record))
    summary = {'pass': 0, 'warn': 0, 'fail': 0, 'unknown': 0}
    for check in checks:
        summary[check['status']] = summary.get(check['status'], 0) + 1
    report = {'schema': 1, 'scope': app_id or 'all', 'apps_checked': len(inventory),
              'checks': checks, 'summary': summary, 'healthy': summary['fail'] == 0 and summary['unknown'] == 0}
    if include_storage:
        import staging as _staging
        report['storage'] = _staging.usage_report()
    return report


def repair_plan(report):
    """Executable/guided repairs implied by a doctor report (no mutation)."""
    plan = []
    for check in report['checks']:
        repair = check.get('repair')
        if repair and check['app']:
            plan.append({'app': check['app'], 'check': check['id'],
                         'kind': repair['kind'], 'action': repair.get('action'),
                         'instructions': repair.get('instructions', '')})
    return plan


def apply_repairs(report):
    """Execute executable repairs only, then verify each app with doctor.

    Guided findings are reported, never auto-executed. Returns per-repair
    results; a repair counts as done only when the follow-up doctor check
    for that app no longer fails on the same finding.
    """
    import diagnostics_core
    results = []
    for item in repair_plan(report):
        if item['kind'] != 'executable':
            results.append({**item, 'status': 'guided-not-applied'})
            continue
        try:
            if item['action'] == 'repair-launcher':
                diagnostics_core.repair_launcher(item['app'])
            else:
                results.append({**item, 'status': 'unknown-action'})
                continue
        except Exception as error:
            results.append({**item, 'status': 'failed', 'detail': str(error)[:240]})
            continue
        follow = run_doctor(item['app'])
        still_failing = any(c['app'] == item['app'] and c['status'] == 'fail'
                            for c in follow['checks'])
        results.append({**item, 'status': 'failed' if still_failing else 'repaired'})
    return results


def _print_human(report, plan=None):
    for check in report['checks']:
        scope = f" [{check['app']}]" if check['app'] else ''
        print(f"{check['status'].upper():7} {check['id']}{scope}: {check['detail']}")
    if report.get('storage'):
        print('\nStorage:')
        for label, area in report['storage']['areas'].items():
            print(f"  {label}: {area['bytes']} bytes ({area['files']} files)")
        for candidate in report['storage']['cleanup_candidates']:
            print(f"  cleanup candidate (not deleted): {candidate['path']} ({candidate['bytes']} bytes)")
    summary = report['summary']
    print(f"\n{summary['pass']} pass, {summary['warn']} warn, "
          f"{summary['fail']} fail, {summary['unknown']} unknown "
          f"({report['apps_checked']} app(s) checked)")
    if plan is not None:
        print('\nRepair plan:')
        if not plan:
            print('  (no repairs identified)')
        for item in plan:
            print(f"  - {item['app']}: {item['kind']} {item['action'] or ''} "
                  f"{item['instructions']}".strip())


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    mode = 'doctor'
    if argv and argv[0] in ('doctor', 'repair'):
        mode, argv = argv[0], argv[1:]
    parser = argparse.ArgumentParser(prog=f'appinstall {mode}')
    parser.add_argument('--json', action='store_true')
    parser.add_argument('--storage', action='store_true', help='include storage usage report')
    parser.add_argument('--app')
    parser.add_argument('--check', action='store_true', help='repair: report findings (default)')
    parser.add_argument('--dry-run', action='store_true', help='repair: print plan, change nothing')
    parser.add_argument('--apply', action='store_true', help='repair: execute executable repairs')
    parser.add_argument('--yes', action='store_true', help='required with --apply')
    args = parser.parse_args(argv)
    if mode == 'repair' and args.apply and not args.yes:
        print('repair --apply requires explicit --yes', file=sys.stderr)
        return 2
    report = run_doctor(args.app, include_storage=args.storage)
    if mode == 'doctor':
        if args.json:
            print(json.dumps(report, indent=2))
        else:
            _print_human(report)
        return 0 if report['healthy'] else 1
    plan = repair_plan(report)
    if args.apply:
        results = apply_repairs(report)
        payload = {'plan': plan, 'results': results}
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            _print_human(report, plan)
            for result in results:
                print(f"  {result['app']}: {result['status']}")
        return 0 if all(r['status'] == 'repaired' for r in results) else 1
    if args.json:
        print(json.dumps({'report': report, 'plan': plan}, indent=2))
    else:
        _print_human(report, plan)
        print('\nDry run: nothing was changed. Re-run with --apply --yes to execute '
              'executable repairs.' if not args.check else
              '\nCheck only: nothing was changed.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
