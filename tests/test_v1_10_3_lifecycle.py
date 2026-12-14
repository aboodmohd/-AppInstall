"""Independent v1.10.3 lifecycle reliability regression tests.

These are intentionally real: real source transactions, real SquashFS AppImage
fixtures, real AppInstall desktop integrations and real launcher execution in
disposable HOME/XDG trees. No mocked package manager replaces the checked
behavior. Only container *creation* remains outside local scope.
"""
import configparser
import errno
import hashlib
import importlib.util
import json
import os
import shlex
import shutil
import struct
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def run(cmd, env=None, timeout=60, check=False):
    return subprocess.run(cmd, env=env, capture_output=True, text=True,
                          timeout=timeout, check=check)


def make_appimage(directory, name, *, desktop_lines, with_apprun=True,
                  icon=True, extra_files=None):
    """Build a real type-2-style AppImage: shell prefix + SquashFS payload."""
    appdir = directory / (name + '.AppDir')
    appdir.mkdir(parents=True, exist_ok=True)
    (appdir / f'{name}.desktop').write_text('\n'.join(desktop_lines))
    if icon:
        shutil.copyfile(ROOT / 'appinstall-256.png', appdir / f'{name}-icon.png')
    for extra_name, content in (extra_files or {}).items():
        (appdir / extra_name).write_bytes(content)
    if with_apprun:
        runner = appdir / 'AppRun'
        runner.write_text(
            '#!/bin/sh\n'
            'printf "%s\\n" "$*" >> "$MARK_LOG"\n'
            'printf "APPDIR=%s\\nAPPIMAGE=%s\\n" "$APPDIR" "$APPIMAGE" >> "$MARK_LOG"\n'
            'exit 0\n')
        runner.chmod(0o755)
    squashfs = directory / (name + '.squashfs')
    run(['mksquashfs', str(appdir), str(squashfs), '-no-progress',
         '-all-time', '0', '-mkfs-time', '0'])
    image = directory / (name + '.AppImage')
    with image.open('wb') as out:
        out.write(b'\x7fELF\x02\x01\x01\x00' + b'\x00' * 512)
        out.write(squashfs.read_bytes())
    image.chmod(0o755)
    return image


def desktop_text(lines):
    return '\n'.join(lines)


