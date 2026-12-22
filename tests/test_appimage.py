import base64
import importlib.util
import contextlib
import errno
import io
import sys
import json
import os
import shlex
import struct
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('backend', Path(__file__).resolve().parents[1]/'appimage_backend.py')
backend = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backend)


def fixture_appimage():
    """Synthetic SquashFS v4 metadata for mocked-extraction tests."""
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


class AppImageTests(unittest.TestCase):
    def test_same_visible_name_preserves_each_payload(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            env = {'XDG_DATA_HOME': str(root/'data'), 'XDG_STATE_HOME': str(root/'state')}
            with patch.dict(os.environ, env), patch.object(
                    backend, 'preview_contents', side_effect=backend.PreviewUnavailable('fixture')):
                installed = []
                for contents in (b'publisher A, version 1', b'publisher A, version 2',
                                 b'publisher B, version 1'):
                    source = root/'Same Name.AppImage'
                    source.write_bytes(contents)
                    entry = backend.install(source, root/'Applications')
                    manifest = Path(backend.desktop(entry)['X-AppInstall-Manifest'])
                    target = Path(json.loads(manifest.read_text())['target'])
                    installed.append((entry, target, contents))
                self.assertEqual(len({entry for entry, _, _ in installed}), 3)
                for entry, target, contents in installed:
                    self.assertTrue(entry.is_file())
                    self.assertEqual(target.read_bytes(), contents)

    def test_preview_timeout_does_not_block_normal_install(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root/'large.AppImage'
            source.write_bytes(fixture_appimage())
            with patch.dict(os.environ, XDG_DATA_HOME=str(root/'data'), XDG_STATE_HOME=str(root/'state')), \
                 patch.object(backend, 'preview_contents',
                              side_effect=subprocess.TimeoutExpired('unsquashfs', 180)):
                self.assertTrue(backend.install(source, root/'Applications').is_file())

    def test_full_destination_fails_before_staging(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root/'large.AppImage'
            source.write_bytes(fixture_appimage())
            dest = root/'Applications'
            with patch.dict(os.environ, XDG_DATA_HOME=str(root/'data'), XDG_STATE_HOME=str(root/'state')), \
                 patch.object(backend.shutil, 'disk_usage', return_value=type('Disk', (), {'free': 0})()):
                with self.assertRaisesRegex(OSError, 'Not enough free space'):
                    backend.install(source, dest)
            self.assertFalse(list(dest.iterdir()))

    def test_squashfs_offset_skips_false_magic_in_runtime(self):
        """Mizuki/AnymeX runtimes: false magic at 194183; actual header at 944632."""
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'sample.AppImage'
            data = bytearray(944632)
            data[:4] = b'\x7fELF'
            data[8:11] = b'AI\x02'
            data[194183:194187] = b'hsqs'
            data.extend(fixture_appimage()[1013:])
            path.write_bytes(data)
            self.assertEqual(backend.squashfs_offset(path), 944632)

    def test_squashfs_offset_supports_runtime_over_one_megabyte(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'large-runtime.AppImage'
            offset = 1500000
            data = bytearray(offset)
            data[:4] = b'\x7fELF'
            data[8:11] = b'AI\x02'
            data.extend(fixture_appimage()[1013:])
            path.write_bytes(data)
            self.assertEqual(backend.squashfs_offset(path), offset)

    def test_squashfs_offset_across_chunk_boundary_and_rejects_magic_only(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'boundary.AppImage'
            data = bytearray(65534)
            data.extend(fixture_appimage()[1013:])
            path.write_bytes(data)
            self.assertEqual(backend.squashfs_offset(path), 65534)
            path.write_bytes(b'\x00' * 1000 + b'hsqs' + b'\x00' * 256)
            self.assertIsNone(backend.squashfs_offset(path))


    def test_install_coexistence_and_failure(self):
        # E-F12 redesign: identical content is detected as a duplicate, an
        # intentional separate installation requires force=True, and the
        # publication-atomicity / broken-image coverage is preserved.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root/'download.AppImage'
            # ELF stub + squashfs magic so passive preview locates the payload offset.
            source.write_bytes(fixture_appimage())
            destination = root/'Applications'
            themed_icon = root/'data/icons/hicolor/256x256/apps/icon.png'
            themed_icon.parent.mkdir(parents=True)
            themed_icon.write_bytes(b'existing user-owned themed icon')
            env = {'XDG_DATA_HOME':str(root/'data'), 'XDG_STATE_HOME':str(root/'state')}
            def extract(argv, **kwargs):
                # Stand-in for unsquashfs: passive unpack only, nothing spawns the image.
                self.assertNotIn('--appimage-extract', argv)
                appdir = Path(argv[argv.index('-d')+1])
                appdir.mkdir()
                (appdir/'AppRun').write_text('#!/bin/sh\n')
                (appdir/'AppRun').chmod(0o755)
                (appdir/'icon.png').write_bytes(base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAIAAACQkWg2AAAAFklEQVR42mPQnXmGJMQwqmFUw/DVAAAYGZIQKxM24wAAAABJRU5ErkJggg=='))
                (appdir/'app.desktop').write_text('[Desktop Entry]\nType=Application\nName=Example App\nExec=AppRun --example %U\nCategories=Entertainment;\nIcon=icon\n')
                return subprocess.CompletedProcess(argv,0,b'')
            passive = {'unsquashfs':'/usr/bin/unsquashfs'}
            with patch.dict(os.environ, env), patch.object(backend.shutil,'which',lambda name:passive.get(name) if name in passive else backend.shutil.which(name)), patch.object(backend,'extracted_size',return_value=None), patch.object(backend.subprocess,'run',side_effect=extract):
                backend.install(source,destination)
                entry = next((root/'data/applications').glob('*.desktop'))
                meta = backend.desktop(entry)
                info = json.loads(Path(meta['X-AppInstall-Manifest']).read_text())
                self.assertEqual(info['args'],['--example'])
                self.assertEqual(meta['Categories'],'AudioVideo;')
                self.assertEqual(Path(meta['Icon']).read_bytes(),base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAIAAACQkWg2AAAAFklEQVR42mPQnXmGJMQwqmFUw/DVAAAYGZIQKxM24wAAAABJRU5ErkJggg=='))
                self.assertEqual(themed_icon.read_bytes(),
                                 b'existing user-owned themed icon')
                self.assertTrue(source.exists())
                self.assertTrue(entry.name.startswith('appinstall-'))
                # E-F12: identical content is detected, not silently duplicated.
                with self.assertRaises(backend.DuplicateAppImage) as dup:
                    backend.install(source, destination)
                self.assertTrue(dup.exception.same_content)
                self.assertEqual(len(list(entry.parent.glob('*.desktop'))), 1)
                first = Path(info['generation'])
                # Intentional separate installation requires force=True.
                result = backend.install(source, destination, True, force=True)
                self.assertTrue(first.exists())
                self.assertNotEqual(result, entry)
                self.assertEqual(len(list(entry.parent.glob('*.desktop'))), 2)
                entry = result
                manifest = Path(backend.desktop(entry)['X-AppInstall-Manifest'])
                self.assertTrue(manifest.is_file())
                current = json.loads(manifest.read_text())
                self.assertTrue(Path(current['fallback'], 'AppRun').is_file())
                self.assertEqual(current['runtime_strategy'], 'extracted')
                before_entry, before_manifest = entry.read_bytes(), manifest.read_bytes()
                before_payload = Path(current['target']).read_bytes()
                generations = set(destination.iterdir())
                # Fail during publication, after replacing the manifest. The
                # old manifest, launcher and payload must survive together.
                real_replace = Path.replace
                def fail_launcher(path, target):
                    if path.parent == entry.parent and path.suffix == '.tmp':
                        raise OSError(errno.ENOSPC, 'simulated full filesystem')
                    return real_replace(path, target)
                with patch.object(Path, 'replace', fail_launcher):
                    with self.assertRaises(OSError):
                        backend.install(source, destination, force=True)
                self.assertEqual(entry.read_bytes(), before_entry)
                self.assertEqual(manifest.read_bytes(), before_manifest)
                self.assertEqual(Path(current['target']).read_bytes(), before_payload)
                self.assertEqual(set(destination.iterdir()), generations)
                # An extracted launch cannot silently accept unreadable contents.
                with patch.object(backend, 'extracted_size', return_value=None), \
                     patch.object(backend.subprocess, 'run', return_value=
                                  subprocess.CompletedProcess([], 1, b'broken image')):
                    with self.assertRaisesRegex(RuntimeError, 'Extracted launches require'):
                        backend.install(source, destination, True, force=True)
                self.assertEqual(entry.read_bytes(), before_entry)
                self.assertEqual(manifest.read_bytes(), before_manifest)
                self.assertEqual(Path(current['target']).read_bytes(), before_payload)
                self.assertEqual(set(destination.iterdir()), generations)

    def test_appimage_upgrade_identity_is_detected(self):
        # E-F12: a different build of the SAME application (same desktop-entry
        # identity, different content) is flagged as an upgrade, not merged and
        # not silently treated as a fresh unrelated app.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            destination = root/'Applications'
            env = {'XDG_DATA_HOME':str(root/'data'), 'XDG_STATE_HOME':str(root/'state')}
            first = root/'app-v1.AppImage'
            first.write_bytes(fixture_appimage())
            second = root/'app-v2.AppImage'
            second.write_bytes(fixture_appimage() + b'\x00trailing-v2')
            def extract(argv, **kwargs):
                appdir = Path(argv[argv.index('-d')+1])
                appdir.mkdir()
                (appdir/'AppRun').write_text('#!/bin/sh\n')
                (appdir/'AppRun').chmod(0o755)
                (appdir/'app.desktop').write_text('[Desktop Entry]\nType=Application\nName=Same App\nExec=AppRun %U\nStartupWMClass=SameApp\nIcon=icon\n')
                return subprocess.CompletedProcess(argv,0,b'')
            passive = {'unsquashfs':'/usr/bin/unsquashfs'}
            with patch.dict(os.environ, env), patch.object(backend.shutil,'which',lambda name:passive.get(name) if name in passive else backend.shutil.which(name)), patch.object(backend,'extracted_size',return_value=None), patch.object(backend.subprocess,'run',side_effect=extract):
                backend.install(first, destination)
                with self.assertRaises(backend.DuplicateAppImage) as dup:
                    backend.install(second, destination)
                self.assertTrue(dup.exception.is_upgrade)
                self.assertFalse(dup.exception.same_content)
                # Only the first installation exists; nothing was merged or deleted.
                self.assertEqual(len(list((root/'data/applications').glob('*.desktop'))), 1)

    def test_appimage_old_manifests_do_not_create_false_duplicates(self):
        # E-F12 backward compatibility: a pre-existing manifest without
        # source_sha256/app_identity never triggers identity dedup.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            state = root/'data/appinstall'
            state.mkdir(parents=True)
            (state/'legacy.json').write_text(json.dumps(
                {'name': 'Legacy App', 'version': '1.0', 'target': '/nowhere'}))
            self.assertIsNone(backend._find_appimage_duplicate(state, 'a'*64, 'b'*64))
    def test_passive_preview_failures_allow_normal_install(self):
        for error in (backend.PreviewUnavailable('no passive reader'),
                      RuntimeError('passive extraction failed')):
            with self.subTest(error=type(error).__name__), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                source = root / 'Example.AppImage'
                source.write_bytes(fixture_appimage())
                env = {'XDG_DATA_HOME': str(root / 'data'),
                       'XDG_STATE_HOME': str(root / 'state')}
                stdout, stderr = io.StringIO(), io.StringIO()
                with patch.dict(os.environ, env), \
                     patch.object(backend, 'preview_contents', side_effect=error), \
                     patch.object(backend, 'extracted_size', return_value=None), \
                     patch.object(backend.subprocess, 'run') as run, \
                     contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                    result = backend.install(source, root / 'Applications')
                run.assert_not_called()  # Never execute the image for preview.
                self.assertIsInstance(result, Path)
                self.assertTrue(result.is_file())
                self.assertEqual(stdout.getvalue(), '')
                self.assertIn('Detailed preview unavailable', stderr.getvalue())
                manifest = Path(backend.desktop(result)['X-AppInstall-Manifest'])
                info = json.loads(manifest.read_text())
                self.assertEqual(info['fallback'], '')
                self.assertEqual(info['runtime_strategy'], 'fuse')
                self.assertEqual(Path(info['target']).read_bytes(), source.read_bytes())

    def test_monitor_registration_failure_rolls_back_publication(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root/'Example.AppImage'
            source.write_bytes(fixture_appimage())
            dest = root/'Applications'
            env = {'XDG_DATA_HOME': str(root/'data'), 'XDG_STATE_HOME': str(root/'state')}
            import launch_monitor
            with patch.dict(os.environ, env), \
                 patch.object(backend, 'preview_contents',
                              side_effect=backend.PreviewUnavailable('fixture')), \
                 patch.object(launch_monitor, 'wrap_appimage',
                              side_effect=RuntimeError('registry failure')):
                with self.assertRaisesRegex(RuntimeError, 'registry failure'):
                    backend.install(source, dest)
            self.assertFalse(list((root/'data/applications').glob('*.desktop')))
            self.assertFalse(list((root/'data/appinstall').glob('*.json')))
            self.assertEqual(list(dest.iterdir()), [])

    def test_registry_read_failure_rolls_back_publication(self):
        with tempfile.TemporaryDirectory(prefix='appinstall registry read ') as temp:
            root = Path(temp)
            source = root / 'Example.AppImage'
            source.write_bytes(fixture_appimage())
            env = {'XDG_DATA_HOME': str(root / 'data'), 'XDG_STATE_HOME': str(root / 'state')}
            import launch_monitor
            with patch.dict(os.environ, env), \
                    patch.object(backend, 'preview_contents',
                                 side_effect=backend.PreviewUnavailable('fixture')), \
                    patch.object(backend.shutil, 'which', return_value=None), \
                    patch.object(launch_monitor, 'registry',
                                 side_effect=ValueError('corrupt registry')):
                with self.assertRaisesRegex(ValueError, 'corrupt registry'):
                    backend.install(source, root / 'Applications')
            self.assertFalse(list((root / 'data/applications').glob('*.desktop')))
            self.assertFalse(list((root / 'data/appinstall').glob('*.json')))
            self.assertEqual(list((root / 'Applications').iterdir()), [])

    def test_missing_probe_does_not_abort_appimage_install(self):
        script = (Path(backend.__file__).parent / 'appinstall').read_text()
        def function(name):
            start = script.index(name + '() {')
            return script[start:script.index('\n}', start) + 2]
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / 'Example.AppImage'
            source.write_bytes(b'\x7fELF' + b'\0' * 100)
            env = dict(os.environ, HOME=str(root), XDG_DATA_HOME=str(root / 'data'),
                       XDG_STATE_HOME=str(root / 'state'), APPS_DIR=str(root / 'data/applications'),
                       INSTALL_DIR=str(root / 'Applications'))
            harness = 'set -u\n' + function('desktop_key') + '\n' + function('install_appimage_pkg') + r'''
validate_appimage() { return 0; }
ldconfig() { return 1; }
progress_start() { :; }; progress_close() { :; }
have() { return 1; }
dialog_confirm() { return 1; }
notify_ok() { :; }
error_dialog() { printf '%s\n' "$1" >&2; }
install_appimage_pkg "$1"
echo "rc=$?"
'''
            result = subprocess.run(['bash', '-c', harness, str(root / 'appinstall'), str(source)],
                                    env=env, capture_output=True, text=True, timeout=20)
            self.assertNotIn('unbound variable', result.stderr)
            self.assertIn('rc=0', result.stdout)

    def test_failed_registration_restores_the_registry(self):
        with tempfile.TemporaryDirectory(prefix='appinstall registry ') as temp:
            root = Path(temp)
            source = root / 'Example App.AppImage'
            source.write_bytes(fixture_appimage())
            env = {'XDG_DATA_HOME': str(root / 'data'), 'XDG_STATE_HOME': str(root / 'state')}
            import launch_monitor
            with patch.dict(os.environ, env), \
                    patch.object(backend, 'preview_contents',
                                 side_effect=backend.PreviewUnavailable('no passive reader')), \
                    patch.object(launch_monitor, 'rewrite_launcher',
                                 side_effect=RuntimeError('registration failed')):
                with self.assertRaisesRegex(RuntimeError, 'registration failed'):
                    backend.install(source, root / 'Applications')
                self.assertEqual(launch_monitor.registry(), {})
                self.assertEqual(list((root / 'Applications').iterdir()), [])

    def test_cli_stdout_is_desktop_path_and_open_manifest_is_usable(self):
        with tempfile.TemporaryDirectory(prefix='appinstall cli ') as temp:
            root = Path(temp)
            source = root / 'Example App.AppImage'
            # No SquashFS: deterministic passive fallback without dependencies.
            source.write_bytes(b'\x7fELF' + b'\0' * 100)
            env = dict(os.environ, HOME=str(root),
                       XDG_DATA_HOME=str(root / 'data'), XDG_STATE_HOME=str(root / 'state'))
            result = subprocess.run(
                [sys.executable, str(Path(backend.__file__)), str(source), str(root / 'Applications')],
                env=env, capture_output=True, text=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(len(result.stdout.splitlines()), 1)
            entry = Path(result.stdout.strip())
            self.assertTrue(entry.is_file())
            manifest = backend.desktop(entry)['X-AppInstall-Manifest']
            info = json.loads(Path(manifest).read_text())
            with patch.object(backend.os, 'execvpe') as execute:
                backend.run(manifest, [])
            self.assertEqual(execute.call_args.args[0], info['target'])
            self.assertTrue(Path(info['target']).is_file())

    def test_shell_installer_passes_cli_manifest_to_open_action(self):
        script = (Path(backend.__file__).parent / 'appinstall').read_text()
        def function(name):
            start = script.index(name + '() {')
            return script[start:script.index('\n}', start) + 2]
        with tempfile.TemporaryDirectory(prefix='appinstall shell ') as temp:
            root = Path(temp)
            source = root / 'Example App.AppImage'
            source.write_bytes(b'\x7fELF' + b'\0' * 100)
            # Keep the compatibility verdict hermetic: the real probe depends
            # on this host's FUSE state. This stub answers only probe calls.
            bindir = root / 'bin'
            bindir.mkdir()
            (bindir / 'python3').write_text(
                '#!/bin/sh\ncase "$*" in\n'
                '  *fuse_probe.py*) case "$*" in *--strategy*) echo fuse ;; '
                '*--reason*) echo stubbed ;; esac; exit 0 ;;\n'
                'esac\nexec ' + sys.executable + ' "$@"\n')
            (bindir / 'python3').chmod(0o755)
            env = dict(os.environ, HOME=str(root), PATH=str(bindir) + ':' + os.environ['PATH'],
                       XDG_DATA_HOME=str(root / 'data'), XDG_STATE_HOME=str(root / 'state'),
                       INSTALL_DIR=str(root / 'Applications'), APPS_DIR=str(root / 'data/applications'),
                       OPEN_ARGS=str(root / 'open-args'), NOTICE=str(root / 'notice'),
                       NO_OPEN='0', ASSUME_YES='0')
            # Run the actual installer function and backend. Stub desktop UI,
            # database refresh and launch so no application is opened.
            harness = function('desktop_key') + '\n' + function('install_appimage_pkg') + r"""
validate_appimage() { return 0; }
ldconfig() { printf '%s\n' 'libfuse.so.2'; }
progress_start() { :; }
progress_close() { :; }
have() { return 1; }
dialog_confirm() { return 0; }
notify_ok() { printf '%s\n' "$1" > "$NOTICE"; }
error_dialog() { printf '%s\n' "$1" >&2; }
nohup() { printf '%s\n' "$@" > "$OPEN_ARGS"; }
install_appimage_pkg "$1"
result=$?
wait
exit "$result"
"""
            result = subprocess.run(
                ['bash', '-c', harness, str(Path(backend.__file__).parent / 'appinstall'), str(source)],
                env=env, capture_output=True, text=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stderr)
            args = (root / 'open-args').read_text().splitlines()
            self.assertEqual(args[:3], ['python3', str(Path(backend.__file__)), '--run'])
            self.assertEqual(len(args), 4)
            manifest = Path(args[3])
            self.assertTrue(manifest.is_file())
            self.assertTrue(Path(json.loads(manifest.read_text())['target']).is_file())
            self.assertIn('Installed Example App', (root / 'notice').read_text())

    def test_preserves_unrelated_launcher_and_appimage(self):
        """Existing AppImageLauncher payload belongs to the user, not AppInstall."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root/'new.AppImage'
            source.write_bytes(fixture_appimage())
            destination = root/'Applications'
            destination.mkdir()
            old_payload = destination/'previous.AppImage'
            old_payload.write_bytes(b'important previous version')
            apps = root/'data/applications'
            apps.mkdir(parents=True)
            legacy = apps/'appimagekit_previous.desktop'
            legacy.write_text(
                '[Desktop Entry]\nType=Application\nName=Example App\n'
                f'TryExec={old_payload}\nExec={old_payload}\n')
            env = {'XDG_DATA_HOME': str(root/'data'),
                   'XDG_STATE_HOME': str(root/'state')}

            def extract(argv, **kwargs):
                appdir = Path(argv[argv.index('-d') + 1])
                appdir.mkdir()
                (appdir/'AppRun').write_text('#!/bin/sh\n')
                (appdir/'app.desktop').write_text(
                    '[Desktop Entry]\nType=Application\nName=Example App\n'
                    'Exec=AppRun %U\n')
                return subprocess.CompletedProcess(argv, 0, b'')

            with patch.dict(os.environ, env), \
                 patch.object(backend.shutil, 'which',
                              lambda name: '/usr/bin/unsquashfs' if name == 'unsquashfs' else None), \
                 patch.object(backend, 'extracted_size', return_value=None), \
                     patch.object(backend.subprocess, 'run', side_effect=extract):
                backend.install(source, destination)
            self.assertTrue(legacy.exists())
            self.assertEqual(old_payload.read_bytes(), b'important previous version')
            backup = root/'data/appinstall/launcher-backups'/legacy.name
            self.assertFalse(backup.exists())

    def test_categories_and_identity(self):
        self.assertEqual(backend.categories('Development;IDE;'), 'Development;IDE;')
        self.assertEqual(backend.categories('Entertainment;'), 'AudioVideo;')
        self.assertEqual(backend.categories(''), 'Utility;')
        self.assertEqual(backend.app_name('Example (3.10.4)'), 'Example')

    def test_desktop_entry_includes_startup_wm_class(self):
        """Generated desktop entry includes StartupWMClass from embedded metadata."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root/'download.AppImage'
            source.write_bytes(fixture_appimage())
            destination = root/'Applications'
            env = {'XDG_DATA_HOME':str(root/'data'), 'XDG_STATE_HOME':str(root/'state')}
            def extract(argv, **kwargs):
                self.assertNotIn('--appimage-extract', argv)
                appdir = Path(argv[argv.index('-d')+1])
                appdir.mkdir()
                (appdir/'AppRun').write_text('#!/bin/sh\n')
                (appdir/'AppRun').chmod(0o755)
                (appdir/'app.desktop').write_text(
                    '[Desktop Entry]\nType=Application\nName=Example App\n'
                    'Exec=AppRun --example %U\nCategories=Entertainment;\nIcon=icon\n'
                    'StartupWMClass=example-app\n')
                return subprocess.CompletedProcess(argv,0,b'')
            passive = {'unsquashfs':'/usr/bin/unsquashfs'}
            with patch.dict(os.environ, env), patch.object(backend.shutil,'which',lambda name:passive.get(name) if name in passive else backend.shutil.which(name)), patch.object(backend,'extracted_size',return_value=None), patch.object(backend.subprocess,'run',side_effect=extract):
                backend.install(source,destination)
                entry = next((root/'data/applications').glob('*.desktop'))
                meta = backend.desktop(entry)
                self.assertEqual(meta.get('StartupWMClass'),'example-app')

    def test_embedded_multiline_metadata_cannot_inject_launcher_commands(self):
        """Continuation lines must not become executable desktop-file keys."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root/'download.AppImage'
            source.write_bytes(fixture_appimage())
            destination = root/'Applications'
            env = {'XDG_DATA_HOME': str(root/'data'),
                   'XDG_STATE_HOME': str(root/'state')}

            def extract(argv, **kwargs):
                appdir = Path(argv[argv.index('-d') + 1])
                appdir.mkdir()
                (appdir/'AppRun').write_text('#!/bin/sh\n')
                (appdir/'app.desktop').write_text(
                    '[Desktop Entry]\nType=Application\nName=Example App\n'
                    'Exec=AppRun %U\n'
                    'StartupWMClass=example\n'
                    ' Exec=/bin/false\n'
                    ' Actions=untrusted;\n'
                    'Comment=Description\n'
                    ' Exec=/bin/false\n')
                return subprocess.CompletedProcess(argv, 0, b'')

            with patch.dict(os.environ, env), \
                 patch.object(backend.shutil, 'which',
                              lambda name: '/usr/bin/unsquashfs' if name == 'unsquashfs' else None), \
                 patch.object(backend, 'extracted_size', return_value=None), \
                     patch.object(backend.subprocess, 'run', side_effect=extract):
                backend.install(source, destination)
            launcher = next((root/'data/applications').glob('*.desktop'))
            text = launcher.read_text()
            self.assertEqual(text.count('\nExec='), 1)
            self.assertEqual(text.count('\nActions='), 0)
            self.assertNotIn('\nExec=/bin/false', text)
            self.assertIn('StartupWMClass=example', text)
            exec_value = backend.desktop(launcher)['Exec']
            launcher_script = Path(shlex.split(exec_value)[0].strip('"'))
            self.assertTrue(launcher_script.is_file())
            self.assertIn('launch_monitor.py', launcher_script.read_text())
            self.assertIn('download.AppImage', launcher_script.read_text())

    def test_passive_metadata_ignores_symlinks_outside_appdir(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            appdir = base/'squashfs-root'
            appdir.mkdir()
            private = base/'private.desktop'
            private.write_text('[Desktop Entry]\nName=Do Not Read\n')
            (appdir/'external.desktop').symlink_to(private)
            (appdir/'safe.desktop').write_text('[Desktop Entry]\nName=Safe\n')
            self.assertEqual([p.name for p in backend.safe_desktop_files(appdir)],
                             ['safe.desktop'])
            # Invalid top-level metadata must not block a nested safe entry.
            (appdir/'safe.desktop').unlink()
            nested = appdir/'usr/share/applications'
            nested.mkdir(parents=True)
            (nested/'nested.desktop').write_text(
                '[Desktop Entry]\nType=Application\nName=Nested\n')
            self.assertEqual([p.name for p in backend.safe_desktop_files(appdir)],
                             ['nested.desktop'])

    def test_desktop_entry_includes_try_exec(self):
        """Generated desktop entry's TryExec is preserved through wrap_desktop."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root/'download.AppImage'
            source.write_bytes(fixture_appimage())
            destination = root/'Applications'
            env = {'XDG_DATA_HOME':str(root/'data'), 'XDG_STATE_HOME':str(root/'state')}
            def extract(argv, **kwargs):
                self.assertNotIn('--appimage-extract', argv)
                appdir = Path(argv[argv.index('-d')+1])
                appdir.mkdir()
                (appdir/'AppRun').write_text('#!/bin/sh\n')
                (appdir/'AppRun').chmod(0o755)
                (appdir/'app.desktop').write_text(
                    '[Desktop Entry]\nType=Application\nName=Example App\n'
                    'Exec=AppRun --example %U\nCategories=Entertainment;\nIcon=icon\n')
                return subprocess.CompletedProcess(argv,0,b'')
            passive = {'unsquashfs':'/usr/bin/unsquashfs'}
            with patch.dict(os.environ, env), patch.object(backend.shutil,'which',lambda name:passive.get(name) if name in passive else backend.shutil.which(name)), patch.object(backend,'extracted_size',return_value=None), patch.object(backend.subprocess,'run',side_effect=extract):
                backend.install(source,destination)
                entry = next((root/'data/applications').glob('*.desktop'))
                text = entry.read_text()
                # TryExec points to the staged image in the generation directory
                self.assertIn('TryExec=', text)
                self.assertIn('download.AppImage', text)

    def test_launch_without_interception(self):
        with tempfile.TemporaryDirectory() as temp:
            manifest = Path(temp)/'app.json'
            manifest.write_text(json.dumps(dict(target='/example/app',args=['--option'],fallback='')))
            with patch.object(backend.os,'execvpe') as execute:
                backend.run(manifest,['https://example.org'])
            command, argv, env = execute.call_args.args
            self.assertEqual(argv,['/example/app','--option','https://example.org'])
            self.assertEqual(env['APPIMAGELAUNCHER_DISABLE'],'1')

if __name__ == '__main__':
    unittest.main()
