import importlib.util
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import launch_monitor as m
import diagnostics_core as core
import runtime_probe as probe

class MonitorTests(unittest.TestCase):
    def test_fresh_standalone_migration_leaves_no_container_state(self):
        apps = self.root/'data/applications'
        apps.mkdir(parents=True)
        (apps/'unrelated.desktop').write_text('[Desktop Entry]\nExec=/usr/bin/true\n')
        result = m.migrate_standalone_launchers()
        self.assertEqual(result, dict(migrated=[], skipped=[]))
        self.assertFalse((m.data_root()/'containers').exists())

    def test_default_runtime_follows_isolated_data_home(self):
        with patch.dict(os.environ, {'APPINSTALL_APP_RUNTIME': ''}):
            self.assertEqual(m.application_runtime_root(), self.root/'data/appinstall-apps')
            self.assertFalse(m.application_runtime_root().is_relative_to(m.data_root()))

    def test_native_flatpak_export_rejects_symlink(self):
        appid = 'org.example.Link'
        root = self.root/'data/flatpak/exports/share/applications'
        root.mkdir(parents=True)
        outside = self.root/'outside.desktop'
        outside.write_text('[Desktop Entry]\nExec=flatpak run org.example.Link\n')
        (root/f'{appid}.desktop').symlink_to(outside)
        self.assertIsNone(m.native_flatpak_export(appid))

    def test_native_flatpak_export_accepts_internal_symlink(self):
        appid = 'org.example.Internal'
        root = self.root/'data/flatpak'
        target = root/'app/org.example.Internal/current/active/export/share/applications'/f'{appid}.desktop'
        target.parent.mkdir(parents=True)
        target.write_text(f'[Desktop Entry]\nExec=flatpak run {appid}\n')
        (root/'exports/share/applications').mkdir(parents=True, exist_ok=True)
        (root/'exports/share/applications'/f'{appid}.desktop').symlink_to(target)
        self.assertEqual(m.native_flatpak_export(appid).name, f'{appid}.desktop')

    def test_adopt_flatpak_rejects_external_export_symlink(self):
        appid = 'org.example.External'
        root = self.root/'data'
        apps = root/'applications'; apps.mkdir(parents=True)
        outside = self.root/'outside.desktop'
        outside.write_text(f'[Desktop Entry]\nName=Outside\nExec=/usr/bin/flatpak run {appid}\n')
        exports = root/'flatpak/exports/share/applications'; exports.mkdir(parents=True)
        (exports/f'{appid}.desktop').symlink_to(outside)
        launcher = apps/f'{appid}.desktop'
        launcher.write_text(f'[Desktop Entry]\nName=Owned\nX-AppInstall-LaunchID=flatpak:{appid}\nExec=/usr/bin/flatpak run {appid}\n')
        m.update_registry(f'flatpak:{appid}', {'key':f'flatpak:{appid}', 'name':'Owned',
                                                'desktop':str(launcher), 'format':'flatpak',
                                                'appid':appid, 'native_flatpak':False,
                                                'desktop_hash':__import__('hashlib').sha256(launcher.read_bytes()).hexdigest()})
        m.adopt_flatpak(appid)
        self.assertFalse(launcher.is_symlink())
        self.assertTrue(launcher.read_text().startswith('[Desktop Entry]\nName=Owned'))

    def test_flatpak_exec_validation_rejects_unrelated_command(self):
        appid = 'org.example.Check'
        valid = f'/usr/bin/flatpak run {appid}'
        with self.fake_flatpak():
            self.assertEqual(m.flatpak_exec_argv(valid, appid)[0], '/usr/bin/flatpak')
        with patch.object(m.shutil, 'which', return_value='/usr/bin/flatpak'):
            with self.assertRaises(ValueError):
                m.flatpak_exec_argv('/tmp/evil/flatpak run '+appid, appid)
        with patch.object(m.shutil, 'which', return_value=None):
            with self.assertRaises(ValueError):
                m.flatpak_exec_argv('/usr/bin/flatpak run '+appid, appid)
        with self.fake_flatpak():
            with self.assertRaises(ValueError):
                m.flatpak_exec_argv('/bin/sh -c evil', appid)
            with self.assertRaises(ValueError):
                m.flatpak_exec_argv('/usr/bin/flatpak run org.example.Other', appid)
            with self.assertRaises(ValueError):
                m.flatpak_exec_argv('/usr/bin/flatpak /bin/sh '+appid, appid)

    def test_legacy_flatpak_wrapper_migrates_to_native_export(self):
        appid = 'org.example.Legacy'
        export = self.root/'data/flatpak/exports/share/applications'/f'{appid}.desktop'
        export.parent.mkdir(parents=True)
        export.write_text(f'[Desktop Entry]\nName=Native Export\nExec=flatpak run {appid}\n')
        path = self.root/'data/applications'/f'{appid}.desktop'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'[Desktop Entry]\nName=Legacy\nExec=flatpak run {appid}\n')
        m.wrap_desktop(f'flatpak:{appid}', path, 'flatpak', appid=appid,
                       command_override=f'/usr/bin/flatpak run {appid}')
        key = f'flatpak:{appid}'
        self.assertFalse(m.registry()[key].get('native_flatpak'))
        with self.fake_flatpak():
            result = m.migrate_flatpak_launchers()
        self.assertEqual(result['migrated'], ['Legacy'])
        self.assertTrue(path.is_symlink())
        self.assertEqual(path.resolve(), export.resolve())
        spec = m.registry()[key]
        self.assertTrue(spec['native_flatpak'])
        self.assertIn('flatpak run '+appid, spec['command'])
        export.write_text(f'[Desktop Entry]\nName=Upstream Update\nExec=flatpak run {appid}\n')
        self.assertIn('Upstream Update', path.read_text())

    def test_modified_flatpak_wrapper_is_not_migrated(self):
        appid = 'org.example.Modified'
        export = self.root/'data/flatpak/exports/share/applications'/f'{appid}.desktop'
        export.parent.mkdir(parents=True)
        export.write_text(f'[Desktop Entry]\nName=Native\nExec=flatpak run {appid}\n')
        path = self.root/'data/applications'/f'{appid}.desktop'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'[Desktop Entry]\nName=Legacy\nExec=flatpak run {appid}\n')
        m.wrap_desktop(f'flatpak:{appid}', path, 'flatpak', appid=appid,
                       command_override=f'/usr/bin/flatpak run {appid}')
        path.write_text(path.read_text()+'Comment=User edit\n')
        with self.fake_flatpak():
            result = m.migrate_flatpak_launchers()
        self.assertEqual(result['migrated'], [])
        self.assertFalse(path.is_symlink())
        self.assertIn('User edit', path.read_text())

    def test_flatpak_adoption_tracks_replacement_export(self):
        appid = 'org.example.App'
        apps = self.root/'data/applications'
        export = self.root/'data/flatpak/exports/share/applications'/f'{appid}.desktop'
        export.parent.mkdir(parents=True)
        apps.mkdir()
        path = apps/export.name
        export.write_text(f'[Desktop Entry]\nName=Example\nExec=flatpak run {appid}\n')
        path.symlink_to(export)
        with self.fake_flatpak():
            m.adopt_flatpak(appid)
        new = export.with_suffix('.new')
        new.write_text(f'[Desktop Entry]\nName=Updated\nExec=flatpak run {appid}\n')
        new.replace(export)
        self.assertTrue(path.is_symlink())
        self.assertEqual(m.desktop_values(path.read_text())['Name'], 'Updated')

    def test_detach_retry_is_idempotent(self):
        path = self.root/'retry.desktop'
        path.write_text('[Desktop Entry]\nName=Retry App\nExec=/bin/true %U\n')
        m.wrap_desktop('test:retry', path, 'test')
        first = m.restore_launchers(preserve_records=True)
        self.assertEqual(first['restored'], ['Retry App'])
        second = m.restore_launchers(preserve_records=True)
        self.assertEqual(second['skipped_modified'], [])

    def test_detach_preflights_all_launchers_before_writing(self):
        first = self.root/'first.desktop'
        second = self.root/'second.desktop'
        for entry in (first, second):
            entry.write_text(f'[Desktop Entry]\nName={entry.stem}\nExec=/bin/true\n')
            m.wrap_desktop('test:'+entry.stem, entry, 'test')
        original = first.read_bytes()
        second.write_bytes(second.read_bytes()+b'Comment=User customization\n')
        result = m.restore_launchers(preserve_records=True)
        self.assertEqual(result['skipped_modified'], ['second'])
        self.assertEqual(first.read_bytes(), original)

    def test_recovered_appimage_command_is_independent_of_the_manager(self):
        target = self.root/'app.AppImage'
        target.write_text('#!/bin/sh\nprintf ran >> "$MARK"\n')
        target.chmod(0o755)
        manifest = self.root/'data/appinstall/abc.json'
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text(json.dumps({'target': str(target), 'generation': '',
                                        'fallback': '', 'working_directory': ''}))
        path = self.root/'data/applications/app.desktop'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('[Desktop Entry]\nName=Recovered\n'
                        'Exec="/usr/bin/python3" "/removed/appimage_backend.py" --run "/removed/abc.json" %U\n'
                        'X-AppInstall-LaunchID=appimage:abc\n'
                        'X-AppInstall-Exec='+str(target)+'\n'
                        'X-AppInstall-Manifest='+str(manifest)+'\n')
        backup = m.state_root()/'launcher-backups'/hashlib.sha256(b'appimage:abc').hexdigest()
        backup.parent.mkdir(parents=True)
        backup.write_text(path.read_text())
        self.assertEqual(m.recover_registry_from_backups(), 1)
        spec = m.registry()['appimage:abc']
        self.assertNotIn('appimage_backend.py', spec['command'])
        self.assertEqual(spec['runtime']['target'], str(target))
        m.rewrite_launcher(spec)
        wrapper = Path(spec['standalone_launcher'])
        self.assertNotIn('appimage_backend.py', wrapper.read_text())
        (m.data_root()/'launchers.json').unlink()
        mark = self.root/'mark'
        result = subprocess.run([str(wrapper)], capture_output=True, text=True,
                                env=dict(os.environ, MARK=str(mark),
                                         APPIMAGE_EXTRACT_AND_RUN='1'))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(mark.read_text(), 'ran')

    def test_missing_registry_recovers_launchers_from_backups(self):
        path = self.root/'data/applications/lost.desktop'
        path.parent.mkdir(parents=True)
        path.write_text('[Desktop Entry]\nName=Lost App\nExec=/bin/true %U\n')
        m.wrap_desktop('test:lost', path, 'test')
        (m.data_root()/'launchers.json').unlink()
        result = m.restore_launchers(preserve_records=True)
        self.assertEqual(result['restored'], ['Lost App'])
        self.assertEqual(m.desktop_values(path.read_text())['Exec'], '/bin/true %U')

    def test_extracted_appimage_restores_runner_environment(self):
        root = self.root/'data/applications'
        root.mkdir(parents=True, exist_ok=True)
        path = root/'extracted.desktop'
        path.write_text('[Desktop Entry]\nName=Extracted\nExec=/bin/true %U\n')
        fallback = self.root/'Applications'/'appdir'
        fallback.mkdir(parents=True)
        (fallback/'AppRun').write_text('#!/bin/sh\nexit 0\n')
        manifest = self.root/'data/appinstall/extracted.json'
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text(json.dumps({'target': str(self.root/'app.AppImage'),
                                        'fallback': str(fallback), 'args': []}))
        m.wrap_desktop('appimage:extracted', path, 'appimage',
                       manifest=str(manifest))
        m.restore_launchers(preserve_records=True)
        text = path.read_text()
        self.assertIn('Env=APPDIR='+str(fallback), text)
        self.assertIn('Env=APPIMAGELAUNCHER_DISABLE=1', text)
        self.assertIn('Path='+str(fallback), text)

    def test_failed_monitored_launch_is_not_retried_automatically(self):
        spec = self.spec("import sys; sys.exit(7)")
        result = m.monitor(spec, notify=False, startup=0.5)
        self.assertIn(result['status'], ('failed', 'exited_after_startup_unverified'))
        self.assertEqual(len(m.history(spec['key'])), 1)

    def test_legacy_monitored_launcher_migrates_and_customized_is_skipped(self):
        import hashlib
        root = self.root/'data/applications'
        root.mkdir(parents=True, exist_ok=True)
        legacy = root/'legacy.desktop'
        legacy.write_text('[Desktop Entry]\nName=Legacy\nExec=/bin/echo LEGACY %U\n')
        spec = m.wrap_desktop('appimage:legacy', legacy, 'appimage')
        # Recreate the v1.10.0 direct-monitor Exec while keeping our hash.
        old_exec = ('Exec='+m.desktop_quote(sys.executable)+' '+
                    m.desktop_quote(ROOT/'launch_monitor.py')+
                    ' --launch "appimage:legacy" -- %U')
        text = '\n'.join(old_exec if l.startswith('Exec=') else l
                         for l in legacy.read_text().splitlines())+'\n'
        legacy.write_text(text)
        spec['desktop_hash'] = hashlib.sha256(legacy.read_bytes()).hexdigest()
        m.update_registry('appimage:legacy', spec)
        custom = root/'custom.desktop'
        custom.write_text('[Desktop Entry]\nName=Custom\nExec=/bin/echo CUSTOM %U\n')
        custom_spec = m.wrap_desktop('appimage:custom', custom, 'appimage')
        custom_exec = ('Exec='+m.desktop_quote(sys.executable)+' '+
                       m.desktop_quote(ROOT/'launch_monitor.py')+
                       ' --launch "appimage:custom" -- %U')
        custom_text = '\n'.join(custom_exec if l.startswith('Exec=') else l
                                for l in custom.read_text().splitlines())+'\n'
        custom.write_text(custom_text.replace('Name=Custom', 'Name=Renamed'))
        result = m.migrate_standalone_launchers()
        self.assertIn('Legacy', result['migrated'])
        self.assertIn('Custom', result['skipped'])
        self.assertIn('/launchers/', m.desktop_values(legacy.read_text())['Exec'])
        self.assertNotIn('/launchers/', m.desktop_values(custom.read_text())['Exec'])

    def test_incomplete_registry_record_does_not_abort_uninstall(self):
        path = self.root/'broken.desktop'
        path.write_text('[Desktop Entry]\nName=Broken\nExec=true\n')
        m.update_registry('test:broken', {'key': 'test:broken', 'name': 'Broken',
                                          'desktop': str(path), 'format': 'test'})
        result = m.restore_launchers(preserve_records=True)
        self.assertIn('Broken', result['skipped_modified'])
        self.assertTrue(path.exists())

    def test_migrate_flatpak_cli_flag(self):
        result = subprocess.run([sys.executable, str(ROOT/'launch_monitor.py'),
                                 '--migrate-flatpak'], capture_output=True, text=True,
                                env=dict(os.environ, XDG_DATA_HOME=str(self.root/'data'),
                                         XDG_STATE_HOME=str(self.root/'state')))
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_uninstall_does_not_rewrite_unrelated_export_hashes(self):
        first = self.spec(key='test:first')
        unrelated_path = self.root/'unrelated.desktop'
        unrelated_path.write_text('[Desktop Entry]\nName=Unrelated\nExec=true\n')
        containers = self.root/'data/appinstall/containers'
        containers.mkdir(parents=True, exist_ok=True)
        import hashlib as _h
        registry = {'deb:one': {'exports': [
            {'path': first['desktop'], 'sha256': _h.sha256(Path(first['desktop']).read_bytes()).hexdigest()},
            {'path': str(unrelated_path), 'sha256': _h.sha256(unrelated_path.read_bytes()).hexdigest()},
        ]}}
        (containers/'registry.json').write_text(json.dumps(registry))
        second_hash = registry['deb:one']['exports'][1]['sha256']
        m.restore_launchers(preserve_records=True)
        after = json.loads((containers/'registry.json').read_text())
        self.assertEqual(after['deb:one']['exports'][1]['sha256'], second_hash)

    def test_nonextracted_wrapper_explains_missing_fuse_after_manager_removal(self):
        target = self.root/'fuse.AppImage'
        target.write_text('#!/bin/sh\nexit 0\n')
        target.chmod(0o755)
        path = self.root/'fuse.desktop'
        path.write_text('[Desktop Entry]\nName=Fuse Example\nExec='+m.desktop_quote(target)+'\n')
        spec = m.wrap_desktop('appimage:fuse-example', path, 'appimage',
                              command_override=m.desktop_quote(target),
                              runtime=dict(target=str(target), generation='',
                                           appdir='', working_directory=''))
        wrapper = Path(spec['standalone_launcher'])
        # Remove the registry so the wrapper uses its independent fallback.
        (m.data_root()/'launchers.json').unlink()
        blocked = subprocess.run([str(wrapper)], capture_output=True, text=True,
                                 env=dict(os.environ, PATH='/nonexistent'))
        self.assertEqual(blocked.returncode, 1)
        self.assertIn('FUSE is unavailable', blocked.stderr)
        self.assertNotIn('Traceback', blocked.stderr)
        # An explicit override still allows extraction without a second launch.
        allowed = subprocess.run([str(wrapper)], capture_output=True, text=True,
                                 env=dict(os.environ, PATH='/nonexistent',
                                          APPIMAGE_EXTRACT_AND_RUN='1'))
        self.assertEqual(allowed.returncode, 0, allowed.stderr)

    @unittest.skipUnless(Path('/dev/fuse').exists(), 'FUSE device not available')
    def test_wrapper_accepts_fusermount3_without_fusermount(self):
        target = self.root/'fuse3.AppImage'
        target.write_text('#!/bin/sh\nexit 0\n')
        target.chmod(0o755)
        path = self.root/'fuse3.desktop'
        path.write_text('[Desktop Entry]\nName=Fuse3 Example\nExec='+m.desktop_quote(target)+'\n')
        spec = m.wrap_desktop('appimage:fuse3-example', path, 'appimage',
                              command_override=m.desktop_quote(target),
                              runtime=dict(target=str(target), generation='',
                                           appdir='', working_directory=''))
        wrapper = Path(spec['standalone_launcher'])
        self.assertIn('fusermount3', wrapper.read_text())
        self.assertIn('[ ! -r /dev/fuse ]', wrapper.read_text())
        (m.data_root()/'launchers.json').unlink()
        bindir = self.root/'bin'
        bindir.mkdir()
        helper = bindir/'fusermount3'
        helper.write_text('#!/bin/sh\nexit 0\n')
        helper.chmod(0o755)
        result = subprocess.run([str(wrapper)], capture_output=True, text=True,
                                env=dict(os.environ, PATH=str(bindir)))
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_uninstall_detaches_appimage_but_preserves_registry(self):
        target = self.root/'app.AppImage'
        target.write_text('#!/bin/sh\nexit 0\n')
        target.chmod(0o755)
        path = self.root/'app.desktop'
        path.write_text('[Desktop Entry]\nName=Example\nExec=python3 /removed/helper.py\n')
        m.wrap_desktop('appimage:example', path, 'appimage', command_override=m.desktop_quote(target))
        self.assertEqual(m.restore_launchers(preserve_records=True)['restored'], ['Example'])
        self.assertEqual(m.desktop_values(path.read_text())['Exec'], m.desktop_quote(target))
        self.assertIn('appimage:example', m.registry())
        subprocess.run([target], check=True)

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.environment=patch.dict(os.environ,{'XDG_DATA_HOME':str(self.root/'data'),'XDG_STATE_HOME':str(self.root/'state')})
        self.environment.start()
    def tearDown(self):self.environment.stop();self.temp.cleanup()

    def test_corrupt_registry_raises_actionable_guidance(self):
        # E-F5: a corrupt launchers.json yields clear repair guidance instead
        # of an opaque JSONDecodeError, and the file is left untouched.
        root = m.data_root()
        root.mkdir(parents=True, exist_ok=True)
        corrupt = root/'launchers.json'
        corrupt.write_text('{not json')
        with self.assertRaises(m.CorruptRegistryError) as caught:
            m.registry()
        self.assertIn('doctor', str(caught.exception))
        self.assertEqual(corrupt.read_text(), '{not json')
        with self.assertRaises(m.CorruptRegistryError):
            m.update_registry('test:key', {'key': 'test:key'})
        corrupt.write_text('[1,2,3]')
        with self.assertRaises(m.CorruptRegistryError):
            m.registry()
        corrupt.unlink()
        self.assertEqual(m.registry(), {})
    def fake_flatpak(self):
        """Flatpak is absent in CI; make Exec validation hermetic."""
        return patch.object(m.shutil, 'which', return_value='/usr/bin/flatpak')
    def spec(self,script="pass",key='test:example'):
        path=self.root/'example.desktop'
        path.write_text('[Desktop Entry]\nType=Application\nName=Example\nIcon=example\nCategories=Development;\nExec='+m.desktop_quote(sys.executable)+' -c '+m.desktop_quote(script)+' %U\n')
        return m.wrap_desktop(key,path,'test')
    def launch(self,script,**kwargs):return m.monitor(self.spec(script),notify=False,startup=.5,**kwargs)
    def test_freebuff_missing_library(self):
        result=self.launch("import sys;print('freebuff: error while loading shared libraries: libasound.so.2: cannot open shared object file',flush=True);sys.exit(127)")
        self.assertEqual(result['error']['category'],'dependency')
        self.assertEqual(result['error']['libraries'],['libasound.so.2'])
        self.assertEqual(result['exit_code'],127)
    def test_opencode_port_conflict(self):
        result=self.launch("import sys;print('Error: Managed service port 49374 on 127.0.0.1 is already in use by another process',flush=True);sys.exit(1)")
        self.assertEqual(result['error']['category'],'port');self.assertEqual(result['error']['port'],49374)
    def test_opencode_invalid_command(self):
        spec=self.spec();spec['command']='"broken';result=m.monitor(spec,notify=False)
        self.assertEqual(result['error']['category'],'launcher')
    def test_missing_executable(self):
        spec=self.spec();spec['command']='/not/a/real/application';result=m.monitor(spec,notify=False)
        self.assertEqual(result['error']['category'],'executable')
    def test_missing_desktop(self):
        spec=self.spec();Path(spec['desktop']).unlink();result=m.monitor(spec,notify=False)
        self.assertEqual(result['error']['category'],'launcher')
    def test_moved_managed_launcher_still_runs(self):
        """KDE desktop moves must not break a byte-identical owned launcher."""
        spec=self.spec()
        desktop=self.root/'Desktop';desktop.mkdir()
        moved=desktop/'Example.desktop'
        Path(spec['desktop']).replace(moved)
        with patch.dict(os.environ,{'XDG_DESKTOP_DIR':str(desktop)}):
            result=m.monitor(spec,notify=False,startup=.5)
            self.assertEqual(m.relocated_desktop_launcher(spec),moved)
        self.assertIsNone(result['error'])
        self.assertFalse(Path(spec['desktop']).exists())  # do not silently undo the move

    def test_modified_moved_launcher_is_not_trusted(self):
        spec=self.spec();desktop=self.root/'Desktop';desktop.mkdir()
        moved=desktop/'Example.desktop';Path(spec['desktop']).replace(moved)
        moved.write_text(moved.read_text()+'Comment=Modified outside AppInstall\n')
        with patch.dict(os.environ,{'XDG_DESKTOP_DIR':str(desktop)}):
            result=m.monitor(spec,notify=False,startup=.5)
        self.assertEqual(result['error']['category'],'launcher')

    def test_wrong_launch_id_moved_launcher_is_not_trusted(self):
        spec=self.spec();desktop=self.root/'Desktop';desktop.mkdir()
        moved=desktop/'Example.desktop';Path(spec['desktop']).replace(moved)
        moved.write_text(moved.read_text().replace(
            'X-AppInstall-LaunchID='+spec['key'],'X-AppInstall-LaunchID=unrelated'))
        spec['desktop_hash']=__import__('hashlib').sha256(moved.read_bytes()).hexdigest()
        with patch.dict(os.environ,{'XDG_DESKTOP_DIR':str(desktop)}):
            result=m.monitor(spec,notify=False,startup=.5)
        self.assertEqual(result['error']['category'],'launcher')

    def test_custom_xdg_desktop_location_is_recognized(self):
        spec=self.spec()
        desktop=self.root/'Custom Desktop';desktop.mkdir()
        moved=desktop/'Example.desktop';Path(spec['desktop']).replace(moved)
        config=self.root/'config';config.mkdir()
        (config/'user-dirs.dirs').write_text('XDG_DESKTOP_DIR="'+str(desktop)+'"\n')
        with patch.dict(os.environ,{'XDG_CONFIG_HOME':str(config)}):
            os.environ.pop('XDG_DESKTOP_DIR',None)
            result=m.monitor(spec,notify=False,startup=.5)
        self.assertIsNone(result['error'])

    def test_container_start_failure(self):
        spec=self.spec();spec.update(format='deb',container='missing',command='distrobox-enter -n missing -- example')
        with patch.object(m.shutil,'which',return_value='/usr/bin/tool'),patch.object(m.subprocess,'run',return_value=subprocess.CompletedProcess([],1)):
            result=m.monitor(spec,notify=False)
        self.assertEqual(result['error']['category'],'container')
    def test_immediate_crash(self):
        result=self.launch('import sys;sys.exit(42)')
        self.assertEqual(result['error']['category'],'crash');self.assertEqual(result['exit_code'],42)
    def test_clean_exit_is_not_failure(self):
        result=self.launch('pass')
        self.assertIsNone(result['error']);self.assertEqual(result['status'],'detached_or_exited_unverified')
    def test_background_child_is_not_failure(self):
        script="import subprocess,sys;subprocess.Popen([sys.executable,'-c','import time;time.sleep(.2)'])"
        result=self.launch(script)
        self.assertIsNone(result['error'])
    def test_surviving_process_not_assumed_usable(self):
        result=self.launch('import time;time.sleep(.65)')
        self.assertIsNone(result['error']);self.assertNotEqual(result['status'],'verified')
    def test_special_character_quoting_roundtrip(self):
        spec=self.spec()
        for value in ['/tmp/a b','/tmp/a "quote"','/tmp/a $dollar','/tmp/a `tick`','/tmp/a \\ slash','/tmp/a % percent','first\nsecond','a\tb']:
            self.assertEqual(m.expand_exec(m.desktop_quote(value),[],spec),[value])
    def test_appimage_environment_and_field_codes_preserved(self):
        manifest=self.root/'app.json';target=str(self.root/'a b.AppImage')
        manifest.write_text(json.dumps(dict(target=target,args=['LEGACY=ignored'],generation=str(self.root),desktop_exec='env APP_EXAMPLE="two words" AppRun --flag %U',working_directory=str(self.root))))
        path=self.root/'image.desktop';path.write_text('[Desktop Entry]\nName=Image\nExec=true\n')
        spec=m.wrap_appimage(path,manifest)
        self.assertEqual(m.expand_exec(spec['command'],['https://example.test'],spec),['env','APP_EXAMPLE=two words',target,'--flag','https://example.test'])
        self.assertEqual(spec['cwd'],str(self.root))
    def test_field_codes_and_spaces(self):
        spec=self.spec()
        spec['name']='Example App';spec['icon']='example';spec['source_desktop']='/a b/example.desktop'
        argv=m.expand_exec('env NAME="two words" "/opt/a b/app" --literal=%% %F %i %c %k',['file:///tmp/a%20b'],spec)
        self.assertEqual(argv,['env','NAME=two words','/opt/a b/app','--literal=%','/tmp/a b','--icon','example','Example App','/a b/example.desktop'])
    def test_working_directory_and_environment(self):
        script='import os;print(os.getcwd());print(os.environ["EXAMPLE_VAR"])'
        spec=self.spec(script);spec['cwd']=str(self.root);spec['command']='env EXAMPLE_VAR=hello '+spec['command']
        result=m.monitor(spec,notify=False,startup=.5)
        text=Path(result['log']).read_text();self.assertIn(str(self.root),text);self.assertIn('hello',text)
    def test_desktop_actions_and_metadata_preserved(self):
        path=self.root/'a.desktop';path.write_text('[Desktop Entry]\nType=Application\nName=Example\nIcon=example\nCategories=Development;\nExec=true %U\nPath=/missing\nTryExec=/missing\nActions=New;\n[Desktop Action New]\nName=New\nExec=true --new %u\n')
        spec=m.wrap_desktop('test:actions',path,'test')
        text=path.read_text();self.assertIn('Categories=Development;',text)
        import shlex
        exes=[line[5:] for line in text.splitlines() if line.startswith('Exec=')]
        self.assertEqual(len(exes),2)
        action_script=Path(shlex.split(exes[1])[0].strip('"'))
        self.assertIn('--action New', action_script.read_text())
        self.assertEqual(spec['cwd'],'/missing');self.assertIn('TryExec=/missing',text);self.assertEqual(spec['actions']['New'],'true --new %u')

    def test_upgrade_skips_stale_appimage_manifest_without_deleting_launcher(self):
        apps = m.data_root().parent / 'applications'
        apps.mkdir(parents=True)
        stale = apps / 'old-image.desktop'
        missing = m.data_root() / 'missing-manifest.json'
        original = ('[Desktop Entry]\nType=Application\nName=Old Image\n'
                    'Exec=/old/image.AppImage\nX-AppInstall-Manifest='+str(missing)+'\n')
        stale.write_text(original)
        messages = m.synchronize()
        self.assertEqual(stale.read_text(), original)
        self.assertFalse(missing.exists())
        self.assertEqual(m.registry(), {})
        self.assertEqual(len(messages), 1)
        self.assertIn('Skipped stale AppInstall launcher', messages[0])
        self.assertIn('No files were removed', messages[0])

    def test_reinstall_one_record(self):
        spec=self.spec();m.wrap_desktop(spec['key'],spec['desktop'],'test')
        self.assertEqual(len(m.registry()),1);self.assertEqual(len(list(self.root.glob('*.desktop'))),1)
    def test_launcher_repair_and_unrelated_protection(self):
        spec=self.spec();path=Path(spec['desktop']);path.unlink();core.repair_launcher(spec['key']);self.assertTrue(path.exists())
        path.write_text('[Desktop Entry]\nName=Other\nExec=true\n')
        with self.assertRaises(RuntimeError):core.repair_launcher(spec['key'])
        self.assertIn('Name=Other',path.read_text())
    def test_launcher_repair_rejects_dangling_symlink(self):
        spec = self.spec()
        path = Path(spec['desktop'])
        path.unlink()
        target = path.with_name('missing.desktop')
        path.symlink_to(target)
        with self.assertRaisesRegex(RuntimeError, 'symbolic link'):
            core.repair_launcher(spec['key'])
        self.assertEqual(path.readlink(), target)
        self.assertFalse(target.exists())

    def test_modified_managed_launcher_is_not_overwritten(self):
        spec=self.spec();path=Path(spec['desktop'])
        changed=path.read_text().replace('Name=Example','Name=User Changed Name');path.write_text(changed)
        with self.assertRaises(RuntimeError):core.repair_launcher(spec['key'])
        self.assertEqual(path.read_text(),changed)
    def test_unknown_dependency_has_no_automatic_repair(self):
        spec=self.spec();self.assertEqual(core.library_packages(spec['key']),[])
        with self.assertRaises(RuntimeError):core.dependency_plan(spec['key'])
    def dependency_failure(self):
        spec=self.spec(key='deb:example');spec.update(format='deb',container='debian-apps');m.update_registry(spec['key'],spec)
        attempt=m.new_attempt(spec);attempt.update(status='failed',error=m.failure('dependency','missing',libraries=['libasound.so.2']))
        m.atomic_json(attempt['file'],attempt);return spec
    def test_known_dependency_plan_and_explicit_repair(self):
        import container_backend
        from unittest.mock import MagicMock
        spec=self.dependency_failure();engine=MagicMock();engine.registry={'deb:example':dict(name='example',kind='deb',container='debian-apps')}
        engine.enter.return_value=b'Install official Debian libasound2t64'
        with patch.object(container_backend,'Engine',return_value=engine),patch.object(core,'start_container'):
            plan=core.dependency_plan(spec['key'])
            self.assertEqual(plan['packages'],['libasound2t64'])
            self.assertIn('--simulate',engine.enter.call_args.args[1])
            core.install_repair(spec['key'],plan)
            args=engine.enter.call_args.args[1]
            self.assertEqual(args[:2],['sudo','apt-get']);self.assertIn('--no-remove',args);self.assertEqual(args[-1],'libasound2t64')
    def test_changed_repair_evidence_rejected(self):
        spec=self.dependency_failure()
        with self.assertRaises(RuntimeError):core.install_repair(spec['key'],dict(packages=['untrusted-package'],format='deb'))
    def test_retry_container_does_not_create_or_elevate(self):
        spec=self.spec();spec['container']='debian-apps';m.update_registry(spec['key'],spec)
        with patch.object(m,'checked',return_value='') as checked:core.start_container(spec['key'])
        calls=[call.args[0] for call in checked.call_args_list]
        self.assertEqual(calls[0],['podman','container','exists','debian-apps'])
        self.assertNotIn('sudo',calls[1]);self.assertNotIn('create',calls[1])
    def test_reexport_uses_recorded_desktop(self):
        import container_backend
        from unittest.mock import MagicMock
        spec=self.spec();spec.update(format='deb',container='debian-apps');m.update_registry(spec['key'],spec)
        engine=MagicMock();info={'desktop':'/usr/share/applications/example.desktop'};engine.registry={spec['key']:info};engine.export.return_value=[]
        with patch.object(container_backend,'Engine',return_value=engine),patch.object(core,'start_container'):
            core.reexport(spec['key'])
        engine.export.assert_called_once_with(info,info['desktop'])
    def test_privacy_and_size(self):
        path=self.root/'output.log';log=m.SafeLog(path,['opaque-secret-value'])
        log.add('password="hello world" Authorization: Bearer abc123 https://x.test/?code=secret opaque-secret-value')
        text=path.read_text();self.assertNotIn('hello world',text);self.assertNotIn('abc123',text);self.assertNotIn('opaque-secret-value',text);self.assertNotIn('code=secret',text)
        log.add('a'*(m.LOG_BYTES*2));self.assertLessEqual(path.stat().st_size,m.LOG_BYTES)
        self.assertEqual(path.stat().st_mode&0o777,0o600)
    def test_environment_secret_redaction(self):
        with patch.dict(os.environ,{'EXAMPLE_API_TOKEN':'random-sensitive-value'}):
            result=self.launch('import os;print(os.environ["EXAMPLE_API_TOKEN"])')
        self.assertNotIn('random-sensitive-value',Path(result['log']).read_text())
    def test_error_notification_delivery(self):
        spec=self.spec();attempt=m.new_attempt(spec);attempt['error']=m.failure('crash','The application exited unexpectedly.')
        with patch.object(m.shutil,'which',return_value='/usr/bin/notify-send'),patch.object(m.subprocess,'run',return_value=subprocess.CompletedProcess([],0)) as run,patch.object(m.subprocess,'Popen') as popen:
            self.assertTrue(m.deliver_error(spec,attempt));self.assertIn('AppInstall launch failed',run.call_args.args[0]);self.assertTrue(popen.called)
    def test_history_is_ordered_by_launch_time_not_last_write(self):
        spec=self.spec();old=m.new_attempt(spec);new=m.new_attempt(spec)
        old['status']='exited_after_startup_unverified';m.atomic_json(old['file'],old)
        self.assertEqual(m.latest(spec['key'])['id'],new['id'])
    def test_rollback_restores_only_unmodified_managed_launchers(self):
        first=self.spec(key='test:first');second_path=self.root/'second.desktop'
        second_path.write_text('[Desktop Entry]\nName=Second\nExec=true\n')
        second=m.wrap_desktop('test:second',second_path,'test')
        changed=second_path.read_text().replace('Name=Second','Name=Modified');second_path.write_text(changed)
        result=m.restore_launchers()
        self.assertIn('Example',result['restored']);self.assertEqual(Path(first['desktop']).read_text(),first['original_text'])
        self.assertEqual(second_path.read_text(),changed);self.assertIn('test:second',m.registry())
    def test_documented_busy_port_is_observed_without_false_failure(self):
        spec=self.spec();spec['documented_ports']=[4096]
        with patch.object(m,'checked',return_value='State Local Address\nLISTEN 127.0.0.1:4096'),patch.object(m.shutil,'which',return_value='/usr/bin/ss'):
            notes=m.port_observations(spec)
        self.assertIn('4096',notes[0]);self.assertIn('no conflict is assumed',notes[0])
    def test_library_permission_error_is_not_a_missing_package(self):
        error=m.classify('error while loading shared libraries: libasound.so.2: Permission denied',127)
        self.assertEqual(error['category'],'permission');self.assertNotIn('libraries',error)
    def test_history_limit(self):
        spec=self.spec()
        for _ in range(m.HISTORY+3):m.new_attempt(spec)
        self.assertEqual(len(list((m.state_root()/'launches').rglob('*.json'))),m.HISTORY)
    def test_architecture_probe(self):
        file=self.root/'wrong';data=bytearray(64);data[:4]=b'\x7fELF';data[5]=1;data[18:20]=(183).to_bytes(2,'little');file.write_bytes(data);file.chmod(0o755)
        with patch.object(probe.platform,'machine',return_value='x86_64'):
            self.assertEqual(probe.inspect_runtime(dict(argv=[str(file)]))['category'],'architecture')
    def test_permission_probe(self):
        file=self.root/'not-executable';file.write_text('test');file.chmod(0o600)
        self.assertEqual(probe.inspect_runtime(dict(argv=[str(file)]))['category'],'permission')
    def test_required_environment_probe(self):
        self.assertEqual(probe.inspect_runtime(dict(argv=[sys.executable],required_env=['APPINSTALL_DEFINITELY_UNSET']))['category'],'environment')

if __name__=='__main__':unittest.main()