class AppImageFixtureTests(unittest.TestCase):
    """B2 and B3: adversarial AppImage metadata and rollback."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='appinstall-v1103-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.home = self.root / 'home'
        self.data = self.home / '.local/share'
        self.state = self.home / '.local/state'
        self.config = self.home / '.config'
        for path in (self.home, self.data, self.state, self.config,
                     self.home / '.local/bin'):
            path.mkdir(parents=True, exist_ok=True)
        self.env = dict(os.environ)
        self.env.update({
            'HOME': str(self.home),
            'XDG_DATA_HOME': str(self.data),
            'XDG_CONFIG_HOME': str(self.config),
            'XDG_STATE_HOME': str(self.state),
            'QT_QPA_PLATFORM': 'offscreen',
        })
        self.environment = patch.dict(os.environ, self.env)
        self.environment.start()
        self.addCleanup(self.environment.stop)
        sys.path.insert(0, str(ROOT))
        import appimage_backend
        self.backend = appimage_backend

    def test_missing_section_does_not_raise_raw_parser_error(self):
        image = make_appimage(
            self.root, 'NoSection',
            desktop_lines=['Type=Application', 'Name=No Section Test',
                           'Exec=AppRun'])
        try:
            entry = self.backend.install(str(image), str(self.root / 'dest'))
        except Exception as error:
            self.fail(f'raw parser exception escaped: {error!r}')
        self.assertTrue(Path(entry).is_file())
        parser = configparser.ConfigParser(interpolation=None, strict=False)
        parser.optionxform = str
        parser.read(entry)
        self.assertEqual(parser['Desktop Entry']['Name'], 'NoSection')

    def test_extraction_space_estimate_blocks_before_any_extraction(self):
        image = make_appimage(
            self.root, 'SpaceHog',
            desktop_lines=['[Desktop Entry]', 'Type=Application',
                           'Name=Space Hog', 'Exec=AppRun'],
            extra_files={'large.bin': b'\0' * (2 << 20)})
        offset = self.backend.squashfs_offset(image)
        estimate = self.backend.extracted_size(image, offset)
        self.assertGreaterEqual(estimate, 2 << 20)
        destination = self.root / 'space-dest'
        with patch.object(self.backend.shutil, 'disk_usage',
                          return_value=types.SimpleNamespace(total=0, used=0, free=1024)):
            with self.assertRaises(OSError) as caught:
                self.backend.install(str(image), str(destination), fallback=True)
        self.assertEqual(caught.exception.errno, errno.ENOSPC)
        self.assertIn('Not enough free space', str(caught.exception))
        self.assertEqual(list(destination.iterdir()), [])

    def test_failed_extracted_install_removes_new_themed_icon(self):
        image = make_appimage(
            self.root, 'LeakIcon',
            desktop_lines=['[Desktop Entry]', 'Type=Application',
                           'Name=Leak Icon Test', 'Icon=LeakIcon-icon',
                           'Exec=AppRun'],
            with_apprun=False)
        themed = self.data / 'icons/hicolor/256x256/apps/LeakIcon-icon.png'
        with self.assertRaises(RuntimeError):
            self.backend.install(str(image), str(self.root / 'dest'),
                                 fallback=True)
        self.assertFalse(themed.exists(),
                         'failed install leaked a newly created shared icon')

    def test_failed_registration_preserves_an_icon_written_by_another_app(self):
        image = make_appimage(
            self.root, 'SharedIcon',
            desktop_lines=['[Desktop Entry]', 'Type=Application',
                           'Name=Shared Icon Test', 'Icon=SharedIcon-icon',
                           'Exec=AppRun'])
        themed = self.data / 'icons/hicolor/256x256/apps/SharedIcon-icon.png'

        def fail_registration(*_):
            themed.parent.mkdir(parents=True, exist_ok=True)
            themed.write_bytes(b'icon written by another app')
            raise RuntimeError('registration failed')

        with patch('launch_monitor.wrap_appimage', side_effect=fail_registration):
            with self.assertRaisesRegex(RuntimeError, 'registration failed'):
                self.backend.install(str(image), str(self.root / 'dest'), fallback=True)
        self.assertTrue(themed.is_file(), 'rollback deleted another app’s icon')
        self.assertEqual(themed.read_bytes(), b'icon written by another app')


class SourceTransactionReliabilityTests(unittest.TestCase):
    """B4: corrupt journals are quarantined, not executed."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='appinstall-journal-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.state = self.root / 'appinstall'
        self.target = self.root / 'target.txt'
        self.target.write_bytes(b'ORIGINAL')
        sys.path.insert(0, str(ROOT))
        import source_transaction
        self.transaction = source_transaction.SourceTransaction

    def _journal(self, text):
        self.state.mkdir(parents=True, exist_ok=True)
        self.journal = self.state / '.source-update/journal.json'
        self.journal.parent.mkdir(parents=True, exist_ok=True)
        self.journal.write_text(text)

    def test_malformed_json_is_controlled_and_quarantined(self):
        self._journal('{not json')
        with self.assertRaises(Exception) as caught:
            self.transaction(self.state, (self.target,)).__enter__()
        self.assertNotIsInstance(caught.exception, json.JSONDecodeError)
        self.assertFalse(self.journal.exists(),
                         'corrupt journal was not quarantined')
        self.assertTrue(any(self.state.glob('.source-update-quarantine/*.json')),
                        'corrupt journal evidence was not preserved')
        self.assertEqual(self.target.read_bytes(), b'ORIGINAL')

    def test_missing_stage_key_is_controlled(self):
        self._journal(json.dumps([
            {'target': str(self.target), 'backup': '', 'existed': True,
             'delete': False}
        ]))
        with self.assertRaises(Exception) as caught:
            self.transaction(self.state, (self.target,)).__enter__()
        self.assertNotIsInstance(caught.exception, KeyError)
        self.assertEqual(self.target.read_bytes(), b'ORIGINAL')

    def test_missing_backup_stays_safe_and_idempotent(self):
        self._journal(json.dumps([{
            'target': str(self.target), 'stage': '', 'backup': 'missing',
            'existed': True, 'delete': False
        }]))
        with self.assertRaises(Exception) as caught:
            self.transaction(self.state, (self.target,)).__enter__()
        self.assertNotIsInstance(caught.exception, KeyError)
        self.assertEqual(self.target.read_bytes(), b'ORIGINAL')
        # Quarantine preserves evidence and blocks unattended publication.
        self.assertFalse(self.journal.exists())
        with self.assertRaisesRegex(RuntimeError, 'quarantined'):
            with self.transaction(self.state, (self.target,)):
                self.fail('quarantine must block subsequent transactions')
        self.assertEqual(self.target.read_bytes(), b'ORIGINAL')


