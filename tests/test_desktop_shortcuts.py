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

    # --- v2.0.1 hardening: symlinks, traversal, injection, Exec, atomicity ---

    def test_dangling_symlink_is_refused_and_not_written_through(self):
        missing = self.home / 'does-not-exist'
        link = self.desktop / 'Demo App.desktop'
        link.symlink_to(missing)
        with self.assertRaises(shortcuts.ShortcutError):
            shortcuts.add_shortcut(self.record, desktop=self.desktop,
                                   state_home=self.state)
        self.assertTrue(link.is_symlink(), 'symlink must be left untouched')
        self.assertFalse(missing.exists(),
                         'nothing may be written through a dangling symlink')
        self.assertEqual(shortcuts.list_shortcuts(state_home=self.state), [])

    def test_existing_symlink_is_refused_and_target_untouched(self):
        victim = self.home / 'victim.txt'
        victim.write_text('original\n')
        link = self.desktop / 'Demo App.desktop'
        link.symlink_to(victim)
        with self.assertRaises(shortcuts.ShortcutError):
            shortcuts.add_shortcut(self.record, desktop=self.desktop,
                                   state_home=self.state)
        self.assertTrue(link.is_symlink())
        self.assertEqual(victim.read_text(), 'original\n',
                         'the symlink target must never be modified')

    def test_non_regular_target_is_refused(self):
        (self.desktop / 'Demo App.desktop').mkdir()
        with self.assertRaises(shortcuts.ShortcutError):
            shortcuts.add_shortcut(self.record, desktop=self.desktop,
                                   state_home=self.state)

    def test_key_with_control_characters_is_refused(self):
        record = dict(self.record, key='appimage:bad\nIcon=evil')
        with self.assertRaises(shortcuts.ShortcutError):
            shortcuts.add_shortcut(record, desktop=self.desktop,
                                   state_home=self.state)
        self.assertEqual(shortcuts.list_shortcuts(state_home=self.state), [])

    def test_traversal_name_is_contained_in_desktop(self):
        record = dict(self.record, name='../../evil')
        path = shortcuts.add_shortcut(record, desktop=self.desktop,
                                      state_home=self.state)
        self.assertEqual(path.resolve().parent, self.desktop.resolve(),
                         'shortcut must never resolve outside the desktop dir')
        self.assertTrue(path.is_file())

    def test_name_cannot_inject_extra_desktop_keys(self):
        record = dict(self.record, name='Demo\nIcon=evil',
                      description='first\nIcon=also-evil')
        path = shortcuts.add_shortcut(record, desktop=self.desktop,
                                      state_home=self.state)
        lines = path.read_text().splitlines()
        self.assertEqual(sum(1 for line in lines if line.startswith('Name=')), 1)
        self.assertNotIn('Icon=evil', lines)
        self.assertNotIn('Icon=also-evil', lines)

    def test_exec_path_with_spaces_is_quoted_and_resolvable(self):
        spaced = self.home / 'my apps' / 'my launcher.sh'
        spaced.parent.mkdir(parents=True)
        spaced.write_text('#!/bin/sh\nexit 0\n')
        spaced.chmod(0o755)
        record = dict(self.record, raw={'standalone_launcher': str(spaced)})
        path = shortcuts.add_shortcut(record, desktop=self.desktop,
                                      state_home=self.state)
        field = next(line for line in path.read_text().splitlines()
                     if line.startswith('Exec='))[len('Exec='):]
        self.assertTrue(field.endswith(' %U'))
        argument = field[:-len(' %U')].strip()
        self.assertTrue(argument.startswith('"') and argument.endswith('"'),
                        'paths with spaces must be double-quoted per the spec')
        command = _unquote_exec(argument)
        self.assertEqual(command, str(spaced))
        self.assertTrue(Path(command).is_file())
        self.assertTrue(os.access(command, os.X_OK))

    def test_shortcut_is_owned_regular_file_with_mode_755(self):
        path = shortcuts.add_shortcut(self.record, desktop=self.desktop,
                                      state_home=self.state)
        info = path.stat()
        self.assertTrue(stat.S_ISREG(info.st_mode))
        self.assertEqual(info.st_uid, os.getuid())
        self.assertEqual(stat.S_IMODE(info.st_mode), 0o755)

    def test_refresh_leaves_no_temporary_files(self):
        first = shortcuts.add_shortcut(self.record, desktop=self.desktop,
                                       state_home=self.state)
        shortcuts.add_shortcut(self.record, desktop=self.desktop,
                               state_home=self.state)
        leftovers = [p.name for p in self.desktop.iterdir()
                     if p.name != first.name]
        self.assertEqual(leftovers, [])

    def test_uninstall_cleanup_removes_managed_shortcut_silently(self):
        path = shortcuts.add_shortcut(self.record, desktop=self.desktop,
                                      state_home=self.state)
        note = shortcuts.remove_shortcut_on_uninstall(
            self.record['key'], desktop=self.desktop, state_home=self.state)
        self.assertEqual(note, '')
        self.assertFalse(path.exists())
        self.assertEqual(shortcuts.list_shortcuts(state_home=self.state), [])

    def test_uninstall_cleanup_preserves_customized_shortcut_and_reports(self):
        path = shortcuts.add_shortcut(self.record, desktop=self.desktop,
                                      state_home=self.state)
        path.write_text('[Desktop Entry]\nName=Customized\n')
        note = shortcuts.remove_shortcut_on_uninstall(
            self.record['key'], desktop=self.desktop, state_home=self.state)
        self.assertIn('customized', note)
        self.assertTrue(path.exists(),
                        'a customized shortcut must be left in place')

    def test_uninstall_cleanup_without_shortcut_is_silent(self):
        note = shortcuts.remove_shortcut_on_uninstall(
            'appimage:never-installed', desktop=self.desktop,
            state_home=self.state)
        self.assertEqual(note, '')


def _unquote_exec(argument):
    """Reverse the Desktop-Entry Exec escaping used for a single argument."""
    if argument.startswith('"') and argument.endswith('"'):
        argument = argument[1:-1]
    out, index = [], 0
    while index < len(argument):
        char = argument[index]
        if char == '\\' and index + 1 < len(argument):
            index += 1
            out.append(argument[index])
        else:
            out.append(char)
        index += 1
    return ''.join(out)


if __name__ == '__main__':
    unittest.main()
