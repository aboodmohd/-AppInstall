"""Regression tests for safely forgetting confirmed stale managed records.

Owner physical-test finding (v2.0.1): Flatpaks uninstalled outside
AppInstall (e.g. via `flatpak uninstall` or a software center) remain
registered forever, because records are only cleared by a successful
AppInstall uninstall — and uninstalling an absent Flatpak fails, so the
record is stuck. The fix is an explicit, record-only forget path that:

- refuses unless the absence is confirmed (Flatpak inventory says the
  app is gone; every recorded payload path is gone);
- never touches personal application data (~/.var/app, XDG dirs, …);
- never runs automatically;
- refuses container (deb/rpm) records, whose status is indeterminate
  without engine inspection.
"""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import diagnostics_core
import launch_monitor


class ForgetRecordTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        env = patch.dict(os.environ, {
            'HOME': str(self.root),
            'XDG_DATA_HOME': str(self.root / 'data'),
            'XDG_STATE_HOME': str(self.root / 'state'),
        })
        env.start()
        self.addCleanup(env.stop)

    def _register(self, key, fmt, **extra):
        desktop = self.root / (key.replace(':', '_') + '.desktop')
        desktop.write_text('[Desktop Entry]\nType=Application\nName=test\n')
        spec = dict(key=key, name='Test App', format=fmt, desktop=str(desktop),
                    desktop_hash=hashlib.sha256(desktop.read_bytes()).hexdigest(),
                    command='true')
        spec.update(extra)
        launch_monitor.update_registry(key, spec)
        return spec

    # ── Flatpak ────────────────────────────────────────────────────────────

    def test_forget_confirmed_absent_flatpak_is_record_only(self):
        key = 'flatpak:org.example.Gone'
        spec = self._register(key, 'flatpak', appid='org.example.Gone')
        # Personal application data that must survive untouched.
        personal = self.root / '.var/app/org.example.Gone'
        personal.mkdir(parents=True)
        (personal / 'profile').write_text('my settings')

        with patch('manager._flatpak_installed', return_value=False):
            message = diagnostics_core.forget_record(key)

        self.assertIn('record', message.lower())
        self.assertNotIn(key, launch_monitor.registry())
        self.assertFalse(Path(spec['desktop']).exists())
        # Personal data kept.
        self.assertEqual((personal / 'profile').read_text(), 'my settings')

    def test_forget_refuses_indeterminate_flatpak(self):
        key = 'flatpak:org.example.Maybe'
        spec = self._register(key, 'flatpak', appid='org.example.Maybe')
        with patch('manager._flatpak_installed', return_value=None):
            with self.assertRaises(RuntimeError):
                diagnostics_core.forget_record(key)
        self.assertIn(key, launch_monitor.registry())
        self.assertTrue(Path(spec['desktop']).is_file())

    def test_forget_refuses_present_flatpak(self):
        key = 'flatpak:org.example.Here'
        self._register(key, 'flatpak', appid='org.example.Here')
        with patch('manager._flatpak_installed', return_value=True):
            with self.assertRaises(RuntimeError):
                diagnostics_core.forget_record(key)
        self.assertIn(key, launch_monitor.registry())

    # ── AppImage ───────────────────────────────────────────────────────────

    def test_forget_appimage_confirmed_absent(self):
        key = 'appimage:deadbeef'
        generation = self.root / 'Applications' / '.appinstall-gone'
        generation.mkdir(parents=True)
        manifest = self.root / 'data/appinstall/deadbeef.json'
        manifest.parent.mkdir(parents=True)
        manifest.write_text(json.dumps({'target': str(generation / 'app.AppImage'),
                                        'generation': str(generation)}))
        self._register(key, 'appimage', manifest=str(manifest),
                       runtime={'target': str(generation / 'app.AppImage'),
                                'generation': str(generation)})
        message = diagnostics_core.forget_record(key)
        self.assertIn('record', message.lower())
        self.assertNotIn(key, launch_monitor.registry())
        self.assertFalse(manifest.exists())
        # The generation directory is not AppInstall's to delete here.
        self.assertTrue(generation.is_dir())

    def test_forget_refuses_appimage_while_payload_exists(self):
        key = 'appimage:cafe'
        generation = self.root / 'Applications' / '.appinstall-live'
        generation.mkdir(parents=True)
        target = generation / 'app.AppImage'
        target.write_bytes(b'payload')
        manifest = self.root / 'data/appinstall/cafe.json'
        manifest.parent.mkdir(parents=True)
        manifest.write_text(json.dumps({'target': str(target),
                                        'generation': str(generation)}))
        self._register(key, 'appimage', manifest=str(manifest),
                       runtime={'target': str(target), 'generation': str(generation)})
        with self.assertRaises(RuntimeError):
            diagnostics_core.forget_record(key)
        self.assertIn(key, launch_monitor.registry())
        self.assertTrue(manifest.is_file())

    def test_forget_refuses_appimage_without_any_payload_record(self):
        key = 'appimage:norecord'
        self._register(key, 'appimage')
        with self.assertRaises(RuntimeError):
            diagnostics_core.forget_record(key)
        self.assertIn(key, launch_monitor.registry())

    def test_forget_portable_archive_confirmed_absent(self):
        key = 'portable-archive:demo'
        generation = self.root / 'data/appinstall/portable-apps/.appinstall-demo'
        generation.mkdir(parents=True)
        target = generation / 'demo'
        target.write_text('#!/bin/sh\n')
        self._register(key, 'portable-archive', target=str(target),
                       generation=str(generation))
        target.unlink()
        generation.rmdir()
        message = diagnostics_core.forget_record(key)
        self.assertIn('record', message.lower())
        self.assertNotIn(key, launch_monitor.registry())

    def test_forget_refuses_portable_while_generation_exists(self):
        key = 'portable-archive:demo2'
        generation = self.root / 'data/appinstall/portable-apps/.appinstall-demo2'
        generation.mkdir(parents=True)
        (generation / 'app').write_text('payload')
        self._register(key, 'portable-archive', target=str(generation / 'gone'),
                       generation=str(generation))
        with self.assertRaises(RuntimeError):
            diagnostics_core.forget_record(key)
        self.assertIn(key, launch_monitor.registry())

    # ── Container formats and edited launchers ─────────────────────────────

    def test_forget_refuses_container_formats(self):
        for fmt in ('deb', 'rpm'):
            with self.subTest(fmt=fmt):
                key = fmt + ':example'
                self._register(key, fmt, status='installed')
                with self.assertRaises(RuntimeError):
                    diagnostics_core.forget_record(key)
                self.assertIn(key, launch_monitor.registry())

    def test_forget_refuses_edited_launcher_and_changes_nothing(self):
        key = 'flatpak:org.example.Edited'
        spec = self._register(key, 'flatpak', appid='org.example.Edited')
        Path(spec['desktop']).write_text('[Desktop Entry]\nType=Application\n'
                                         'Name=my edited launcher\n')
        with patch('manager._flatpak_installed', return_value=False):
            with self.assertRaises(RuntimeError):
                diagnostics_core.forget_record(key)
        # Nothing touched: record and edited launcher both survive.
        self.assertIn(key, launch_monitor.registry())
        self.assertIn('edited', Path(spec['desktop']).read_text())


