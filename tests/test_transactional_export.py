import hashlib
import os
import json
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import container_backend as backend
import diagnostics_core
import launch_monitor


class TransactionalExportTests(unittest.TestCase):
    desktop = '/usr/share/applications/ai.opencode.desktop.desktop'
    source = (b'[Desktop Entry]\nType=Application\nName=OpenCode\n'
              b'Exec=/opt/OpenCode/ai.opencode --open %U\nIcon=ai.opencode\n'
              b'Actions=New;\n[Desktop Action New]\nName=New\n'
              b'Exec=/opt/OpenCode/ai.opencode --new %f\n')

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        env = patch.dict(os.environ, XDG_DATA_HOME=str(self.root/'data'),
                         XDG_STATE_HOME=str(self.root/'state'))
        env.start()
        self.addCleanup(env.stop)
        identity = patch.object(os, 'geteuid', return_value=1000)
        identity.start()
        self.addCleanup(identity.stop)
        container = patch.object(backend.Engine, '_export_container_id', return_value='a'*64)
        container.start()
        self.addCleanup(container.stop)
        self.info = dict(kind='rpm', name='opencode', container='fedora-apps',
                         version='2.4.3-1')
        self.engine = backend.Engine()
        self.addCleanup(self.engine.close)
        self.engine.enter = self.enter
        self.path = self.root/'data/applications'/('fedora-apps-'+Path(self.desktop).name)
        self.path.parent.mkdir(parents=True)

    def enter(self, info, args):
        if args[0] == 'readlink':
            return (args[-1]+'\n').encode()
        if args[:2] == ['rpm', '-q']:
            return b'2.4.3-1'
        if args[0] == 'rpm':
            return b'opencode\n'
        if args == ['cat', '--', self.desktop]:
            return self.source
        if args[0] == 'test':
            return b''
        self.fail(f'Unexpected container operation: {args}')

    def export(self):
        return self.engine.export(self.info, self.desktop)

    def test_export_preserves_commands_actions_and_unrelated_paths(self):
        wildcard = self.path.parent/'net.ffkkinos.Wildcard.desktop'
        wildcard.symlink_to('missing')
        icon = self.root/'data/icons/ai.opencode.png'
        icon.parent.mkdir()
        icon.write_bytes(b'shared')
        entry, = self.export()
        self.assertEqual(entry['sha256'], hashlib.sha256(self.path.read_bytes()).hexdigest())
        self.assertIn(' --open %U', self.path.read_text())
        self.assertIn(' --new %f', self.path.read_text())
        retry, = self.export()
        self.assertEqual(retry['path'], entry['path'])
        self.assertEqual(retry['sha256'], hashlib.sha256(self.path.read_bytes()).hexdigest())
        self.assertTrue(wildcard.is_symlink())
        self.assertEqual(icon.read_bytes(), b'shared')

    def test_preserves_legacy_launcher_even_when_command_matches(self):
        legacy = '[Desktop Entry]\nExec=/usr/bin/distrobox-enter -n fedora-apps -- /opt/OpenCode/ai.opencode --open %U\n'
        self.path.write_text(legacy)
        with self.assertRaisesRegex(RuntimeError, 'back up'):
            self.export()
        self.assertEqual(self.path.read_text(), legacy)

    def test_legacy_wrapper_migration_recovers_after_desktop_replacement(self):
        marker = '00000000-0000-4000-8000-000000000001'
        path, output, scripts, old, _ = self.engine._export_plan(
            self.info, self.desktop, self.source.decode(), marker, legacy=True)
        for wrapper, script in scripts.items():
            self.engine._publish_export(wrapper, script, None, 0o700)
        path.write_text(output)
        self.engine.registry[old['key']] = dict(
            self.info, desktop=self.desktop,
            exports=[dict(path=str(path), sha256=old['desktop_hash'])])
        self.engine.save()
        with patch.object(launch_monitor, 'update_registry', side_effect=OSError('interrupted')):
            with self.assertRaisesRegex(OSError, 'interrupted'):
                self.export()
        self.assertTrue(self.engine._export_journal.is_file())
        self.assertIn(str(launch_monitor.application_launchers_root()), path.read_text())
        self.engine._resume_export()
        self.assertFalse(self.engine._export_journal.exists())
        spec = launch_monitor.registry()[old['key']]
        self.assertTrue(Path(spec['standalone_launcher']).is_file())
        self.assertEqual(spec['desktop_hash'], hashlib.sha256(path.read_bytes()).hexdigest())
        self.assertEqual(self.export()[0]['sha256'], spec['desktop_hash'])

    def test_pending_v1102_export_recovers_before_migration(self):
        planner = self.engine._export_plan
        with patch.object(self.engine, '_export_plan',
                          side_effect=lambda *args, **kwargs: planner(*args, legacy=True)):
            with patch.object(launch_monitor, 'update_registry',
                              side_effect=OSError('old process interrupted')):
                with self.assertRaisesRegex(OSError, 'old process interrupted'):
                    self.export()
        self.assertIn(str(launch_monitor.data_root()/'launchers'), self.path.read_text())
        self.engine._resume_export()
        self.assertFalse(self.engine._export_journal.exists())
        self.export()
        self.assertIn(str(launch_monitor.application_launchers_root()), self.path.read_text())

    def test_missing_package_ownership_fails_closed(self):
        self.engine.enter = lambda *_: b''
        with self.assertRaisesRegex(RuntimeError, 'ownership'):
            self.export()
        self.assertFalse(self.path.exists())

    def test_replays_after_desktop_publication_when_registry_write_fails(self):
        with patch.object(launch_monitor, 'update_registry', side_effect=OSError('interrupted')):
            with self.assertRaises(OSError):
                self.export()
        self.assertTrue(self.path.is_file())
        self.engine.close()
        with patch.object(backend.Engine, 'enter', side_effect=self.enter):
            self.engine = backend.Engine()
        self.addCleanup(self.engine.close)
        self.assertEqual(self.engine.registry['rpm:opencode']['exports'][0]['path'], str(self.path))
        self.assertEqual(launch_monitor.registry()['rpm:opencode']['desktop'], str(self.path))

    def test_modified_owned_arguments_are_not_adopted(self):
        entry, = self.export()
        self.path.write_text(self.path.read_text().replace('--open', '--changed'))
        with self.assertRaisesRegex(RuntimeError, 'back up'):
            self.export()
        self.assertIn('--changed', self.path.read_text())
        self.assertEqual(self.engine.registry['rpm:opencode']['exports'], [entry])

    def test_foreign_executable_owner_is_refused(self):
        def enter(info, args):
            if args[0] == 'rpm' and args[-1] == '/opt/OpenCode/ai.opencode':
                return b'other-package\n'
            return self.enter(info, args)
        self.engine.enter = enter
        with self.assertRaisesRegex(RuntimeError, 'ownership'):
            self.export()
        self.assertFalse(self.path.exists())

    def test_dangling_destination_symlink_is_preserved(self):
        self.path.symlink_to('missing')
        with self.assertRaisesRegex(RuntimeError, 'Symbolic link'):
            self.export()
        self.assertTrue(self.path.is_symlink())

    def test_operation_lock_blocks_concurrent_exporter(self):
        with self.assertRaises(BlockingIOError):
            backend.Engine()

    def test_legacy_migration_does_not_read_records_while_export_lock_is_held(self):
        with patch.object(launch_monitor, '_migrate_standalone_launchers') as migrate:
            result = launch_monitor.migrate_standalone_launchers()
        migrate.assert_not_called()
        self.assertEqual(result['migrated'], [])

    def test_malformed_journal_does_not_write_destination(self):
        self.engine._export_journal.write_text('{"state": "prepared"}')
        with self.assertRaisesRegex(RuntimeError, 'Malformed export journal'):
            self.export()
        self.assertFalse(self.path.exists())

    def test_desktop_publication_failure_resumes_from_journal(self):
        publish = self.engine._publish_export

        def fail_on_desktop(path, *args):
            if path == self.path:
                raise OSError('publication interrupted')
            return publish(path, *args)

        with patch.object(self.engine, '_publish_export', side_effect=fail_on_desktop):
            with self.assertRaises(OSError):
                self.export()
        self.assertFalse(self.path.exists())
        self.engine.close()
        with patch.object(backend.Engine, 'enter', side_effect=self.enter):
            recovered = backend.Engine()
        self.addCleanup(recovered.close)
        self.assertTrue(self.path.exists())
        self.assertFalse(recovered._export_journal.exists())

    def test_uninstall_preserves_legacy_shared_icon(self):
        self.export()
        icon = self.root/'data/icons/ai.opencode.png'
        icon.parent.mkdir()
        icon.write_bytes(b'shared')
        self.engine.registry['rpm:opencode']['icons'] = [
            dict(path=str(icon), sha256=hashlib.sha256(b'shared').hexdigest())]
        self.engine.enter = lambda *_: b''
        self.engine.uninstall('rpm:opencode')
        self.assertEqual(icon.read_bytes(), b'shared')
        self.assertFalse(self.path.exists())

    def test_process_death_between_registry_writes(self):
        pid = os.fork()
        if pid == 0:
            try:
                self.engine.save = lambda: os._exit(73)
                self.export()
            finally:
                os._exit(74)
        _, status = os.waitpid(pid, 0)
        self.assertEqual(os.waitstatus_to_exitcode(status), 73)
        self.assertTrue(self.path.exists())
        self.assertIn('rpm:opencode', launch_monitor.registry())
        self.engine.close()
        with patch.object(backend.Engine, 'enter', side_effect=self.enter):
            recovered = backend.Engine()
        self.addCleanup(recovered.close)
        self.assertEqual(recovered.registry['rpm:opencode']['status'], 'installed')
        self.assertIn('rpm:opencode', launch_monitor.registry())
        self.assertFalse(recovered._export_journal.exists())

    def test_changed_package_version_blocks_replay(self):
        with patch.object(launch_monitor, 'update_registry', side_effect=OSError('interrupted')):
            with self.assertRaises(OSError):
                self.export()
        before = self.path.read_bytes()
        self.engine.close()
        with patch.object(backend.Engine, '_installed_version', return_value='3.0-1'):
            recovered = backend.Engine()
        self.addCleanup(recovered.close)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(launch_monitor.registry(), {})
        self.assertEqual(recovered.registry['rpm:opencode']['status'], 'needs-repair')
        self.assertTrue(Path(recovered.registry['rpm:opencode']['export_quarantine']).is_file())
        self.assertFalse(recovered._export_journal.exists())
        other = dict(self.info, name='other')
        recovered.registry['rpm:other'] = dict(other, exports=[])
        recovered.enter = lambda *_: b''
        recovered.uninstall('rpm:other')
        self.assertNotIn('rpm:other', recovered.registry)

    def test_manager_repair_uses_persisted_transaction_records(self):
        self.export()
        self.engine.close()
        with patch.object(backend.Engine, 'ensure') as ensure, \
                patch.object(backend.Engine, 'enter', side_effect=self.enter), \
                patch.object(diagnostics_core, 'start_container'):
            self.assertIn('healthy', diagnostics_core.repair_container('rpm:opencode'))
            self.assertEqual(ensure.call_args.args[0]['kind'], 'rpm')
            self.assertIn('re-exported', diagnostics_core.repair_export('rpm:opencode'))

    def test_synchronize_does_not_rewrite_transactional_launcher(self):
        self.export()
        spec = launch_monitor.registry()['rpm:opencode']
        script = Path(spec['standalone_launcher'])
        script.unlink()
        desktop = self.path.read_bytes()
        registry = self.engine.file.read_bytes()
        self.engine.close()
        launch_monitor.synchronize()
        self.assertEqual(launch_monitor.registry()['rpm:opencode'], spec)
        self.assertEqual(self.path.read_bytes(), desktop)
        self.assertEqual(self.engine.file.read_bytes(), registry)
        self.assertFalse(script.exists())

    def test_pending_destination_symlink_is_preserved_and_quarantined(self):
        with patch.object(self.engine, '_publish_export', side_effect=OSError('interrupted')):
            with self.assertRaises(OSError):
                self.export()
        self.path.symlink_to('missing')
        self.engine.close()
        with patch.object(backend.Engine, 'enter', side_effect=self.enter):
            recovered = backend.Engine()
        self.addCleanup(recovered.close)
        self.assertTrue(self.path.is_symlink())
        self.assertFalse(recovered._export_journal.exists())
        self.assertEqual(recovered.registry['rpm:opencode']['status'], 'needs-repair')

    def test_stale_replay_with_one_registry_written_withdraws_partial_record(self):
        launch_monitor.update_registry('rpm:other', {'name': 'Unrelated'})
        with patch.object(self.engine, 'save', side_effect=OSError('interrupted')):
            with self.assertRaises(OSError):
                self.export()
        self.assertIn('rpm:opencode', launch_monitor.registry())
        original = self.path.read_bytes()
        self.engine.close()
        with patch.object(backend.Engine, '_installed_version', return_value='3.0-1'):
            recovered = backend.Engine()
        recovered.close()
        reopened = backend.Engine()
        self.addCleanup(reopened.close)
        self.assertEqual(launch_monitor.registry(), {'rpm:other': {'name': 'Unrelated'}})
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(reopened.registry['rpm:opencode']['status'], 'needs-repair')

    def test_replay_rejection_before_launch_registry_write_keeps_committed_record(self):
        self.export()
        committed = launch_monitor.registry()['rpm:opencode']
        with patch.object(launch_monitor, 'update_registry', side_effect=OSError('interrupted')):
            with self.assertRaises(OSError):
                self.export()
        self.engine.close()
        with patch.object(backend.Engine, '_installed_version', return_value='3.0-1'):
            recovered = backend.Engine()
        self.addCleanup(recovered.close)
        self.assertEqual(launch_monitor.registry()['rpm:opencode'], committed)
        self.assertEqual(recovered.registry['rpm:opencode']['status'], 'needs-repair')

    def test_directory_at_pending_journal_is_quarantined_intact(self):
        pending = self.engine._export_journal
        pending.mkdir()
        (pending/'user-file').write_bytes(b'keep')
        self.engine.close()
        recovered = backend.Engine()
        self.addCleanup(recovered.close)
        copies = list(recovered.root.glob('export-quarantine-*/pending-export.json/user-file'))
        self.assertEqual([path.read_bytes() for path in copies], [b'keep'])
        self.assertFalse(pending.exists())
        recovered.registry['rpm:other'] = dict(self.info, name='other', exports=[])
        recovered.enter = lambda *_: b''
        recovered.uninstall('rpm:other')
        self.assertNotIn('rpm:other', recovered.registry)

    def test_working_directory_and_arguments_use_distrobox_1_8_exec_boundary(self):
        directory = self.root / """working dir é "double" 'single'"""
        directory.mkdir()
        source = ('[Desktop Entry]\nName=OpenCode\nType=Application\n'
                  f'Path={directory}\nExec={sys.executable} %U\n')
        _, desktop, scripts, spec, _ = backend.Engine._export_plan(
            self.info, self.desktop, source)
        self.assertIn(' %U\n', desktop)
        self.assertEqual(spec['cwd'], str(directory))
        self.assertNotIn('--workdir', spec['command'])

        # Distrobox 1.8.2.5 accepts -n NAME -- COMMAND, not --workdir.
        distrobox = self.root/'distrobox-enter'
        distrobox.write_text('#!/bin/sh\n'
                             '[ "$1" = -n ] && [ "$2" = fedora-apps ] && '
                             '[ "$3" = -- ] || { echo "Unsupported Distrobox option" >&2; exit 1; }\n'
                             'shift 3\nexec "$@"\n')
        distrobox.chmod(0o700)
        launcher = next(iter(scripts.values())).replace('/usr/bin/distrobox-enter', shlex.quote(str(distrobox)), 1)
        script = self.root/'standalone.sh'
        script.write_text(launcher)
        argv = ['-c', 'import json, os, sys; print(json.dumps([os.getcwd(), '
                'sys.argv[1:], os.environ["APPINSTALL_TEST_VALUE"]]))',
                'opencode://test/a%20b', 'spaced "argument"']
        env = dict(os.environ, APPINSTALL_TEST_VALUE='preserved')
        output = subprocess.check_output(['/bin/sh', str(script), *argv], env=env)
        self.assertEqual(json.loads(output), [str(directory), argv[2:], 'preserved'])
        directory.rmdir()
        result = subprocess.run(['/bin/sh', str(script), *argv], env=env, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b'cannot change directory', result.stderr)
        self.assertEqual(result.stdout, b'')
