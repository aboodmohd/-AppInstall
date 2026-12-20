"""M0/M1: duplicate-installation detection and safe migration.

Every fixture is a disposable tree; the package-manager queries are
injected, so nothing here touches the host installation.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import installation_audit as audit

DESKTOP_BODY = ('[Desktop Entry]\nType=Application\nName=AppInstall\n'
                'Exec={exec} %F\nIcon=io.github.aboodmohd.AppInstall\n')


class FakeRun:
    """Injected subprocess runner: answers package queries from a dict."""

    def __init__(self, answers):
        self.answers = answers
        self.calls = []

    def __call__(self, command, **kwargs):
        self.calls.append(list(command))
        for prefix, output in self.answers.items():
            if command[:2] == list(prefix.split())[:2] or command[0] == prefix.split()[0]:
                if output is None:
                    return subprocess.CompletedProcess(command, 1, '', 'not found')
                return subprocess.CompletedProcess(command, 0, output, '')
        return subprocess.CompletedProcess(command, 1, '', 'unexpected')


class Fixture:
    def __init__(self, case):
        self.case = Path(case)
        self.home = self.case / 'home'
        self.data = self.home / '.local/share'
        self.state = self.home / '.local/state'
        self.system_apps = self.case / 'usr-share-applications'
        for path in (self.home / '.local/bin', self.data / 'applications',
                     self.state, self.system_apps):
            path.mkdir(parents=True, exist_ok=True)

    def write_launcher(self, version):
        launcher = self.home / '.local/bin' / 'abood-appinstall'
        launcher.write_text('#!/bin/sh\nVERSION="%s"\nexec python3 /opt/x "$@"\n' % version)
        launcher.chmod(0o755)
        return launcher

    def write_desktop(self, path, exec_target):
        path.write_text(DESKTOP_BODY.format(exec=exec_target))
        return path

    def write_deployment(self, owned):
        deployment = self.data / 'appinstall' / 'deployment.json'
        deployment.parent.mkdir(parents=True, exist_ok=True)
        deployment.write_text(json.dumps(
            {'format': 2, 'files': {str(p): 'a' * 64 for p in owned}}))
        return deployment

    def detect(self, run):
        return audit.detect(run=run, home=self.home, data_home=self.data,
                            config_home=self.home / '.config', state_home=self.state,
                            system_app_dirs=[str(self.system_apps)])


class DuplicateDetectionTests(unittest.TestCase):
    def setUp(self):
        self.case = tempfile.TemporaryDirectory(prefix='appinstall-dup-')
        self.addCleanup(self.case.cleanup)
        self.fx = Fixture(self.case.name)

    def test_native_plus_source_is_detected(self):
        self.fx.write_launcher('1.10.3')
        user_desktop = self.fx.write_desktop(
            self.fx.data / 'applications' / 'io.github.aboodmohd.AppInstall.desktop',
            str(self.fx.home / '.local/bin/abood-appinstall'))
        self.fx.write_deployment([user_desktop])
        system_desktop = self.fx.write_desktop(
            self.fx.system_apps / 'io.github.aboodmohd.AppInstall.desktop',
            '/usr/bin/abood-appinstall')
        run = FakeRun({'pacman -Q abood-appinstall': 'abood-appinstall 2.0.0-1'})
        report = self.fx.detect(run)
        kinds = {c['kind'] for c in report['conflicts']}
        self.assertIn('duplicate-installation', kinds)
        self.assertIn('shadowed-desktop-entry', kinds)
        self.assertFalse(report['healthy'])
        self.assertEqual(report['native'][0]['version'], '2.0.0')
        self.assertEqual(report['source']['version'], '1.10.3')

    def test_stale_exec_target_is_detected(self):
        self.fx.write_launcher('1.10.3')
        launcher = self.fx.home / '.local/bin' / 'abood-appinstall'
        self.fx.write_desktop(
            self.fx.data / 'applications' / 'io.github.aboodmohd.AppInstall.desktop',
            str(launcher))
        launcher.unlink()  # uninstall removed the binary but not the entry
        run = FakeRun({'pacman -Q abood-appinstall': None})
        report = self.fx.detect(run)
        kinds = {c['kind'] for c in report['conflicts']}
        self.assertIn('stale-exec', kinds)

    def test_legacy_uninstaller_is_detected(self):
        legacy = self.fx.home / '.local/bin' / 'appinstall-uninstall'
        legacy.write_text('#!/bin/sh\nrm -rf old\n')
        run = FakeRun({'pacman -Q abood-appinstall': None})
        report = self.fx.detect(run)
        kinds = {c['kind'] for c in report['conflicts']}
        self.assertIn('legacy-uninstaller', kinds)

    def test_clean_install_is_healthy(self):
        self.fx.write_launcher('2.0.0')
        desktop = self.fx.write_desktop(
            self.fx.data / 'applications' / 'io.github.aboodmohd.AppInstall.desktop',
            str(self.fx.home / '.local/bin/abood-appinstall'))
        self.fx.write_deployment([desktop])
        run = FakeRun({'pacman -Q abood-appinstall': None})
        report = self.fx.detect(run)
        self.assertTrue(report['healthy'], report['conflicts'])

    def test_repeated_source_install_does_not_duplicate_entries(self):
        # Re-running the source install overwrites the same paths; the
        # audit must still see exactly one user-scope entry.
        self.fx.write_launcher('2.0.0')
        for _ in range(3):
            desktop = self.fx.write_desktop(
                self.fx.data / 'applications' / 'io.github.aboodmohd.AppInstall.desktop',
                str(self.fx.home / '.local/bin/abood-appinstall'))
            self.fx.write_deployment([desktop])
        run = FakeRun({'pacman -Q abood-appinstall': None})
        report = self.fx.detect(run)
        user_entries = [e for e in report['entries'] if e['scope'] == 'user'
                        and Path(e['path']).name == 'io.github.aboodmohd.AppInstall.desktop']
        self.assertEqual(len(user_entries), 1)


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.case = tempfile.TemporaryDirectory(prefix='appinstall-dup-mig-')
        self.addCleanup(self.case.cleanup)
        self.fx = Fixture(self.case.name)
        self.run = FakeRun({'pacman -Q abood-appinstall': 'abood-appinstall 2.0.0-1'})

    def test_newer_native_retires_ownership_verified_user_copies(self):
        self.fx.write_launcher('1.10.3')
        user_desktop = self.fx.write_desktop(
            self.fx.data / 'applications' / 'io.github.aboodmohd.AppInstall.desktop',
            str(self.fx.home / '.local/bin/abood-appinstall'))
        self.fx.write_deployment([user_desktop])
        trust = self.fx.state / 'appinstall' / 'trust-state.json'
        trust.parent.mkdir(parents=True, exist_ok=True)
        trust.write_text('{"sequence": 101}')
        report = self.fx.detect(self.run)
        plan = audit.migration_plan(report, home=self.fx.home, data_home=self.fx.data)
        actions = {s['action'] for s in plan}
        self.assertIn('remove-user-desktop-entry', actions)
        self.assertIn('remove-source-launcher', actions)
        results = audit.apply_migration(report, plan, run=self.run,
                                        state_home=self.fx.state)
        statuses = {r['action']: r['status'] for r in results}
        self.assertEqual(statuses['remove-user-desktop-entry'], 'removed')
        self.assertEqual(statuses['remove-source-launcher'], 'removed')
        self.assertFalse(user_desktop.exists())
        self.assertFalse((self.fx.home / '.local/bin/abood-appinstall').exists())
        # Trust state survives untouched.
        self.assertEqual(json.loads(trust.read_text())['sequence'], 101)
        # Backups exist for rollback.
        backups = list((self.fx.state / 'duplicate-migration-backup').rglob('*'))
        self.assertTrue(any(p.is_file() for p in backups))

    def test_modified_user_entry_is_never_removed(self):
        self.fx.write_launcher('1.10.3')
        user_desktop = self.fx.write_desktop(
            self.fx.data / 'applications' / 'io.github.aboodmohd.AppInstall.desktop',
            str(self.fx.home / '.local/bin/abood-appinstall'))
        # No deployment record: the entry is foreign/modified.
        report = self.fx.detect(self.run)
        plan = audit.migration_plan(report, home=self.fx.home, data_home=self.fx.data)
        entry_steps = [s for s in plan if 'desktop-entry' in s['action']]
        self.assertTrue(all(not s['verified'] for s in entry_steps))
        results = audit.apply_migration(report, plan, run=self.run,
                                        state_home=self.fx.state)
        self.assertTrue(user_desktop.exists())

    def test_newer_source_is_guided_not_auto_removed(self):
        self.fx.write_launcher('9.9.9')
        desktop = self.fx.write_desktop(
            self.fx.data / 'applications' / 'io.github.aboodmohd.AppInstall.desktop',
            str(self.fx.home / '.local/bin/abood-appinstall'))
        self.fx.write_deployment([desktop])
        run = FakeRun({'pacman -Q abood-appinstall': 'abood-appinstall 2.0.0-1'})
        report = self.fx.detect(run)
        plan = audit.migration_plan(report, home=self.fx.home, data_home=self.fx.data)
        self.assertEqual(len(plan), 1)
        self.assertEqual(plan[0]['action'], 'keep-source-remove-native-guided')
        self.assertFalse(plan[0]['verified'])
        results = audit.apply_migration(report, plan, run=run, state_home=self.fx.state)
        self.assertEqual(results[0]['status'], 'guided')
        self.assertTrue((self.fx.home / '.local/bin/abood-appinstall').exists())

    def test_stale_entry_without_source_is_removed(self):
        launcher = self.fx.home / '.local/bin' / 'abood-appinstall'
        self.fx.write_launcher('1.10.3')
        desktop = self.fx.write_desktop(
            self.fx.data / 'applications' / 'io.github.aboodmohd.AppInstall.desktop',
            str(launcher))
        launcher.unlink()
        run = FakeRun({'pacman -Q abood-appinstall': None})
        report = self.fx.detect(run)
        plan = audit.migration_plan(report, home=self.fx.home, data_home=self.fx.data)
        actions = {s['action'] for s in plan}
        self.assertIn('remove-stale-desktop-entry', actions)
        results = audit.apply_migration(report, plan, run=self.run,
                                        state_home=self.fx.state)
        self.assertFalse(desktop.exists())

    def test_doctor_reports_duplicate_installation(self):
        import doctor
        self.fx.write_launcher('1.10.3')
        desktop = self.fx.write_desktop(
            self.fx.data / 'applications' / 'io.github.aboodmohd.AppInstall.desktop',
            str(self.fx.home / '.local/bin/abood-appinstall'))
        self.fx.write_deployment([desktop])
        run = FakeRun({'pacman -Q abood-appinstall': 'abood-appinstall 2.0.0-1'})
        checks = []
        doctor._duplicate_installation_check(
            checks, run=run,
            roots={'home': self.fx.home, 'data_home': self.fx.data,
                   'state_home': self.fx.state,
                   'system_app_dirs': [str(self.fx.system_apps)]})
        statuses = [c for c in checks if c['id'] == 'duplicate-installation']
        self.assertTrue(statuses)
        self.assertEqual(statuses[0]['status'], 'fail')
        self.assertIn('migrate-duplicates', statuses[0]['repair']['instructions'])

    def test_doctor_clean_install_passes(self):
        import doctor
        self.fx.write_launcher('2.0.0')
        desktop = self.fx.write_desktop(
            self.fx.data / 'applications' / 'io.github.aboodmohd.AppInstall.desktop',
            str(self.fx.home / '.local/bin/abood-appinstall'))
        self.fx.write_deployment([desktop])
        run = FakeRun({'pacman -Q abood-appinstall': None})
        checks = []
        doctor._duplicate_installation_check(
            checks, run=run,
            roots={'home': self.fx.home, 'data_home': self.fx.data,
                   'state_home': self.fx.state,
                   'system_app_dirs': [str(self.fx.system_apps)]})
        statuses = [c for c in checks if c['id'] == 'duplicate-installation']
        self.assertEqual(statuses[0]['status'], 'pass')


if __name__ == '__main__':
    unittest.main()
