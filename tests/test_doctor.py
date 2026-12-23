"""Doctor/repair (M5): read-only findings, plan-first repair, verified fix."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import doctor
import manager


ORIGINAL = ('[Desktop Entry]\nType=Application\nName=Broken App\n'
            'Exec=/bin/true\nIcon=broken\nTerminal=false\n')


class DoctorFixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='appinstall-doctor-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.data = self.root / 'data'
        self.state = self.root / 'state'
        self.runtime = self.root / 'runtime'
        for path in (self.data, self.state, self.runtime):
            path.mkdir(parents=True, exist_ok=True)
        self.env = patch.dict(os.environ, {
            'XDG_DATA_HOME': str(self.data),
            'XDG_STATE_HOME': str(self.state),
            'XDG_CONFIG_HOME': str(self.root / 'config'),
            'APPINSTALL_APP_RUNTIME': str(self.runtime),
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        manager._registry_cache.clear()
        manager._inventory_cache.clear()
        self.addCleanup(manager._registry_cache.clear)
        self.addCleanup(manager._inventory_cache.clear)

    def write_launchers(self, records):
        path = manager.launch_registry_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(records))

    def broken_record(self):
        desktop = self.data / 'applications' / 'appinstall-broken.desktop'
        return {
            'key': 'appimage:broken',
            'name': 'Broken App',
            'format': 'appimage',
            'desktop': str(desktop),  # file intentionally missing
            'original_text': ORIGINAL,
            'command': '/bin/true',
            'cwd': '',
            'icon': '',
            'terminal': False,
            'actions': {},
            'desktop_hash': hashlib.sha256(ORIGINAL.encode()).hexdigest(),
            'target': '',
        }


class DoctorTests(DoctorFixture):
    def test_missing_launcher_finding_has_executable_repair_and_apply_fixes_it(self):
        self.write_launchers({'appimage:broken': self.broken_record()})
        report = doctor.run_doctor('appimage:broken')
        launcher = [c for c in report['checks'] if c['id'] == 'launcher']
        self.assertEqual(len(launcher), 1)
        self.assertEqual(launcher[0]['status'], 'fail')
        self.assertEqual(launcher[0]['repair']['kind'], 'executable')
        self.assertFalse(report['healthy'])

        plan = doctor.repair_plan(report)
        self.assertEqual(plan[0]['action'], 'repair-launcher')

        results = doctor.apply_repairs(report)
        self.assertEqual(results[0]['status'], 'repaired')
        follow = doctor.run_doctor('appimage:broken')
        self.assertFalse([c for c in follow['checks']
                          if c['id'] == 'launcher' and c['status'] == 'fail'])
        desktop = Path(self.broken_record()['desktop'])
        self.assertTrue(desktop.is_file())

    def test_dry_run_changes_nothing(self):
        self.write_launchers({'appimage:broken': self.broken_record()})
        report = doctor.run_doctor('appimage:broken')
        self.assertTrue(doctor.repair_plan(report))
        self.assertFalse(Path(self.broken_record()['desktop']).exists())

    def test_unknown_app_and_corrupt_registry_are_reported_not_raised(self):
        report = doctor.run_doctor('appimage:nope')
        self.assertTrue(any(c['id'] == 'app-found' and c['status'] == 'fail'
                            for c in report['checks']))
        path = manager.launch_registry_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{broken json')
        report = doctor.run_doctor()
        self.assertTrue(any(c['id'] == 'registry-launch-monitor-readable'
                            and c['status'] == 'fail' for c in report['checks']))

    def test_clean_app_passes(self):
        desktop = self.data / 'applications' / 'appinstall-fine.desktop'
        desktop.parent.mkdir(parents=True, exist_ok=True)
        desktop.write_text(ORIGINAL)
        record = self.broken_record()
        record.update({'key': 'appimage:fine', 'name': 'Fine App',
                       'desktop': str(desktop),
                       'desktop_hash': hashlib.sha256(ORIGINAL.encode()).hexdigest()})
        self.write_launchers({'appimage:fine': record})
        report = doctor.run_doctor('appimage:fine')
        self.assertTrue(report['healthy'], report)
        self.assertTrue(any(c['id'] == 'installed' and c['status'] == 'pass'
                            for c in report['checks']))

    # --- U-F3 regression: the trust-floor trap state is detected ---

    def _install_portable_launcher(self, version):
        home = self.root / 'home'
        (home / '.local/bin').mkdir(parents=True, exist_ok=True)
        launcher = home / '.local/bin/abood-appinstall'
        launcher.write_bytes(('#!/bin/sh\nVERSION="' + version + '"\n').encode())
        launcher.chmod(0o755)
        return home

    def _write_floor(self, sequence, release):
        state_dir = self.state / 'appinstall'
        state_dir.mkdir(parents=True, exist_ok=True)
        (state_dir / 'trust-state.json').write_text(json.dumps(
            {'schema': 1, 'sequence': sequence, 'manifest_sha256': 'a' * 64,
             'release': release}))

    def test_trust_floor_mismatch_is_flagged_with_reanchor_remediation(self):
        home = self._install_portable_launcher('2.0.1')
        self._write_floor(101, '2.0.0')  # floor lags the installed release
        with patch.dict(os.environ, {'HOME': str(home)}):
            report = doctor.run_doctor()
        trust = next(c for c in report['checks'] if c['id'] == 'trust-floor')
        self.assertEqual(trust['status'], 'fail')
        self.assertIn('re-anchor', json.dumps(trust['repair']).lower())
        self.assertFalse(report['healthy'])

    def test_consistent_trust_floor_passes(self):
        home = self._install_portable_launcher('2.0.1')
        self._write_floor(102, '2.0.1')  # floor matches the installed release
        with patch.dict(os.environ, {'HOME': str(home)}):
            report = doctor.run_doctor()
        trust = next(c for c in report['checks'] if c['id'] == 'trust-floor')
        self.assertEqual(trust['status'], 'pass')

    def test_pending_upgrade_is_detected(self):
        # U-F4: an interrupted package-upgrade marker is surfaced by doctor.
        import repository_upgrades
        path = repository_upgrades.pending_upgrade_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({'schema': 1, 'key': 'deb:example',
                                    'container': 'debian-apps', 'kind': 'deb',
                                    'target_version': '2.0'}))
        report = doctor.run_doctor()
        finding = next(c for c in report['checks'] if c['id'] == 'pending-upgrade')
        self.assertEqual(finding['status'], 'fail')
        self.assertFalse(report['healthy'])

    def test_no_pending_upgrade_passes(self):
        report = doctor.run_doctor()
        finding = next(c for c in report['checks'] if c['id'] == 'pending-upgrade')
        self.assertEqual(finding['status'], 'pass')


class DoctorCliTests(DoctorFixture):
    def run_cli(self, *args):
        env = dict(os.environ)
        return subprocess.run([sys.executable, str(ROOT / 'doctor.py'), *args],
                              capture_output=True, text=True, timeout=120, env=env)

    def test_cli_json_exit_codes_and_dry_run(self):
        self.write_launchers({'appimage:broken': self.broken_record()})
        bad = self.run_cli('doctor', '--json', '--app', 'appimage:broken')
        self.assertEqual(bad.returncode, 1, bad.stderr)
        payload = json.loads(bad.stdout)
        self.assertEqual(payload['schema'], 1)
        self.assertFalse(payload['healthy'])

        dry = self.run_cli('repair', '--dry-run', '--app', 'appimage:broken')
        self.assertEqual(dry.returncode, 0, dry.stderr)
        self.assertIn('repair-launcher', dry.stdout)
        self.assertFalse(Path(self.broken_record()['desktop']).exists())

        applied = self.run_cli('repair', '--apply', '--yes', '--app', 'appimage:broken')
        self.assertEqual(applied.returncode, 0, applied.stderr + applied.stdout)
        self.assertTrue(Path(self.broken_record()['desktop']).is_file())

        refused = self.run_cli('repair', '--apply', '--app', 'appimage:broken')
        self.assertEqual(refused.returncode, 2)


if __name__ == '__main__':
    unittest.main()