class SourceUninstallCleanupTests(unittest.TestCase):
    """B1: deployment-manifest-driven uninstall of manager-owned files."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='appinstall-uninstall-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.home = self.root / 'home'
        self.data = self.home / '.local/share'
        self.state = self.data / 'appinstall'
        self.config = self.home / '.config'
        self.userstate = self.home / '.local/state'
        for path in (self.home, self.data, self.state, self.config,
                     self.userstate, self.home / '.local/bin'):
            path.mkdir(parents=True, exist_ok=True)
        self.env = dict(os.environ)
        self.env.update({
            'HOME': str(self.home),
            'XDG_DATA_HOME': str(self.data),
            'XDG_CONFIG_HOME': str(self.config),
            'XDG_STATE_HOME': str(self.userstate),
            'QT_QPA_PLATFORM': 'offscreen',
        })
        self.apps = self.data / 'applications'
        self.apps.mkdir(parents=True, exist_ok=True)
        self.user_app = self.root / 'Users' / 'Keeper.AppImage'
        self.user_app.parent.mkdir(parents=True)
        self.user_app.write_bytes(b'application payload')
        self.user_launcher = self.apps / 'keeper.desktop'
        self.user_launcher.write_text('[Desktop Entry]\nType=Application\n')

    def integration(self, *args):
        return run([sys.executable, str(ROOT / 'integration.py'), *args],
                   env=self.env, timeout=90)

    def test_source_uninstall_preserves_unrelated_cache_contents(self):
        install = self.integration()
        self.assertEqual(install.returncode, 0, install.stderr)
        unrelated = self.state / '__pycache__' / 'personal-notes.txt'
        unrelated.parent.mkdir(exist_ok=True)
        unrelated.write_text('keep me')

        uninstall = self.integration('--uninstall')
        self.assertEqual(uninstall.returncode, 0, uninstall.stderr)
        self.assertTrue(unrelated.is_file(), 'uninstall deleted an unrelated file')
        self.assertEqual(unrelated.read_text(), 'keep me')

    def test_source_uninstall_preserves_modified_deployed_file(self):
        install = self.integration()
        self.assertEqual(install.returncode, 0, install.stderr)
        modified = self.state / 'manager.py'
        modified.write_text('# local customization\n')

        uninstall = self.integration('--uninstall')
        self.assertEqual(uninstall.returncode, 2, uninstall.stderr)
        self.assertIn('Incomplete AppInstall removal', uninstall.stderr)
        self.assertIn(str(modified), uninstall.stderr)
        self.assertTrue(modified.is_file(), 'uninstall deleted a customized file')
        self.assertEqual(modified.read_text(), '# local customization\n')
        self.assertFalse((self.state / 'manager_qml.py').exists())

    def test_source_uninstall_removes_manager_files_and_preserves_apps(self):
        install = self.integration()
        self.assertEqual(install.returncode, 0, install.stderr)
        self.assertTrue((self.state / 'launch_monitor.py').is_file())
        self.assertTrue((self.state / 'manager_ui/main.qml').is_file())

        # User data and unrelated files must survive a normal source uninstall.
        user_registry = self.state / 'launchers.json'
        user_registry.write_text(json.dumps(
            {'appimage:keeper': {'name': 'Keeper',
                                 'original_text': '[Desktop Entry]\n'}}))

        uninstall = self.integration('--uninstall')
        self.assertEqual(uninstall.returncode, 0, uninstall.stderr)
        self.assertFalse((self.state / 'launch_monitor.py').exists())
        self.assertFalse((self.state / 'manager.py').exists())
        self.assertFalse((self.state / 'manager_ui/main.qml').exists())
        self.assertFalse((self.state / '__pycache__').exists())
        self.assertTrue((self.state / 'containers/operation.lock').is_file())
        self.assertTrue((self.state / '.source-update.lock').is_file())
        self.assertEqual(json.loads(user_registry.read_text()),
                         {'appimage:keeper': {'name': 'Keeper',
                                              'original_text': '[Desktop Entry]\n'}})
        self.assertEqual(self.user_app.read_bytes(), b'application payload')
        self.assertEqual(self.user_launcher.read_text(),
                         '[Desktop Entry]\nType=Application\n')


class ConcurrentUninstallTests(unittest.TestCase):
    """B5: active container operations produce a controlled retry state."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='appinstall-lock-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.home = self.root / 'home'
        self.data = self.home / '.local/share'
        self.state = self.data / 'appinstall'
        self.config = self.home / '.config'
        self.userstate = self.home / '.local/state'
        for path in (self.home, self.data, self.state, self.config,
                     self.userstate, self.home / '.local/bin'):
            path.mkdir(parents=True, exist_ok=True)
        self.env = dict(os.environ)
        self.env.update({
            'HOME': str(self.home),
            'XDG_DATA_HOME': str(self.data),
            'XDG_CONFIG_HOME': str(self.config),
            'XDG_STATE_HOME': str(self.userstate),
            'QT_QPA_PLATFORM': 'offscreen',
        })
        self.environment = patch.dict(os.environ, self.env)
        self.environment.start()
        self.addCleanup(self.environment.stop)
        sys.path.insert(0, str(ROOT))
        result = self.integration()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.manager_module = self.state / 'manager.py'
        self.assertTrue(self.manager_module.is_file())

    def integration(self, *args):
        return run([sys.executable, str(ROOT / 'integration.py'), *args],
                   env=self.env, timeout=90)

    def test_uninstall_with_active_container_lock_is_controlled(self):
        import launch_monitor as monitor
        journal = self.state / '.source-update/journal.json'
        journal.parent.mkdir()
        journal.write_text('{interrupted')
        lock = monitor.container_operation_lock()
        try:
            uninstall = self.integration('--uninstall')
        finally:
            lock.close()
        self.assertNotEqual(uninstall.returncode, 0)
        self.assertNotIn('Traceback', uninstall.stderr)
        self.assertIn('container operation is active', uninstall.stderr.lower())
        # No partial manager removal happened.
        self.assertTrue(self.manager_module.is_file())
        self.assertEqual(journal.read_text(), '{interrupted')

    def test_active_appimage_lock_blocks_install_and_both_removal_paths(self):
        import launch_monitor as monitor
        image = make_appimage(
            self.root, 'LockedImage',
            desktop_lines=['[Desktop Entry]', 'Type=Application', 'Exec=AppRun'])
        destination = self.root / 'Applications'
        with monitor.appimage_operation_lock():
            install = run([sys.executable, str(ROOT / 'appimage_backend.py'),
                           str(image), str(destination), '--extract'], env=self.env)
            remove = run(['bash', str(ROOT / 'appinstall'), '--remove', 'LockedImage'],
                         env=self.env)
            uninstall = self.integration('--uninstall')
        for result in (install, remove, uninstall):
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('AppImage operation is active', result.stderr)
            self.assertNotIn('Traceback', result.stderr)
        self.assertFalse(destination.exists())
        self.assertTrue(self.manager_module.is_file())


