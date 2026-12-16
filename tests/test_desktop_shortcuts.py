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

    # --- v2.0.1 final hardening: validation/write race + Exec escaping ---

    def test_symlink_swapped_in_after_validation_is_refused_and_preserved(self):
        path = shortcuts.add_shortcut(self.record, desktop=self.desktop,
                                      state_home=self.state)
        victim = self.home / 'victim.txt'
        victim.write_text('original\n')
        real_mkstemp = tempfile.mkstemp
        swapped = []

        def racing_mkstemp(*args, **kwargs):
            handle = real_mkstemp(*args, **kwargs)
            if not swapped:
                swapped.append(True)
                path.unlink()
                path.symlink_to(victim)
            return handle

        with patch.object(tempfile, 'mkstemp', racing_mkstemp):
            with self.assertRaises(shortcuts.ShortcutError):
                shortcuts.add_shortcut(self.record, desktop=self.desktop,
                                       state_home=self.state)
        self.assertTrue(path.is_symlink(),
                        'the swapped-in symlink must be preserved, not replaced')
        self.assertEqual(victim.read_text(), 'original\n',
                         'the symlink target must never be touched')
        self.assertEqual([p.name for p in self.desktop.iterdir()], [path.name],
                         'no temporary file may be left behind')

    def test_customized_file_swapped_in_after_validation_is_not_overwritten(self):
        path = shortcuts.add_shortcut(self.record, desktop=self.desktop,
                                      state_home=self.state)
        real_mkstemp = tempfile.mkstemp
        swapped = []

        def racing_mkstemp(*args, **kwargs):
            handle = real_mkstemp(*args, **kwargs)
            if not swapped:
                swapped.append(True)
                path.unlink()
                path.write_text('[Desktop Entry]\nName=Swapped In\n')
            return handle

        with patch.object(tempfile, 'mkstemp', racing_mkstemp):
            with self.assertRaises(shortcuts.ShortcutError):
                shortcuts.add_shortcut(self.record, desktop=self.desktop,
                                       state_home=self.state)
        self.assertIn('Swapped In', path.read_text(),
                      'the swapped-in customized file must be preserved')
        self.assertEqual([p.name for p in self.desktop.iterdir()], [path.name],
                         'no temporary file may be left behind')

    def test_in_place_modification_after_validation_is_not_overwritten(self):
        path = shortcuts.add_shortcut(self.record, desktop=self.desktop,
                                      state_home=self.state)
        real_mkstemp = tempfile.mkstemp
        swapped = []

        def racing_mkstemp(*args, **kwargs):
            handle = real_mkstemp(*args, **kwargs)
            if not swapped:
                swapped.append(True)
                path.write_text('[Desktop Entry]\nName=Edited In Place\n')
            return handle

        with patch.object(tempfile, 'mkstemp', racing_mkstemp):
            with self.assertRaises(shortcuts.ShortcutError):
                shortcuts.add_shortcut(self.record, desktop=self.desktop,
                                       state_home=self.state)
        self.assertIn('Edited In Place', path.read_text(),
                      'an in-place edit during the write must be preserved')
        self.assertEqual([p.name for p in self.desktop.iterdir()], [path.name],
                         'no temporary file may be left behind')

    def test_remove_refuses_to_delete_file_swapped_in_after_validation(self):
        path = shortcuts.add_shortcut(self.record, desktop=self.desktop,
                                      state_home=self.state)
        real_hash = shortcuts._hash
        swapped = []

        def racing_hash(p):
            digest = real_hash(p)
            if not swapped:
                swapped.append(True)
                os.unlink(str(path))
                path.write_text('[Desktop Entry]\nName=Customized\n')
            return digest

        with patch.object(shortcuts, '_hash', racing_hash):
            with self.assertRaises(shortcuts.ShortcutError):
                shortcuts.remove_shortcut(self.record, desktop=self.desktop,
                                          state_home=self.state)
        self.assertTrue(path.exists())
        self.assertIn('Customized', path.read_text(),
                      'a file swapped in during removal must survive')

    def test_remove_refuses_when_file_modified_in_place_after_validation(self):
        path = shortcuts.add_shortcut(self.record, desktop=self.desktop,
                                      state_home=self.state)
        real_hash = shortcuts._hash
        swapped = []

        def racing_hash(p):
            digest = real_hash(p)
            if not swapped:
                swapped.append(True)
                path.write_text('[Desktop Entry]\nName=Edited In Place\n')
            return digest

        with patch.object(shortcuts, '_hash', racing_hash):
            with self.assertRaises(shortcuts.ShortcutError):
                shortcuts.remove_shortcut(self.record, desktop=self.desktop,
                                          state_home=self.state)
        self.assertIn('Edited In Place', path.read_text(),
                      'an in-place edit during removal must survive')

    def test_retired_shortcut_swapped_in_after_validation_is_not_deleted(self):
        first = shortcuts.add_shortcut(self.record, desktop=self.desktop,
                                       state_home=self.state)
        self.record['name'] = 'Demo App Renamed'
        real_hash = shortcuts._hash
        swapped = []

        def racing_hash(p):
            digest = real_hash(p)
            if not swapped:
                swapped.append(True)
                os.unlink(str(first))
                first.write_text('[Desktop Entry]\nName=Customized\n')
            return digest

        with patch.object(shortcuts, '_hash', racing_hash):
            path = shortcuts.add_shortcut(self.record, desktop=self.desktop,
                                          state_home=self.state)
        self.assertNotEqual(first, path)
        self.assertTrue(first.exists())
        self.assertIn('Customized', first.read_text(),
                      'a retired shortcut swapped in during validation must survive')
        self.assertTrue(path.is_file())
        items = [i for i in shortcuts.list_shortcuts(state_home=self.state)
                 if i['exists']]
        self.assertEqual([i['path'] for i in items], [str(path)],
                         'the stale record must be retired and only the new one kept')

    def test_post_write_verification_does_not_follow_symlinks(self):
        target = self.desktop / 'Demo App.desktop'
        victim = self.home / 'victim.txt'
        victim.write_text('original\n')
        real_replace = os.replace
        swapped = []

        def racing_replace(src, dst, *args, **kwargs):
            real_replace(src, dst, *args, **kwargs)
            if not swapped:
                swapped.append(True)
                os.unlink(str(dst))
                os.symlink(str(victim), str(dst))
            return None

        with patch.object(os, 'replace', racing_replace):
            with self.assertRaises(shortcuts.ShortcutError):
                shortcuts.add_shortcut(self.record, desktop=self.desktop,
                                       state_home=self.state)
        self.assertTrue(target.is_symlink())
        self.assertEqual(victim.read_text(), 'original\n',
                         'the symlink target must never be touched')

    def test_exec_quotes_arguments_with_reserved_characters(self):
        exotic = self.home / 'app&dir' / 'run;it$(x).sh'
        exotic.parent.mkdir(parents=True)
        exotic.write_text('#!/bin/sh\nexit 0\n')
        exotic.chmod(0o755)
        record = dict(self.record, raw={'standalone_launcher': str(exotic)})
        path = shortcuts.add_shortcut(record, desktop=self.desktop,
                                      state_home=self.state)
        field = next(line for line in path.read_text().splitlines()
                     if line.startswith('Exec='))[len('Exec='):]
        self.assertTrue(field.endswith(' %U'))
        argument = field[:-len(' %U')].strip()
        self.assertTrue(argument.startswith('"') and argument.endswith('"'),
                        'arguments with reserved characters must be quoted per the spec')
        command = _unquote_exec(argument)
        self.assertEqual(command, str(exotic))
        self.assertTrue(Path(command).is_file())

    def test_exec_literal_percent_is_doubled(self):
        odd = self.home / '50%off' / 'launcher.sh'
        odd.parent.mkdir(parents=True)
        odd.write_text('#!/bin/sh\nexit 0\n')
        odd.chmod(0o755)
        record = dict(self.record, raw={'standalone_launcher': str(odd)})
        path = shortcuts.add_shortcut(record, desktop=self.desktop,
                                      state_home=self.state)
        field = next(line for line in path.read_text().splitlines()
                     if line.startswith('Exec='))[len('Exec='):]
        self.assertIn('%%', field,
                      'a literal percent sign must be doubled (field-code rule)')
        argument = field[:-len(' %U')].strip()
        self.assertEqual(_unquote_exec(argument), str(odd))

    def test_launcher_path_with_control_characters_is_refused(self):
        bad = self.home / 'runtime' / 'bad\nlauncher.sh'
        bad.write_text('#!/bin/sh\nexit 0\n')
        bad.chmod(0o755)
        record = dict(self.record, raw={'standalone_launcher': str(bad)})
        with self.assertRaises(shortcuts.ShortcutError):
            shortcuts.add_shortcut(record, desktop=self.desktop,
                                   state_home=self.state)
        self.assertEqual(shortcuts.list_shortcuts(state_home=self.state), [])
        self.assertEqual([p.name for p in self.desktop.iterdir()], [])

    def test_launcher_path_with_equals_sign_is_refused(self):
        odd = self.home / 'app=1' / 'launcher.sh'
        odd.parent.mkdir(parents=True)
        odd.write_text('#!/bin/sh\nexit 0\n')
        odd.chmod(0o755)
        record = dict(self.record, raw={'standalone_launcher': str(odd)})
        with self.assertRaises(shortcuts.ShortcutError):
            shortcuts.add_shortcut(record, desktop=self.desktop,
                                   state_home=self.state)
        self.assertEqual(shortcuts.list_shortcuts(state_home=self.state), [])
        self.assertEqual([p.name for p in self.desktop.iterdir()], [])


def _unquote_exec(argument):
    """Reverse the Desktop-Entry Exec escaping used for a single argument.

    Reverses, in parse order: the file-level value escaping (``\\\\`` ->
    ``\\``), the quoting layer (outer quotes plus ``\\\\``, `\\"`, ``\\` ``
    and ``\\$``), and finally field-code doubling (``%%`` -> ``%``).
    """
    value = argument.replace('\\\\', '\\')
    if len(value) >= 2 and value.startswith('"') and value.endswith('"'):
        value = value[1:-1]
        out, index = [], 0
        while index < len(value):
            char = value[index]
            if char == '\\' and index + 1 < len(value):
                index += 1
                out.append(value[index])
            else:
                out.append(char)
            index += 1
        value = ''.join(out)
    return value.replace('%%', '%')


if __name__ == '__main__':
    unittest.main()
