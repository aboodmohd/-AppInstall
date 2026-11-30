"""Regressions for adversarial audit findings against v1.10.0."""
import hashlib
import json
import os
from pathlib import Path
import shlex
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def source(name):
    return (ROOT / name).read_text()


class AppImageQuoteTests(unittest.TestCase):
    def test_desktop_quote_handles_quotes_in_paths(self):
        import shlex
        from launch_monitor import desktop_quote
        self.assertEqual(shlex.split(desktop_quote('/tmp/a"b')), ['/tmp/a"b'])

    def test_quote_uses_the_shared_desktop_escaper(self):
        import appimage_backend
        from launch_monitor import desktop_quote
        for value in ('/tmp/plain', '/tmp/a"b', '/tmp/a\\b', '/tmp/a$b', '/tmp/a%b'):
            with self.subTest(value=value):
                self.assertEqual(appimage_backend.quote(value), desktop_quote(value))


class UninstallSafetyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.env = patch.dict(os.environ, {
            'XDG_DATA_HOME': str(self.root / 'data'),
            'XDG_STATE_HOME': str(self.root / 'state'),
            'APPINSTALL_APPIMAGES': str(self.root / 'Applications'),
        })
        self.env.start()
        (self.root / 'data/appinstall').mkdir(parents=True)
        (self.root / 'Applications').mkdir(parents=True)

    def tearDown(self):
        self.env.stop()
        self.temp.cleanup()

    def _spec(self, generation, desktop_hash):
        manifest = self.root / 'data/appinstall/manifest.json'
        manifest.write_text(json.dumps({'generation': str(generation),
                                        'target': '/bin/true'}))
        desktop = self.root / 'data/applications/app.desktop'
        desktop.parent.mkdir(parents=True, exist_ok=True)
        desktop.write_text('[Desktop Entry]\nName=App\nExec=/bin/true\n')
        import launch_monitor
        spec = {'key': 'appimage:a', 'format': 'appimage', 'desktop': str(desktop),
                'desktop_hash': desktop_hash, 'manifest': str(manifest)}
        launch_monitor.update_registry('appimage:a', spec)
        return spec

    def test_foreign_generation_directory_is_not_deleted(self):
        import diagnostics_core
        victim = self.root / 'other' / '.appinstall-precious'
        victim.parent.mkdir()
        victim.mkdir()
        (victim / 'keep.txt').write_text('survive')
        self._spec(victim, hashlib.sha256(b'original').hexdigest())
        with self.assertRaises(RuntimeError):
            diagnostics_core.uninstall('appimage:a')
        self.assertTrue((victim / 'keep.txt').is_file())

    def test_modified_launcher_keeps_registry_record(self):
        import diagnostics_core
        import launch_monitor
        generation = self.root / 'Applications' / '.appinstall-a'
        generation.mkdir()
        spec = self._spec(generation, hashlib.sha256(b'original').hexdigest())
        message = diagnostics_core.uninstall('appimage:a')
        self.assertIn('kept for review', message)
        self.assertIn('appimage:a', launch_monitor.registry())
        self.assertTrue(Path(spec['desktop']).is_file())


