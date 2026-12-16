"""v2.0.1: uninstalling removes the managed desktop shortcut, never orphans it.

Exercises the diagnostics_core.uninstall success path end to end: the managed
Desktop-folder shortcut is removed with the application, a customized shortcut
is preserved and reported, and an application with no shortcut uninstalls
quietly. The container Engine.uninstall path is covered in test_containers.py.
"""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import desktop_shortcuts
import launch_monitor


class UninstallShortcutCleanupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='appinstall-uninstall-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.env = patch.dict(os.environ, {
            'XDG_DATA_HOME': str(self.root / 'data'),
            'XDG_STATE_HOME': str(self.root / 'state'),
            'APPINSTALL_APPIMAGES': str(self.root / 'Applications'),
            'HOME': str(self.root / 'home'),
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        (self.root / 'data' / 'appinstall').mkdir(parents=True)
        (self.root / 'Applications').mkdir(parents=True)
        self.desktop = self.root / 'home' / 'Desktop'
        self.desktop.mkdir(parents=True)

    def _register_appimage(self):
        generation = self.root / 'Applications' / '.appinstall-demo'
        generation.mkdir()
        manifest = self.root / 'data' / 'appinstall' / 'manifest.json'
        manifest.write_text(json.dumps({'generation': str(generation),
                                        'target': '/bin/true'}))
        launch_monitor.update_registry('appimage:demo', {
            'key': 'appimage:demo', 'format': 'appimage',
            'desktop': str(self.root / 'data' / 'applications' / 'demo.desktop'),
            'manifest': str(manifest)})

    def _add_shortcut(self):
        launcher = self.root / 'demo-launcher.sh'
        launcher.write_text('#!/bin/sh\nexit 0\n')
        launcher.chmod(0o755)
        record = {'key': 'appimage:demo', 'name': 'Demo',
                  'description': 'A demo app.', 'icon': '', 'icon_name': 'demo',
                  'raw': {'standalone_launcher': str(launcher)}}
        return desktop_shortcuts.add_shortcut(record, desktop=self.desktop)

    def test_uninstall_removes_the_managed_desktop_shortcut(self):
        import diagnostics_core
        self._register_appimage()
        shortcut = self._add_shortcut()
        message = diagnostics_core.uninstall('appimage:demo')
        self.assertIn('removed', message)
        self.assertFalse(shortcut.exists(),
                         'the managed desktop shortcut must not be orphaned')

    def test_uninstall_keeps_a_customized_shortcut_and_reports_it(self):
        import diagnostics_core
        self._register_appimage()
        shortcut = self._add_shortcut()
        shortcut.write_text('[Desktop Entry]\nName=Customized\n')
        message = diagnostics_core.uninstall('appimage:demo')
        self.assertIn('customized', message)
        self.assertTrue(shortcut.exists(),
                        'a customized shortcut must never be removed by uninstall')

    def test_uninstall_without_a_shortcut_succeeds_quietly(self):
        import diagnostics_core
        self._register_appimage()
        message = diagnostics_core.uninstall('appimage:demo')
        self.assertIn('removed', message)
        self.assertNotIn('customized', message)


if __name__ == '__main__':
    unittest.main()