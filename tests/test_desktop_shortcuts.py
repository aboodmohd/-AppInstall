"""M2: desktop shortcuts — regular files, XDG dir, ownership safety."""
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import desktop_shortcuts as shortcuts


class DesktopShortcutTests(unittest.TestCase):
    def setUp(self):
        self.case = tempfile.TemporaryDirectory(prefix='appinstall-shortcut-')
        self.addCleanup(self.case.cleanup)
        self.home = Path(self.case.name) / 'home'
        self.desktop = self.home / 'Desktop'
        self.desktop.mkdir(parents=True)
        self.state = Path(self.case.name) / 'state'
        self.launcher = self.home / 'runtime' / 'launcher.sh'
        self.launcher.parent.mkdir(parents=True)
        self.launcher.write_text('#!/bin/sh\nexit 0\n')
        self.launcher.chmod(0o755)
        self.record = {'key': 'appimage:demo', 'name': 'Demo App',
                       'description': 'A demo application.',
                       'icon': '', 'icon_name': 'demo',
                       'raw': {'standalone_launcher': str(self.launcher)}}

    def test_shortcut_is_regular_executable_file(self):
        path = shortcuts.add_shortcut(self.record, desktop=self.desktop,
                                      state_home=self.state)
        self.assertTrue(path.is_file())
        self.assertFalse(path.is_symlink())
        mode = path.stat().st_mode
        self.assertTrue(mode & stat.S_IXUSR)
        text = path.read_text()
        self.assertIn('Exec=' + str(self.launcher), text)
        self.assertIn('Name=Demo App', text)
        self.assertIn(shortcuts.SHORTCUT_TAG + 'appimage:demo', text)

    def test_desktop_dir_honors_user_dirs_localized_name(self):
        config = self.home / '.config'
        config.mkdir(parents=True)
        localized = self.home / 'Escritorio'
        localized.mkdir()
        (config / 'user-dirs.dirs').write_text(
            f'XDG_DESKTOP_DIR="$HOME/Escritorio"\n')
        with patch.dict(os.environ, {'HOME': str(self.home),
                                     'XDG_CONFIG_HOME': str(config)}):
            self.assertEqual(shortcuts.desktop_dir(), localized)

    def test_user_customized_shortcut_is_never_overwritten(self):
        path = shortcuts.add_shortcut(self.record, desktop=self.desktop,
                                      state_home=self.state)
        path.write_text('[Desktop Entry]\nName=My Custom Name\n')
        with self.assertRaises(shortcuts.ShortcutError):
            shortcuts.add_shortcut(self.record, desktop=self.desktop,
                                   state_home=self.state)
        self.assertIn('My Custom Name', path.read_text())

    def test_remove_refuses_customized_shortcut(self):
        path = shortcuts.add_shortcut(self.record, desktop=self.desktop,
                                      state_home=self.state)
        path.write_text('[Desktop Entry]\nName=Customized\n')
        with self.assertRaises(shortcuts.ShortcutError):
            shortcuts.remove_shortcut(self.record, desktop=self.desktop,
                                      state_home=self.state)
        self.assertTrue(path.exists())

    def test_duplicate_shortcuts_are_avoided_on_rename(self):
        first = shortcuts.add_shortcut(self.record, desktop=self.desktop,
                                       state_home=self.state)
        self.record['name'] = 'Demo App Renamed'
        second = shortcuts.add_shortcut(self.record, desktop=self.desktop,
                                        state_home=self.state)
        self.assertNotEqual(first, second)
        self.assertFalse(first.exists())  # old record retired
        self.assertTrue(second.exists())
        items = shortcuts.list_shortcuts(state_home=self.state)
        self.assertEqual([i for i in items if i['exists']], [
            {'path': str(second), 'key': 'appimage:demo', 'exists': True,
             'managed': True}])

    def test_remove_managed_shortcut(self):
        path = shortcuts.add_shortcut(self.record, desktop=self.desktop,
                                      state_home=self.state)
        removed = shortcuts.remove_shortcut(self.record, desktop=self.desktop,
                                            state_home=self.state)
        self.assertEqual(removed, [str(path)])
        self.assertFalse(path.exists())
        self.assertEqual(shortcuts.list_shortcuts(state_home=self.state), [])

    def test_app_without_launcher_is_refused(self):
        record = dict(self.record, raw={})
        with self.assertRaises(shortcuts.ShortcutError):
            shortcuts.add_shortcut(record, desktop=self.desktop,
                                   state_home=self.state)


if __name__ == '__main__':
    unittest.main()