class CompleteRemovalIndependenceTests(unittest.TestCase):
    """B7: installed AppImages survive complete AppInstall data removal."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='appinstall-indep-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.home = self.root / 'home'
        self.data = self.home / '.local/share'
        self.state = self.data / 'appinstall'
        self.config = self.home / '.config'
        self.userstate = self.home / '.local/state'
        for path in (self.home, self.data, self.state, self.config,
                     self.userstate, self.home / '.local/bin'):
            path.mkdir(parents=True, exist_ok=True)
        self.env = dict(os.environ)
        self.env.update({
            'HOME': str(self.home),
            'XDG_DATA_HOME': str(self.data),
            'XDG_CONFIG_HOME': str(self.config),
            'XDG_STATE_HOME': str(self.userstate),
            'QT_QPA_PLATFORM': 'offscreen',
            'MARK_LOG': str(self.root / 'mark.log'),
        })
        self.environment = patch.dict(os.environ, self.env)
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.apps = self.data / 'applications'
        self.apps.mkdir(parents=True, exist_ok=True)
        install = run([sys.executable, str(ROOT / 'integration.py')],
                      env=self.env, timeout=90)
        self.assertEqual(install.returncode, 0, install.stderr)
        self.image = make_appimage(
            self.root, 'Independent',
            desktop_lines=['[Desktop Entry]', 'Type=Application',
                           'Name=Independent Test', 'Icon=independent-icon',
                           'Exec=AppRun --flag'])
        installed = run([sys.executable, str(self.state / 'appimage_backend.py'),
                         str(self.image), str(self.root / 'dest'), '--extract'],
                        env=self.env, timeout=60)
        self.assertEqual(installed.returncode, 0, installed.stderr)
        sys.path.insert(0, str(ROOT))
        import launch_monitor as monitor
        self.monitor = monitor
        records = monitor.registry()
        self.assertEqual(len(records), 1)
        self.spec = next(iter(records.values()))

    def test_extracted_app_runs_from_desktop_entry_after_source_uninstall(self):
        entry = Path(self.spec['desktop'])
        mark = Path(self.env['MARK_LOG'])
        uninstall = run([str(self.home / '.local/bin/abood-appinstall-uninstall')],
                        env=self.env)
        self.assertEqual(uninstall.returncode, 0, uninstall.stderr)
        self.assertFalse((self.state / 'launch_monitor.py').exists())
        command = shlex.split(self.monitor.desktop_values(entry.read_text())['Exec'])
        launched = run(command, env=self.env)
        self.assertEqual(launched.returncode, 0, launched.stderr)
        runtime = self.spec['runtime']
        self.assertIn('APPDIR=' + runtime['appdir'], mark.read_text())
        self.assertIn('APPIMAGE=' + runtime['target'], mark.read_text())
        self.assertIn('--flag', mark.read_text())

    def test_uninstall_rejects_missing_extracted_wrapper_without_rewriting_desktop(self):
        desktop = Path(self.spec['desktop'])
        original = desktop.read_bytes()
        Path(self.spec['standalone_launcher']).unlink()
        uninstall = run([str(self.home / '.local/bin/abood-appinstall-uninstall')],
                        env=self.env)
        self.assertNotEqual(uninstall.returncode, 0)
        self.assertIn('repair', uninstall.stderr.lower())
        self.assertEqual(desktop.read_bytes(), original)
        self.assertTrue((self.state / 'launch_monitor.py').is_file())

    def test_appimage_launcher_is_outside_manager_data_and_survives_purge(self):
        launcher = Path(self.spec['standalone_launcher'])
        self.assertTrue(launcher.is_file())
        self.assertFalse(self.state in launcher.parents,
                         'standalone launcher remains inside manager data root')
        mark = Path(self.env['MARK_LOG'])
        mark.write_text('')
        before = run([str(launcher), 'before-uninstall'], env=self.env, timeout=10)
        self.assertEqual(before.returncode, 0, before.stderr)
        self.assertIn('--flag', mark.read_text())

        shutil.rmtree(self.state)
        userstate = self.userstate / 'appinstall'
        if userstate.is_dir():
            shutil.rmtree(userstate)
        (self.home / '.local/bin/abood-appinstall').unlink(missing_ok=True)
        (self.home / '.local/bin/abood-appinstall-uninstall').unlink(missing_ok=True)

        self.assertTrue(launcher.is_file())
        mark.write_text('')
        after = run([str(launcher), 'after-uninstall'], env=self.env, timeout=10)
        self.assertEqual(after.returncode, 0, after.stderr)
        self.assertIn('--flag', mark.read_text())

    def test_reinstall_recognizes_preserved_application(self):
        # Registry is preserved with the application, not destroyed as a
        # manager module. It must recognize the app after a fresh registration.
        key = next(iter(self.monitor.registry()))
        self.assertEqual(self.monitor.registry()[key]['format'], 'appimage')
        shutil.rmtree(self.state)
        run([sys.executable, str(ROOT / 'integration.py')], env=self.env, timeout=90)
        self.assertIn(key, self.monitor.registry())


class ReleaseMetadataTests(unittest.TestCase):
    """B6: release prose must not contradict the shipped version/status."""

    def test_current_release_notes_mark_current_release_as_published(self):
        appinstall = (ROOT / 'appinstall').read_text()
        pkgbuild = (ROOT / 'PKGBUILD').read_text()
        notes = (ROOT / 'RELEASE_NOTES.md').read_text()
        import re
        version = re.search(r'^VERSION="([^"]+)"', appinstall, re.M).group(1)
        self.assertIn(f'pkgver={version}', pkgbuild)
        self.assertIn(f'# AppInstall v{version} —', notes)
        self.assertIn('(published stable release)', notes)
        section = notes.split('## Previous release notes', 1)[0]
        self.assertNotIn('Unpublished development candidate', section.lower())
        self.assertNotIn('release candidate)', section.lower())
        gate = run([sys.executable, str(ROOT / 'tools/ci_release_notes_gate.py')])
        self.assertEqual(gate.returncode, 0, gate.stderr)
        # The historical v1.10.2 text must not call a published tag unpublished.
        self.assertNotIn('AppInstall v1.10.2 — Incomplete installation recovery '
                         '(release candidate)', notes)


if __name__ == '__main__':
    unittest.main()