class StandaloneLauncherTests(unittest.TestCase):
    def test_launcher_runs_without_appinstall_program_files(self):
        import shlex
        import subprocess
        import launch_monitor as lm
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            env = patch.dict(os.environ, {
                'XDG_DATA_HOME': str(root/'data'),
                'XDG_STATE_HOME': str(root/'state'),
                'HOME': str(root),
            })
            env.start()
            try:
                marker = root/'alive'
                desktop = root/'data/applications/standalone.desktop'
                desktop.parent.mkdir(parents=True)
                command = '/bin/sh -c ' + shlex.quote(
                    'echo ALIVE > ' + shlex.quote(str(marker)))
                desktop.write_text('[Desktop Entry]\nName=Standalone\nExec=' +
                                   command + '\n')
                spec = lm.wrap_desktop('appimage:standalone', desktop, 'appimage')
                script = Path(spec['standalone_launcher'])
                self.assertTrue(script.is_file())
                # Simulate complete removal of AppInstall program files.
                text = script.read_text()
                text = text.replace(lm.__file__, '/removed/launch_monitor.py')
                script.write_text(text)
                exec_value = lm.desktop_values(desktop.read_text())['Exec']
                argv = shlex.split(exec_value)
                argv = [arg for arg in argv if not arg.startswith('%')]
                subprocess.run(argv, check=True, timeout=10)
                self.assertEqual(marker.read_text().strip(), 'ALIVE')
            finally:
                env.stop()


    def test_script_uses_only_system_python_and_no_appinstall_modules(self):
        import shlex
        import launch_monitor as lm
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            env = patch.dict(os.environ, {
                'XDG_DATA_HOME': str(root/'data'),
                'XDG_STATE_HOME': str(root/'state'),
                'HOME': str(root),
            })
            env.start()
            try:
                desktop = root/'data/applications/plain.desktop'
                desktop.parent.mkdir(parents=True)
                desktop.write_text('[Desktop Entry]\nName=Plain\nExec=/bin/true %U\n')
                spec = lm.wrap_desktop('appimage:plain', desktop, 'appimage')
                script = Path(spec['standalone_launcher']).read_text()
                self.assertIn('exec /bin/true', script)
                for forbidden in ('import appimage_backend', 'import manager',
                                  'PySide6', 'PyQt6', 'from launch_monitor'):
                    self.assertNotIn(forbidden, script)
            finally:
                env.stop()

    def test_extracted_appimage_script_restores_environment(self):
        import shlex
        import launch_monitor as lm
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            env = patch.dict(os.environ, {
                'XDG_DATA_HOME': str(root/'data'),
                'XDG_STATE_HOME': str(root/'state'),
                'HOME': str(root),
            })
            env.start()
            try:
                appdir = root/'Applications'/'appdir'
                appdir.mkdir(parents=True)
                (appdir/'AppRun').write_text('#!/bin/sh\nexit 0\n')
                manifest = root/'data/appinstall/extracted.json'
                manifest.parent.mkdir(parents=True, exist_ok=True)
                manifest.write_text(json.dumps({'target': str(root/'image.AppImage'),
                                                'fallback': str(appdir), 'args': []}))
                desktop = root/'data/applications/extracted.desktop'
                desktop.parent.mkdir(parents=True, exist_ok=True)
                desktop.write_text('[Desktop Entry]\nName=Extracted\nExec=/bin/true %U\n')
                spec = lm.wrap_desktop('appimage:extracted-env', desktop, 'appimage',
                                       manifest=str(manifest))
                script = Path(spec['standalone_launcher']).read_text()
                self.assertIn('export APPDIR='+str(appdir), script)
                self.assertIn('export APPIMAGE=', script)
                self.assertIn('cd '+shlex.quote(str(appdir)), script)
            finally:
                env.stop()

    def test_fallback_uses_recorded_override_not_appinstall_backend(self):
        import shlex
        import subprocess
        import launch_monitor as lm
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            env = patch.dict(os.environ, {
                'XDG_DATA_HOME': str(root/'data'),
                'XDG_STATE_HOME': str(root/'state'),
                'HOME': str(root),
            })
            env.start()
            try:
                desktop = root/'data/applications/override.desktop'
                desktop.parent.mkdir(parents=True)
                desktop.write_text('[Desktop Entry]\nName=Override\n'
                                   'Exec=/usr/lib/abood-appinstall/appimage_backend.py '
                                   '--run /gone.json %U\n')
                spec = lm.wrap_desktop('appimage:override', desktop, 'appimage',
                                       command_override='/bin/echo SAFE_OVERRIDE')
                script = Path(spec['standalone_launcher'])
                text = script.read_text()
                text = text.replace(lm.__file__, '/removed/launch_monitor.py')
                text = text.replace('/usr/lib/abood-appinstall/appimage_backend.py',
                                    '/removed/appimage_backend.py')
                script.write_text(text)
                self.assertNotIn('/removed/appimage_backend.py',
                                 script.read_text().split('fi\n', 1)[1])
                exec_value = lm.desktop_values(desktop.read_text())['Exec']
                argv = [a for a in shlex.split(exec_value) if not a.startswith('%')]
                result = subprocess.run(argv, capture_output=True, text=True, timeout=10)
                self.assertEqual(result.stdout.strip(), 'SAFE_OVERRIDE')
            finally:
                env.stop()


class RecoveryIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.env = patch.dict(os.environ, {
            'XDG_DATA_HOME': str(self.root/'data'),
            'XDG_STATE_HOME': str(self.root/'state'),
            'HOME': str(self.root),
        })
        self.env.start()
        (self.root/'data/applications').mkdir(parents=True)

    def tearDown(self):
        self.env.stop(); self.temp.cleanup()

    def _wrap(self, name, extra=''):
        import launch_monitor as lm
        path = self.root/'data/applications'/f'{name}.desktop'
        path.write_text(f'[Desktop Entry]\nName={name}\nExec=/bin/true %U\n{extra}')
        return lm.wrap_desktop('appimage:'+name, path, 'appimage')

    def test_malformed_entry_does_not_abort_migration(self):
        import launch_monitor as lm
        spec = self._wrap('good')
        (self.root/'data/applications/broken.desktop').write_text('Name=no header\n')
        result = lm.migrate_standalone_launchers()
        self.assertNotIn('good', result['skipped'])

    def test_recovery_preserves_customized_launcher(self):
        import launch_monitor as lm
        spec = self._wrap('custom2', 'Icon=MY-ICON\n')
        path = Path(spec['desktop'])
        text = path.read_text().replace('Icon=MY-ICON', 'Icon=MY-CUSTOM-ICON')
        text += 'Comment=MY CUSTOM COMMENT\n'
        path.write_text(text)
        spec['desktop_hash'] = hashlib.sha256(path.read_bytes()).hexdigest()
        lm.update_registry('appimage:custom2', spec)
        (self.root/'data/appinstall/launchers.json').unlink()
        result = lm.migrate_standalone_launchers()
        self.assertIn('custom2', result['skipped'])
        self.assertIn('MY-CUSTOM-ICON', path.read_text())

    def test_non_dict_manifest_does_not_crash(self):
        import launch_monitor as lm
        manifest = self.root/'data/appinstall/bad.json'
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text('[]')
        path = self.root/'data/applications/bad.desktop'
        path.write_text('[Desktop Entry]\nName=Bad\nExec=/bin/true %U\n')
        spec = lm.wrap_desktop('appimage:bad', path, 'appimage', manifest=str(manifest))
        self.assertTrue(Path(spec['desktop']).is_file())


class NativeRemovalSafetyTests(unittest.TestCase):
    def test_all_native_removal_paths_detach_launchers(self):
        self.assertIn('pre_remove()', source('appinstall.install'))
        self.assertIn('detach-native-launchers.sh', source('appinstall.install'))
        self.assertIn('read -r user _ _ _ _ home _',
                      source('tools/detach_native_launchers.sh'))
        self.assertIn('%preun', source('packaging/appinstall.spec.in'))
        self.assertIn('detach-native-launchers.sh', source('packaging/appinstall.spec.in'))
        deb = source('tools/build_deb.sh')
        self.assertIn('prerm', deb)
        self.assertIn('detach-native-launchers.sh', deb)
        self.assertIn('detach_native_launchers.sh', source('PKGBUILD'))

    def test_container_state_writes_refuse_symlinks(self):
        from container_backend import Engine
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root/'unrelated'
            target.mkdir()
            (root/'data').symlink_to(target, target_is_directory=True)
            with patch.dict(os.environ, XDG_DATA_HOME=str(root/'data')), \
                    patch.object(os, 'geteuid', return_value=1000), \
                    self.assertRaises(OSError):
                Engine()
            self.assertEqual(list(target.iterdir()), [])

    def test_qml_menu_title_escapes_mnemonic(self):
        self.assertIn('Tools && diagnostics', source('manager_ui/main.qml'))

    def test_container_workflow_releases_its_lock(self):
        code = source('container_ui.py')
        self.assertIn('def _release_engine', code)
        self.assertIn('self._release_engine()', code)
        self.assertIn('pre_remove()', source('appinstall.install'))

    def test_deb_rpm_uninstall_checks_modified_launcher(self):
        code = source('diagnostics_core.py')
        self.assertIn("spec['format'] in ('deb','rpm')", code)
        self.assertIn("Application kept, but its edited desktop launcher", code)

    def test_manual_recheck_after_failed_install_is_allowed(self):
        qml = source('manager_qml.py')
        self.assertIn('failed_install = self._update_status in (', qml)
        widgets = source('manager.py')
        self.assertIn('failed_install = self.update_status.text() in (', widgets)

    def test_extracted_appimage_environment_is_restored(self):
        self.assertIn('Env=APPIMAGELAUNCHER_DISABLE=1',
                      source('launch_monitor.py'))

    def test_self_update_install_is_timeout_bounded(self):
        qml = source('manager_qml.py')
        self.assertIn("if operation not in ('check', 'install')", qml)
        self.assertIn("'Update installation failed: timeout'", qml)


if __name__ == '__main__':
    unittest.main()