class ForgetEligibilityTests(unittest.TestCase):
    """manager.can_forget / manager.forget_stale_record gating."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        env = patch.dict(os.environ, {
            'HOME': str(self._tmp.name),
            'XDG_DATA_HOME': str(Path(self._tmp.name) / 'data'),
            'XDG_STATE_HOME': str(Path(self._tmp.name) / 'state'),
        })
        env.start()
        self.addCleanup(env.stop)
        import manager
        self.manager = manager

    def test_only_confirmed_missing_non_container_records_are_forgettable(self):
        can = self.manager.can_forget
        self.assertTrue(can({'format': 'flatpak', 'status': 'missing'}))
        self.assertTrue(can({'format': 'appimage', 'status': 'missing'}))
        self.assertTrue(can({'format': 'portable-archive', 'status': 'missing'}))
        self.assertFalse(can({'format': 'deb', 'status': 'missing'}))
        self.assertFalse(can({'format': 'rpm', 'status': 'missing'}))
        self.assertFalse(can({'format': 'flatpak', 'status': 'installed'}))
        self.assertFalse(can({'format': 'flatpak', 'status': 'stale'}))
        self.assertFalse(can({'format': 'flatpak', 'status': 'needs-repair'}))

    def test_forget_stale_record_clears_favorite_and_reports(self):
        app = {'key': 'flatpak:org.example.Gone', 'format': 'flatpak',
               'status': 'missing', 'name': 'Gone'}
        with patch('diagnostics_core.forget_record',
                   return_value='Stale record removed. Personal application data was kept.') as forget, \
             patch.object(self.manager.settings, 'read',
                          return_value={'favorites': ['flatpak:org.example.Gone', 'other']}), \
             patch.object(self.manager.settings, 'update') as update:
            message = self.manager.forget_stale_record(app)
        self.assertIn('kept', message)
        forget.assert_called_once_with('flatpak:org.example.Gone')
        update.assert_called_once_with('favorites', ['other'])

    def test_forget_stale_record_refuses_unconfirmed(self):
        app = {'key': 'deb:example', 'format': 'deb', 'status': 'missing'}
        with patch('diagnostics_core.forget_record') as forget:
            with self.assertRaises(RuntimeError):
                self.manager.forget_stale_record(app)
        forget.assert_not_called()


class ForgetSurfaceWiringTests(unittest.TestCase):
    """The forget action must be reachable from doctor guidance, the
    manager bridge and the app-card menu (source-contract regression)."""

    def test_doctor_guidance_points_at_forget_record(self):
        source = (ROOT / 'doctor.py').read_text(encoding='utf-8')
        self.assertIn('Forget Record', source)

    def test_bridge_and_card_menu_expose_forget(self):
        bridge = (ROOT / 'manager_qml.py').read_text(encoding='utf-8')
        self.assertIn('def forgetRecord', bridge)
        self.assertIn('CanForgetRole', bridge)
        card = (ROOT / 'manager-ui-AppCard.qml').read_text(encoding='utf-8')
        self.assertIn('forgetRecord', card)
        self.assertIn('canForget', card)


if __name__ == '__main__':
    unittest.main()