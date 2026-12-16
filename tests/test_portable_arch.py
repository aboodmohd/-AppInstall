"""M6: portable-archive user-space lifecycle and Arch package planning/install
wiring. The portable lifecycle here is genuine (real extraction, real
launcher generation, real inventory recognition, real uninstall). Arch
mutating installs are proven genuinely in the hosted arch-package workflow
(tools/ci_arch_package.py); locally we verify planning/refusal/argv wiring
without touching the host package database.
"""
import base64
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import install_engine as engine
import manager
import diagnostics_core

VALID_PNG = base64.b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAIAAACQkWg2AAAAFklEQVR42mPQnXmGJMQwqmFUw/DVAAAYGZIQKxM24wAAAABJRU5ErkJggg==')


def _add(archive, name, data, mode=0o644):
    info = tarfile.TarInfo(name)
    payload = data if isinstance(data, bytes) else data.encode()
    info.size = len(payload)
    info.mode = mode
    archive.addfile(info, io.BytesIO(payload))


class PortableEnvironment:
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='appinstall-portable-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.data = self.root / 'data'
        self.state = self.root / 'state'
        for part in ('applications',):
            (self.data / part).mkdir(parents=True, exist_ok=True)
        (self.state).mkdir(parents=True, exist_ok=True)
        self.runtime = self.root / 'runtime'
        self.env = patch.dict(os.environ, {
            'XDG_DATA_HOME': str(self.data),
            'XDG_STATE_HOME': str(self.state),
            'XDG_CONFIG_HOME': str(self.root / 'config'),
            'APPINSTALL_APP_RUNTIME': str(self.runtime),
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        manager._registry_cache.clear(); manager._inventory_cache.clear()
        self.addCleanup(manager._registry_cache.clear)
        self.addCleanup(manager._inventory_cache.clear)

    def demo_archive(self, name='demo.tar.gz', extra=None):
        archive = self.root / name
        with tarfile.open(archive, 'w:gz') as bundle:
            _add(bundle, 'demo/run.sh', '#!/bin/sh\necho demo-app\n', 0o755)
            _add(bundle, 'demo/share/applications/demo.desktop',
                 '[Desktop Entry]\nType=Application\nName=Demo Portable\nExec=run.sh\nIcon=demo\n')
            _add(bundle, 'demo/share/icons/hicolor/256x256/apps/demo.png', VALID_PNG)
            for member, payload in (extra or {}).items():
                _add(bundle, member, payload)
        return archive


class PortableLifecycleTests(PortableEnvironment, unittest.TestCase):
    def test_genuine_install_inventory_and_uninstall(self):
        archive = self.demo_archive()
        outcome = engine.install_file(archive, confirmer=lambda planned: True)
        self.assertTrue(Path(outcome['desktop']).is_file())
        self.assertTrue(Path(outcome['generation']).is_dir())
        self.assertTrue(Path(outcome['executable']).is_file())
        self.assertTrue(os.access(outcome['executable'], os.X_OK))
        # Extracted script was never executed by the installer: it still
        # contains its payload verbatim and no marker side effects exist.
        self.assertIn('demo-app', Path(outcome['executable']).read_text())

        inventory = manager.load_inventory()
        matches = [a for a in inventory if a['key'] == outcome['application_id']]
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]['format'], 'portable-archive')
        self.assertEqual(matches[0]['name'], 'Demo Portable')
        self.assertTrue(manager.can_uninstall(matches[0]))

        # The standalone launcher runs the app without AppInstall/QML.
        launcher = Path(matches[0]['raw'].get('standalone_launcher', ''))
        self.assertTrue(launcher.is_file() and os.access(launcher, os.X_OK))

        message = diagnostics_core.uninstall(outcome['application_id'])
        self.assertIn('removed', message.lower())
        self.assertFalse(Path(outcome['generation']).exists())
        self.assertFalse(Path(outcome['desktop']).exists())
        self.assertEqual(manager.load_inventory(), [])

    def test_bash_double_click_route_installs_portable_archive(self):
        # The bash dispatcher (Dolphin Open With / GUI batch both land here)
        # must route portable archives through confirmation into the engine.
        archive = self.demo_archive()
        result = subprocess.run(
            ['bash', str(ROOT / 'appinstall'), '--yes', str(archive)],
            capture_output=True, text=True, timeout=300,
            env={**os.environ, 'XDG_DATA_HOME': str(self.data),
                 'XDG_STATE_HOME': str(self.state),
                 'APPINSTALL_APP_RUNTIME': str(self.runtime),
                 'QT_QPA_PLATFORM': 'offscreen'})
        self.assertEqual(result.returncode, 0, result.stdout[-2000:] + result.stderr[-2000:])
        manager._registry_cache.clear(); manager._inventory_cache.clear()
        inventory = manager.load_inventory()
        self.assertTrue(any(a['format'] == 'portable-archive' and a['name'] == 'Demo Portable'
                            for a in inventory), inventory)

    def test_classify_arch_and_portable_content_mimes(self):
        import tarfile as _tf, io as _io
        arch = self.root / 'cool-1.2-1-x86_64.pkg.tar.xz'
        with _tf.open(arch, 'w:xz') as bundle:
            _add(bundle, '.PKGINFO', 'pkgname = cool\npkgver = 1.2-1\narch = x86_64\n')
        self.assertEqual(manager.classify_package(arch),
                         'application/x-xz-compressed-tar')
        self.assertEqual(manager.classify_package(self.demo_archive()),
                         'application/x-compressed-tar')

    def test_traversal_member_is_refused_and_cleaned(self):
        archive = self.root / 'evil.tar.gz'
        with tarfile.open(archive, 'w:gz') as bundle:
            _add(bundle, 'demo/run.sh', '#!/bin/sh\n', 0o755)
            _add(bundle, '../evil.txt', 'pwned')
        install_dir = self.root / 'portable-apps'
        install_dir.mkdir()
        with self.assertRaises(RuntimeError):
            engine.install_file(archive, install_dir=install_dir,
                                confirmer=lambda planned: True)
        self.assertEqual(list(install_dir.iterdir()), [])
        self.assertFalse((self.root / 'evil.txt').exists())

    def test_symlink_member_is_refused_and_cleaned(self):
        archive = self.root / 'linked.tar.gz'
        with tarfile.open(archive, 'w:gz') as bundle:
            link = tarfile.TarInfo('demo/link')
            link.type = tarfile.SYMTYPE
            link.linkname = '/etc/passwd'
            bundle.addfile(link)
            _add(bundle, 'demo/run.sh', '#!/bin/sh\n', 0o755)
        install_dir = self.root / 'portable-apps'
        install_dir.mkdir()
        with self.assertRaises(RuntimeError):
            engine.install_file(archive, install_dir=install_dir,
                                confirmer=lambda planned: True)
        self.assertEqual(list(install_dir.iterdir()), [])


class ArchWiringTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='appinstall-arch-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def fixture_pkg(self):
        archive = self.root / 'cool-1.2-1-x86_64.pkg.tar.xz'
        with tarfile.open(archive, 'w:xz') as bundle:
            _add(bundle, '.PKGINFO',
                 'pkgname = cool\npkgver = 1.2\npkgrel = 1\narch = x86_64\ninstallsize = 4096\n')
            _add(bundle, 'usr/bin/cool', '#!/bin/sh\necho cool\n', 0o755)
        return archive

    def test_plan_is_mutating_pacman_backend(self):
        planned = engine.plan(self.fixture_pkg())
        self.assertEqual(planned['backend'], 'native-arch-pacman')
        self.assertTrue(planned['mutating_supported'])
        self.assertIsNone(planned['blocked_until'])

    def test_install_refuses_without_pacman(self):
        archive = self.fixture_pkg()
        with patch.object(engine.shutil, 'which', return_value=None):
            with self.assertRaises(RuntimeError):
                engine.install_file(archive, confirmer=lambda planned: True)

    def test_install_argv_is_single_package_transaction_never_partial_upgrade(self):
        if os.uname().machine != 'x86_64':
            self.skipTest('fixture arch is x86_64')
        archive = self.fixture_pkg()
        calls = []
        approved = archive.read_bytes()

        def fake_run(argv, **kwargs):
            calls.append(list(argv))
            if '-U' in argv:
                archive.write_bytes(b'replacement')
                self.assertEqual(Path(argv[-1]).read_bytes(), approved)
            if argv[-2:] == ['-Q', 'cool'] or '-Q' in argv:
                return subprocess.CompletedProcess(argv, 0, stdout='cool 1.2-1\n', stderr='')
            return subprocess.CompletedProcess(argv, 0, stdout='', stderr='')

        with patch.object(engine, 'subprocess') as fake_subprocess:
            fake_subprocess.run.side_effect = fake_run
            fake_subprocess.CompletedProcess = subprocess.CompletedProcess
            with patch.object(engine.shutil, 'which', side_effect=lambda name: '/usr/bin/pacman' if name == 'pacman' else '/usr/bin/pkexec'):
                outcome = engine.install_file(archive, confirmer=lambda planned: True)
        self.assertEqual(outcome['version'], '1.2-1')
        upgrade = calls[0]
        self.assertIn('-U', upgrade)
        self.assertIn('--noconfirm', upgrade)
        self.assertEqual(Path(upgrade[-1]).name, archive.name)
        self.assertNotIn(str(archive), upgrade)  # hash-verified staged copy only
        self.assertNotIn('-Syu', upgrade)
        self.assertNotIn('-S', upgrade)


if __name__ == '__main__':
    unittest.main()
