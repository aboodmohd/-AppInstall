"""Transactional recovery (M4): journal discovery, process-kill fault
injection against SourceTransaction, and AppImage publish rollback.

Process death is simulated with os._exit in a real subprocess (the OS still
flushes page cache, so this proves journal recovery logic, not power-loss
durability; fsync ordering is by construction in the publish paths).
"""
import base64
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import recovery
import appimage_backend as backend
import launch_monitor


def fixture_appimage():
    runtime = bytes.fromhex('7f454c460201010000') + b'\x00\x41\x49\x02' + b'\x00' * 1000
    superblock = bytearray(128)
    superblock[:4] = b'hsqs'
    struct.pack_into('<I', superblock, 4, 1)
    struct.pack_into('<I', superblock, 12, 131072)
    struct.pack_into('<H', superblock, 20, 1)
    struct.pack_into('<H', superblock, 22, 17)
    struct.pack_into('<HH', superblock, 28, 4, 0)
    struct.pack_into('<Q', superblock, 40, len(superblock))
    struct.pack_into('<Q', superblock, 64, 96)
    struct.pack_into('<Q', superblock, 72, 96)
    return runtime + bytes(superblock)


VALID_PNG = base64.b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAIAAACQkWg2AAAAFklEQVR42mPQnXmGJMQwqmFUw/DVAAAYGZIQKxM24wAAAABJRU5ErkJggg==')


