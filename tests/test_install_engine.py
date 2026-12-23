"""Unified install engine: content detection, passive inspection, planning,
and genuine AppImage/DEB lifecycles where host tools exist (M2)."""
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
import zipfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import install_engine as engine


def _tar(path, files, mode='w:gz'):
    with tarfile.open(path, mode) as archive:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            payload = data if isinstance(data, bytes) else data.encode()
            info.size = len(payload)
            info.mode = 0o755 if name.endswith('run.sh') else 0o644
            archive.addfile(info, io.BytesIO(payload))


class DetectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='appinstall-engine-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def write(self, name, data):
        target = self.root / name
        target.write_bytes(data)
        return target

    def test_magic_wins_over_misleading_extension(self):
        rpm_named_deb = self.write('lying.deb', b'\xed\xab\xee\xdb' + b'\x00' * 200)
        self.assertEqual(engine.detect(rpm_named_deb)['kind'], 'rpm')
        deb_named_rpm = self.write('lying.rpm', b'!<arch>\ndebian-binary/   1234567890  \x60\x0a2.0\n\x00')
        result = engine.detect(deb_named_rpm)
        self.assertEqual(result['kind'], 'deb')
        self.assertEqual(result['evidence'], 'ar-debian-binary')

    def test_flatpak_ref_detected_by_content_not_name(self):
        ref = self.write('notes.bin', b'[Flatpak Ref]\nName=org.example.App\nBranch=stable\n')
        self.assertEqual(engine.detect(ref)['kind'], 'flatpakref')

    def test_unknown_and_empty_are_rejected(self):
        with self.assertRaises(engine.UnknownFormatError):
            engine.detect(self.write('mystery.dat', b'\x01\x02\x03random'))
        with self.assertRaises(engine.UnknownFormatError):
            engine.detect(self.write('empty', b''))

    def test_portable_archive_detected_and_inspected_by_listing(self):
        archive = self.root / 'CoolApp.tar.gz'
        _tar(archive, {
            'coolapp/run.sh': '#!/bin/sh\necho hi\n',
            'coolapp/share/applications/coolapp.desktop':
                '[Desktop Entry]\nType=Application\nName=Cool App\nExec=run.sh\nIcon=coolapp\n',
            'coolapp/share/icons/hicolor/256x256/apps/coolapp.png': b'\x89PNG\r\n\x1a\n',
        })
        detection = engine.detect(archive)
        self.assertEqual(detection['kind'], 'portable-archive')
        info = engine.inspect(archive)
        self.assertEqual(info['name'], 'Cool App')
        self.assertIn('coolapp/run.sh', info['executables'])
        planned = engine.plan(archive)
        self.assertEqual(planned['backend'], 'portable-userspace')
        self.assertTrue(planned['mutating_supported'])
        self.assertIsNone(planned['blocked_until'])

    def test_arch_package_detected_by_pkginfo_listing(self):
        archive = self.root / 'cool-1.2-1-x86_64.pkg.tar.xz'
        _tar(archive, {
            '.PKGINFO': 'pkgname = cool\npkgver = 1.2\npkgrel = 1\narch = x86_64\ninstallsize = 4096\n',
            'usr/bin/cool': '#!/bin/sh\necho cool\n',
        }, mode='w:xz')
        self.assertEqual(engine.detect(archive)['kind'], 'arch-package')
        info = engine.inspect(archive)
        self.assertEqual(info['name'], 'cool')
        self.assertEqual(info['version'], '1.2-1')
        self.assertEqual(info['architecture'], 'x86_64')
        planned = engine.plan(archive)
        self.assertEqual(planned['backend'], 'native-arch-pacman')
        self.assertTrue(planned['mutating_supported'])
        self.assertIsNone(planned['blocked_until'])

    def test_own_portable_distribution_is_distinguished(self):
        archive = self.root / 'appinstall-9.9-portable.tar.gz'
        _tar(archive, {'appinstall': '#!/bin/sh\n', 'install-user.sh': '#!/bin/sh\n',
                       'manager_qml.py': '# code\n'})
        self.assertEqual(engine.detect(archive)['kind'], 'appinstall-portable')

    def test_renamed_arch_package_detected_by_content(self):
        # E-F13: a root-level .PKGINFO makes it an Arch package even when the
        # archive name does not end in .pkg.tar.{zst,xz}.
        archive = self.root / 'mystery-renamed.tar.gz'
        _tar(archive, {
            '.PKGINFO': 'pkgname = cool\npkgver = 1.2\npkgrel = 1\narch = x86_64\n',
            'usr/bin/cool': '#!/bin/sh\necho cool\n',
        }, mode='w:gz')
        self.assertEqual(engine.detect(archive)['kind'], 'arch-package')

    def test_archive_listing_is_memoised_and_invalidated(self):
        # E-F16: repeated listings of an unchanged archive are served from the
        # cache; a changed file (new size/mtime) invalidates it.
        engine._ARCHIVE_LISTING_CACHE.clear()
        archive = self.root / 'cached.tar.gz'
        _tar(archive, {'a/file.txt': 'one\n'}, mode='w:gz')
        first = engine.archive_members(archive)
        second = engine.archive_members(archive)
        self.assertIs(first, second)  # same cached object, no re-list
        time.sleep(0.01)
        _tar(archive, {'a/file.txt': 'two-longer\n', 'b/extra.txt': 'x\n'}, mode='w:gz')
        third = engine.archive_members(archive)
        self.assertIsNot(first, third)
        self.assertEqual(len(third), 2)
        engine._ARCHIVE_LISTING_CACHE.clear()

    def test_nested_pkginfo_decoy_is_not_an_arch_package(self):
        # E-F13: only a ROOT-level .PKGINFO counts; a nested decoy inside a
        # portable archive must not be mistaken for a privileged pacman payload.
        archive = self.root / 'decoy.tar.gz'
        _tar(archive, {
            'payload/.PKGINFO': 'pkgname = decoy\npkgver = 1.0\n',
            'payload/run.sh': '#!/bin/sh\necho hi\n',
        }, mode='w:gz')
        self.assertNotEqual(engine.detect(archive)['kind'], 'arch-package')

    def test_zip_symlink_member_is_flagged_not_followed(self):
        archive = self.root / 'linked.zip'
        with zipfile.ZipFile(archive, 'w') as bundle:
            link = zipfile.ZipInfo('coolapp/link')
            link.external_attr = 0o120777 << 16
            bundle.writestr(link, '/etc/passwd')
            bundle.writestr('coolapp/run.sh', '#!/bin/sh\n')
        info = engine.inspect(archive)
        self.assertTrue(any('Link member' in w for w in info['warnings']))

    def test_snap_and_script_are_inspection_only(self):
        snap = self.write('tool.snap', b'hsqs' + b'\x00' * 100)
        self.assertEqual(engine.detect(snap)['kind'], 'snap')
        planned = engine.plan(snap)
        self.assertFalse(planned['mutating_supported'])
        with self.assertRaises(RuntimeError):
            engine.install_file(snap, confirmer=lambda p: True)