class JournalReportTests(unittest.TestCase):
    def test_empty_tree_is_healthy(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = recovery.journal_report(Path(tmp) / 'data', Path(tmp) / 'state',
                                              appimages_dir=Path(tmp) / 'apps')
            self.assertTrue(report['healthy'])
            self.assertEqual(report['journals'], [])

    def test_every_journal_kind_is_classified_without_mutation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / 'data' / 'appinstall'
            state = root / 'state'
            (data / '.source-update').mkdir(parents=True)
            (data / '.source-update' / 'journal.json').write_text('{"format": 2, "entries": []}')
            (data / '.source-update-quarantine').mkdir(parents=True)
            (data / '.source-update-quarantine' / 'journal-dead.json').write_text('{}')
            (data / 'containers').mkdir(parents=True)
            (data / 'containers' / 'pending-export.json').write_text('{broken')
            (data / 'containers' / 'registry.json').write_text(json.dumps(
                {'deb:x': {'status': 'installing'}, 'rpm:y': {'status': 'installed'}}))
            (data / 'containers' / 'export-quarantine-1').mkdir()
            (state / 'appinstall' / 'portable-update-pending').mkdir(parents=True)
            apps = root / 'Applications'
            (apps / '.appinstall-orphan').mkdir(parents=True)
            before = sorted(str(p) for p in root.rglob('*'))
            report = recovery.journal_report(root / 'data', state, appimages_dir=apps)
            after = sorted(str(p) for p in root.rglob('*'))
            self.assertEqual(before, after)  # read-only
            kinds = {(e['kind'], e['status']) for e in report['journals']}
            self.assertIn(('source-transaction', 'pending'), kinds)
            self.assertIn(('source-transaction-quarantine', 'quarantined'), kinds)
            self.assertIn(('container-export', 'corrupt'), kinds)
            self.assertIn(('container-registry', 'interrupted'), kinds)
            self.assertIn(('container-export-quarantine', 'quarantined'), kinds)
            self.assertIn(('portable-update', 'pending'), kinds)
            self.assertIn(('appimage-generation', 'possible-orphan'), kinds)
            self.assertFalse(report['healthy'])
            interrupted = next(e for e in report['journals'] if e['status'] == 'interrupted')
            self.assertEqual(interrupted['keys'], ['deb:x'])

    def test_referenced_generations_are_not_flagged_as_orphans(self):
        """Owner-physical-test regression: valid generations referenced by
        completed install manifests and launcher records must never be
        reported as possible-orphan; genuinely abandoned ones still are."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / 'data'
            state = root / 'state'
            apps = root / 'Applications'
            manifest_ref = apps / '.appinstall-manifest'
            target_ref = apps / '.appinstall-target'
            launcher_ref = apps / '.appinstall-launcher'
            abandoned = apps / '.appinstall-abandoned'
            for generation in (manifest_ref, target_ref, launcher_ref, abandoned):
                generation.mkdir(parents=True)

            (data / 'appinstall').mkdir(parents=True)
            # Completed install manifest naming the generation explicitly.
            (data / 'appinstall' / 'deadbeef.json').write_text(json.dumps({
                'target': str(manifest_ref / 'app.AppImage'),
                'generation': str(manifest_ref)}))
            # Completed install manifest whose target lives inside the
            # generation (no explicit generation field).
            (data / 'appinstall' / 'cafe.json').write_text(json.dumps({
                'target': str(target_ref / 'other.AppImage')}))
            # Launcher record whose managed desktop file mentions the path.
            desktop = root / 'org.example.Launcher.desktop'
            desktop.write_text(
                '[Desktop Entry]\nType=Application\n'
                f'Icon={launcher_ref / "icon.svg"}\n'
                f'Exec=AppRun --dir={launcher_ref} %U\n')
            (data / 'appinstall' / 'launchers.json').write_text(json.dumps({
                'appimage:deadbeef': {'key': 'appimage:deadbeef',
                                      'name': 'Launcher App', 'format': 'appimage',
                                      'desktop': str(desktop)}}))

            report = recovery.journal_report(data, state, appimages_dir=apps)
            orphans = [e['path'] for e in report['journals']
                       if e['kind'] == 'appimage-generation']
            self.assertEqual(orphans, [str(abandoned)])

    def test_orphan_scan_tolerates_unparseable_records(self):
        """A corrupt record must not crash the report or reference a
        generation; the read-only guarantee holds."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / 'data'
            apps = root / 'Applications'
            generation = apps / '.appinstall-corrupt-ref'
            generation.mkdir(parents=True)
            (data / 'appinstall').mkdir(parents=True)
            (data / 'appinstall' / 'broken.json').write_text('{not json')
            (data / 'appinstall' / 'launchers.json').write_text('{also broken')
            report = recovery.journal_report(data, root / 'state', appimages_dir=apps)
            orphans = [e['path'] for e in report['journals']
                       if e['kind'] == 'appimage-generation']
            self.assertEqual(orphans, [str(generation)])


class KilledTransactionRecoveryTests(unittest.TestCase):
    def test_os_exit_mid_publish_recovers_originals_byte_exact(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = root / 'state'
            target_a = root / 'a.txt'
            target_b = root / 'b.txt'
            target_a.write_text('original-a\n')
            target_b.write_text('original-b\n')
            child = (
                'import os, sys\n'
                'sys.path.insert(0, sys.argv[1])\n'
                'from source_transaction import SourceTransaction\n'
                'state, a, b = sys.argv[2], sys.argv[3], sys.argv[4]\n'
                'tx = SourceTransaction(state, [a, b])\n'
                'calls = []\n'
                'def dying_publish(stage, target):\n'
                '    os.replace(stage, target)\n'
                '    calls.append(target)\n'
                '    os._exit(77)\n'
                'tx._publish = dying_publish\n'
                'with tx:\n'
                '    tx.apply({a: (b"new-a\\n", 0o644), b: (b"new-b\\n", 0o644)})\n'
            )
            proc = subprocess.run(
                [sys.executable, '-c', child, str(ROOT), str(state),
                 str(target_a), str(target_b)],
                capture_output=True, text=True, timeout=60)
            self.assertEqual(proc.returncode, 77, proc.stderr)
            # One file was published before death; the journal must restore both.
            self.assertEqual(
                sorted([target_a.read_text(), target_b.read_text()]),
                ['new-a\n', 'original-b\n'])
            # Reopening the transaction recovers automatically.
            sys.path.insert(0, str(ROOT))
            from source_transaction import SourceTransaction
            with SourceTransaction(state, [target_a, target_b]):
                pass
            self.assertEqual(target_a.read_text(), 'original-a\n')
            self.assertEqual(target_b.read_text(), 'original-b\n')
            self.assertFalse((state / '.source-update' / 'journal.json').exists())


class AppImagePublishRollbackTests(unittest.TestCase):
    def _stub_preview(self):
        def preview(executable, scratch):
            extracted = Path(scratch) / 'squashfs-root'
            extracted.mkdir(parents=True)
            (extracted / 'AppRun').write_text('#!/bin/sh\n')
            (extracted / 'AppRun').chmod(0o755)
            (extracted / 'icon.png').write_bytes(VALID_PNG)
            (extracted / 'app.desktop').write_text(
                '[Desktop Entry]\nType=Application\nName=Recovery App\nExec=AppRun\nIcon=icon\n')
            return extracted
        return preview

    def test_wrap_failure_rolls_back_entry_manifest_and_generation(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / 'download.AppImage'
            source.write_bytes(fixture_appimage())
            destination = root / 'Applications'
            env = {'XDG_DATA_HOME': str(root / 'data'), 'XDG_STATE_HOME': str(root / 'state')}
            with patch.dict(os.environ, env), \
                    patch.object(backend, 'preview_contents', side_effect=self._stub_preview()), \
                    patch.object(backend, 'extracted_size', return_value=None), \
                    patch.object(launch_monitor, 'wrap_appimage',
                                 side_effect=RuntimeError('injected registry failure')):
                with self.assertRaises(RuntimeError):
                    backend.install(source, destination)
            self.assertTrue(source.exists())  # original never consumed
            self.assertFalse(destination.exists() and list(destination.iterdir()))
            apps_dir = root / 'data' / 'applications'
            self.assertFalse(apps_dir.exists() and list(apps_dir.glob('*.desktop')))
            state_dir = root / 'data' / 'appinstall'
            self.assertFalse(state_dir.exists() and list(state_dir.glob('*.json')))

    def test_corrupt_image_extracted_install_leaves_destination_clean(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / 'broken.AppImage'
            source.write_bytes(b'\x7fELF garbage with no squashfs payload ' * 40)
            destination = root / 'Applications'
            env = {'XDG_DATA_HOME': str(root / 'data'), 'XDG_STATE_HOME': str(root / 'state')}
            with patch.dict(os.environ, env), \
                    patch.object(backend, 'preview_contents',
                                 side_effect=backend.PreviewUnavailable('no payload')):
                with self.assertRaises(RuntimeError):
                    backend.install(source, destination, fallback=True)
            self.assertFalse(destination.exists() and list(destination.iterdir()))


if __name__ == '__main__':
    unittest.main()