class GenuineAppImageTests(unittest.TestCase):
    def setUp(self):
        if not shutil.which('mksquashfs') or not shutil.which('unsquashfs'):
            self.skipTest('squashfs-tools not available')
        self.temp = tempfile.TemporaryDirectory(prefix='appinstall-engine-img-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.home = self.root / 'home'
        for part in ('.local/share', '.local/state', '.config'):
            (self.home / part).mkdir(parents=True, exist_ok=True)
        env = patch.dict(os.environ, {
            'HOME': str(self.home),
            'XDG_DATA_HOME': str(self.home / '.local/share'),
            'XDG_STATE_HOME': str(self.home / '.local/state'),
            'XDG_CONFIG_HOME': str(self.home / '.config'),
            'QT_QPA_PLATFORM': 'offscreen',
        })
        env.start()
        self.addCleanup(env.stop)

    def make_appimage(self):
        appdir = self.root / 'Demo.AppDir'
        appdir.mkdir()
        (appdir / 'demo.desktop').write_text(
            '[Desktop Entry]\nType=Application\nName=Demo App\nExec=AppRun\nIcon=demo\n')
        shutil.copyfile(ROOT / 'appinstall-256.png', appdir / 'demo.png')
        runner = appdir / 'AppRun'
        runner.write_text('#!/bin/sh\nexit 0\n')
        runner.chmod(0o755)
        squashfs = self.root / 'demo.squashfs'
        subprocess.run(['mksquashfs', str(appdir), str(squashfs), '-no-progress',
                        '-all-time', '0', '-mkfs-time', '0'],
                       capture_output=True, check=True)
        image = self.root / 'Demo.AppImage'
        # Real AppImage type-2 prefix: ELF magic + 'AI' marker + type byte.
        with image.open('wb') as out:
            out.write(b'\x7fELF\x02\x01\x01\x00AI\x02' + b'\x00' * 504)
            out.write(squashfs.read_bytes())
        image.chmod(0o755)
        return image

    def test_detect_inspect_and_genuine_install_verify(self):
        image = self.make_appimage()
        self.assertEqual(engine.detect(image)['kind'], 'appimage')
        info = engine.inspect(image, preview=True)
        self.assertEqual(info['name'], 'Demo App')
        destination = self.root / 'Applications'
        outcome = engine.install_file(image, extract=True, install_dir=destination,
                                      confirmer=lambda planned: True)
        self.assertTrue(Path(outcome['desktop']).is_file())
        planned = engine.plan(image)
        self.assertEqual(planned['backend'], 'appimage')
        self.assertTrue(planned['mutating_supported'])

    def test_declined_confirmation_installs_nothing(self):
        image = self.make_appimage()
        destination = self.root / 'Applications'
        with self.assertRaises(engine.InstallationCancelled):
            engine.install_file(image, install_dir=destination,
                                confirmer=lambda planned: False)
        self.assertFalse(destination.exists() and any(destination.iterdir()))

    def test_cli_install_without_yes_refuses_without_tty(self):
        # E-F1: `install_engine.py --install X` with no --yes and no TTY must
        # refuse instead of installing silently.
        image = self.make_appimage()
        destination = self.root / 'Applications'
        with patch.object(sys.stdin, 'isatty', return_value=False), \
             patch.object(sys.stdout, 'isatty', return_value=False):
            code = engine.main(['--install', str(image)])
        self.assertEqual(code, 1)
        self.assertFalse(destination.exists() and any(destination.iterdir()))


class CliConfirmationTests(unittest.TestCase):
    def test_confirm_cli_refuses_without_tty(self):
        with patch.object(sys.stdin, 'isatty', return_value=False), \
             patch.object(sys.stdout, 'isatty', return_value=False):
            with self.assertRaises(engine.InstallationCancelled):
                engine._confirm_install_cli({'inspection': {'name': 'demo', 'kind': 'appimage'}})

    def test_confirm_cli_accepts_and_declines_on_tty(self):
        planned = {'inspection': {'name': 'demo', 'kind': 'appimage'}}
        with patch.object(sys.stdin, 'isatty', return_value=True), \
             patch.object(sys.stdout, 'isatty', return_value=True), \
             patch('builtins.input', return_value='y'):
            self.assertTrue(engine._confirm_install_cli(planned))
        with patch.object(sys.stdin, 'isatty', return_value=True), \
             patch.object(sys.stdout, 'isatty', return_value=True), \
             patch('builtins.input', return_value='n'):
            self.assertFalse(engine._confirm_install_cli(planned))

    def test_main_yes_auto_confirms_and_passes_confirm_plan(self):
        captured = {}

        def fake_install_file(path, **kwargs):
            captured.update(kwargs)
            return {'kind': 'appimage'}

        with patch.object(engine, 'install_file', side_effect=fake_install_file):
            self.assertEqual(engine.main(['--yes', '--install', 'demo.tar.gz']), 0)
        self.assertTrue(captured['confirm_plan'])
        self.assertTrue(captured['confirmer']({'inspection': {}}))

    def test_main_without_yes_uses_interactive_confirmer(self):
        captured = {}

        def fake_install_file(path, **kwargs):
            captured.update(kwargs)
            return {'kind': 'appimage'}

        with patch.object(engine, 'install_file', side_effect=fake_install_file), \
             patch.object(sys.stdin, 'isatty', return_value=False), \
             patch.object(sys.stdout, 'isatty', return_value=False):
            self.assertEqual(engine.main(['--install', 'demo.tar.gz']), 0)
        self.assertTrue(captured['confirm_plan'])
        self.assertIs(captured['confirmer'], engine._confirm_install_cli)
        with self.assertRaises(engine.InstallationCancelled):
            captured['confirmer']({'inspection': {'name': 'demo', 'kind': 'appimage'}})


class MemberReadTests(unittest.TestCase):
    """E-F4: the bsdtar member fallback must stream a bounded prefix, never
    buffer an attacker-sized member into RAM."""

    def test_bsdtar_member_read_is_bounded_and_reaps_process(self):
        limit = 1000
        huge = b'x' * (16 * 1024 * 1024)

        class FakeStdout:
            def __init__(self, data):
                self.data = data
                self.pos = 0
                self.total_read = 0
                self.closed = False

            def read(self, size):
                chunk = self.data[self.pos:self.pos + size]
                self.pos += len(chunk)
                self.total_read += len(chunk)
                return chunk

            def close(self):
                self.closed = True

        class FakeProc:
            def __init__(self, stdout):
                self.stdout = stdout
                self.killed = False

            def kill(self):
                self.killed = True

            def wait(self, timeout=None):
                return 0

        stdout = FakeStdout(huge)
        proc = FakeProc(stdout)
        with tempfile.TemporaryDirectory() as tmp:
            # Not a zip and not a tar, so _member_bytes falls through to bsdtar.
            path = Path(tmp) / 'not-a-tar.bin'
            path.write_bytes(b'\x00\x01\x02\x03')
            with patch.object(engine.subprocess, 'Popen', return_value=proc):
                data = engine._member_bytes(path, 'member', limit=limit)
        self.assertEqual(len(data), limit + 1)
        self.assertEqual(data, b'x' * (limit + 1))
        # Only the bounded prefix was pulled from the pipe, and the child was
        # killed, its stdout closed and it was reaped.
        self.assertLessEqual(stdout.total_read, limit + 1)
        self.assertTrue(stdout.closed)
        self.assertTrue(proc.killed)


class NativeDispatchTests(unittest.TestCase):
    """E-F3: the native deb/rpm dispatch must pass the real installed version,
    refuse downgrades, and never install with a blank installed version."""

    def test_native_installed_version_queries_manager(self):
        def result(code, text):
            return type('R', (), {'returncode': code, 'stdout': text})()
        with patch.object(engine.subprocess, 'run') as run:
            run.return_value = result(0, '2.0.0\n')
            self.assertEqual(engine._native_installed_version('deb', 'demo'), '2.0.0')
            run.return_value = result(0, '1.0-1\n')
            self.assertEqual(engine._native_installed_version('rpm', 'demo'), '1.0-1')
            run.return_value = result(1, '')
            self.assertEqual(engine._native_installed_version('deb', 'demo'), '')

    def test_downgrade_refused_for_deb(self):
        def result(code):
            return type('R', (), {'returncode': code})()
        with patch.object(engine.subprocess, 'run') as run:
            run.return_value = result(0)  # dpkg: version < installed
            with self.assertRaises(RuntimeError):
                engine._refuse_native_downgrade('deb', '1.0', '2.0')
            run.return_value = result(1)  # dpkg: version >= installed
            engine._refuse_native_downgrade('deb', '3.0', '2.0')
            engine._refuse_native_downgrade('deb', '1.0', '')

    def test_native_rpm_downgrade_refused(self):
        # Recheck 3: RPM compares via rpm.vercmp; '-1' (older) is refused.
        older = type('R', (), {'returncode': 0, 'stdout': '-1\n'})()
        with patch.object(engine.subprocess, 'run', return_value=older) as run:
            with self.assertRaises(RuntimeError):
                engine._refuse_native_downgrade('rpm', '1.0', '2.0')
        self.assertIn('vercmp', run.call_args.args[0][-1])

    def test_native_rpm_newer_version_allowed(self):
        newer = type('R', (), {'returncode': 0, 'stdout': '1\n'})()
        with patch.object(engine.subprocess, 'run', return_value=newer):
            engine._refuse_native_downgrade('rpm', '3.0', '2.0')  # no raise

    def test_native_rpm_malformed_version_skips_comparison(self):
        # The whitelist blocks injection; a malformed version skips rpm compare.
        with patch.object(engine.subprocess, 'run') as run:
            engine._refuse_native_downgrade('rpm', '1.0"); rm -rf /; echo "', '2.0')
        run.assert_not_called()

    def test_install_file_surfaces_duplicate_appimage_with_options(self):
        # E-F12: a duplicate AppImage is surfaced with the explicit options
        # (reinstall / cancel / intentional separate), and force is passed through.
        import contextlib
        import appimage_backend
        info = {'kind': 'appimage', 'file': '/tmp/x.AppImage', 'sha256': 'a' * 64,
                'size': 10, 'name': 'X'}
        planned = {'inspection': info, 'backend': 'appimage',
                   'mutating_supported': True, 'blocked_until': None}
        seen = {}

        def fake_install(*args, **kwargs):
            seen.update(kwargs)
            raise appimage_backend.DuplicateAppImage('X is already installed.',
                                                     same_content=True)

        @contextlib.contextmanager
        def fake_staged(*a, **k):
            yield '/tmp/staged'

        with patch.object(engine, 'plan', return_value=planned), \
             patch.object(engine, '_staged_package_copy', fake_staged), \
             patch.object(appimage_backend, 'install', side_effect=fake_install):
            with self.assertRaises(RuntimeError) as caught:
                engine.install_file('/tmp/x.AppImage', confirm_plan=False)
        self.assertIn('separate installation', str(caught.exception))
        self.assertFalse(seen.get('force'))
        seen.clear()
        with patch.object(engine, 'plan', return_value=planned), \
             patch.object(engine, '_staged_package_copy', fake_staged), \
             patch.object(appimage_backend, 'install', side_effect=fake_install):
            with self.assertRaises(RuntimeError):
                engine.install_file('/tmp/x.AppImage', confirm_plan=False, force=True)
        self.assertTrue(seen.get('force'))

    def _native_planned(self):
        info = {'kind': 'deb', 'name': 'demo', 'version': '1.0', 'file': '/tmp/x.deb',
                'sha256': 'a' * 64, 'size': 10}
        return {'inspection': info, 'backend': 'native-deb',
                'mutating_supported': True, 'blocked_until': None}

    def test_flatpak_probe_timeout_is_bounded(self):
        # E-F10: a hung `flatpak info` probe must not block the install; the
        # install proceeds and the uncertainty is surfaced as a warning.
        info = {'file': '/tmp/app.flatpak', 'kind': 'flatpak',
                'package_id': 'flatpak:org.example.App', 'version': '1.0',
                'sha256': 'a' * 64, 'size': 10}
        launched = []

        def fake_run(args, **kwargs):
            if list(args)[:2] == ['flatpak', 'info']:
                raise subprocess.TimeoutExpired(list(args), 60)
            return type('R', (), {'returncode': 0, 'stdout': '', 'stderr': ''})()

        def fake_flatpak(args, **kwargs):
            launched.append(list(args))

        import launch_monitor
        with patch.object(engine.subprocess, 'run', side_effect=fake_run), \
             patch.object(engine, '_flatpak_bundle_ref',
                          return_value='app/org.example.App/x86_64/stable'), \
             patch.object(engine, '_run_flatpak', side_effect=fake_flatpak), \
             patch.object(engine, '_verify'), \
             patch.object(launch_monitor, 'native_flatpak_export', return_value=None), \
             patch.object(launch_monitor, 'adopt_flatpak'):
            result = engine._install_flatpak_inner(info, 'flatpak')
        # _run_flatpak prepends 'flatpak', so the patched recorder sees the bare
        # subcommand ('install', ...).
        self.assertTrue(any(cmd[:1] == ['install'] for cmd in launched))
        self.assertTrue(any('refs in time' in warning for warning in result['warnings']))

    def test_native_install_blocks_downgrade_before_installing(self):
        import contextlib
        import native_backend

        @contextlib.contextmanager
        def fake_staged(*a, **k):
            yield '/tmp/staged-package'

        calls = []
        downgrade = type('R', (), {'returncode': 0})()  # dpkg: 1.0 < 2.0
        with patch.object(engine, 'plan', return_value=self._native_planned()), \
             patch.object(engine, '_native_installed_version', return_value='2.0'), \
             patch.object(engine.subprocess, 'run', return_value=downgrade), \
             patch.object(engine, '_staged_package_copy', fake_staged), \
             patch.object(engine, '_native_manager', return_value='apt-get'), \
             patch.object(engine, '_verify'), \
             patch.object(native_backend, 'install', side_effect=lambda i: calls.append(i)):
            with self.assertRaises(RuntimeError):
                engine.install_file('/tmp/x.deb')
        self.assertEqual(calls, [])

    def test_native_install_passes_installed_version(self):
        import contextlib
        import native_backend

        @contextlib.contextmanager
        def fake_staged(*a, **k):
            yield '/tmp/staged-package'

        captured = []

        def install(info):
            captured.append(info)

        not_downgrade = type('R', (), {'returncode': 1})()  # dpkg: 1.0 not < 0.9
        with patch.object(engine, 'plan', return_value=self._native_planned()), \
             patch.object(engine, '_native_installed_version', return_value='0.9'), \
             patch.object(engine.subprocess, 'run', return_value=not_downgrade), \
             patch.object(engine, '_staged_package_copy', fake_staged), \
             patch.object(engine, '_native_manager', return_value='apt-get'), \
             patch.object(engine, '_verify'), \
             patch.object(native_backend, 'install', side_effect=install):
            engine.install_file('/tmp/x.deb')
        self.assertEqual(len(captured), 1)
        self.assertEqual(captured[0]['installed'], '0.9')
        self.assertEqual(captured[0]['version'], '1.0')


class GenuineDebTests(unittest.TestCase):
    def setUp(self):
        if not shutil.which('dpkg-deb') or not shutil.which('bsdtar'):
            self.skipTest('dpkg-deb/bsdtar not available')
        self.temp = tempfile.TemporaryDirectory(prefix='appinstall-engine-deb-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        home = self.root / 'home'
        for part in ('.local/share', '.local/state', '.config'):
            (home / part).mkdir(parents=True, exist_ok=True)
        env = patch.dict(os.environ, {
            'HOME': str(home),
            'XDG_DATA_HOME': str(home / '.local/share'),
            'XDG_STATE_HOME': str(home / '.local/state'),
            'XDG_CONFIG_HOME': str(home / '.config'),
        })
        env.start()
        self.addCleanup(env.stop)

    def test_genuine_deb_inspection_and_plan(self):
        package = self.root / 'pkg'
        (package / 'DEBIAN').mkdir(parents=True)
        (package / 'usr/share/applications').mkdir(parents=True)
        (package / 'usr/bin').mkdir(parents=True)
        (package / 'DEBIAN/control').write_text(
            'Package: demoapp\nVersion: 1.2.3\nArchitecture: all\n'
            'Maintainer: Test\nDescription: Demo application\n')
        (package / 'usr/share/applications/demoapp.desktop').write_text(
            '[Desktop Entry]\nType=Application\nName=Demo App\nExec=demo\n')
        (package / 'usr/bin/demo').write_text('#!/bin/sh\necho demo\n')
        (package / 'usr/bin/demo').chmod(0o755)
        deb = self.root / 'demoapp_1.2.3_all.deb'
        subprocess.run(['dpkg-deb', '--build', str(package), str(deb)],
                       capture_output=True, check=True)
        # Misleading name must not matter: content decides.
        renamed = self.root / 'demoapp.rpm'
        shutil.copyfile(deb, renamed)
        self.assertEqual(engine.detect(renamed)['kind'], 'deb')
        info = engine.inspect(deb)
        self.assertEqual(info['name'], 'demoapp')
        self.assertEqual(info['application_name'], 'Demo App')
        self.assertEqual(info['version'], '1.2.3')
        self.assertEqual(info['package_id'], 'deb:demoapp')
        planned = engine.plan(deb)
        self.assertIn(planned['backend'], ('native-deb', 'container-deb'))
        self.assertTrue(planned['mutating_supported'])


if __name__ == '__main__':
    unittest.main()
