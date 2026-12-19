"""Unified identity (M3): canonical fields, per-field registry merge,
desktop-entry authority fills, and validated local icons."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import manager
import catalog_artwork as artwork


class IconValidationPolicyTests(unittest.TestCase):
    def test_png_svg_xpm_and_garbage(self):
        png = (ROOT / 'appinstall-256.png').read_bytes()
        self.assertTrue(artwork.valid_icon_bytes(png))
        self.assertTrue(artwork.valid_icon_bytes(
            b'<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16"><rect width="16" height="16"/></svg>'))
        self.assertFalse(artwork.valid_icon_bytes(
            b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'))
        self.assertFalse(artwork.valid_icon_bytes(
            b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"></svg>'))
        self.assertTrue(artwork.valid_icon_bytes(b'/* XPM */\nstatic char *x[] = {"1 1 1 1", "a c #000000"};'))
        self.assertFalse(artwork.valid_icon_bytes(b'not an image at all'))
        self.assertFalse(artwork.valid_icon_bytes(png[:40]))


class IdentityRecordTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='appinstall-identity-')
        self.addCleanup(self.temp.cleanup)
        self.data = Path(self.temp.name) / 'data'
        self.desktop = self.data / 'applications' / 'appinstall-x.desktop'
        self.desktop.parent.mkdir(parents=True)
        self.desktop.write_text(
            '[Desktop Entry]\nType=Application\nName=Desktop Name\nExec=/bin/true\n'
            'Icon=themed-icon-name\nComment=A desktop comment\n')
        # Icon validation trusts only files inside the allowed metadata
        # roots; keep the record's icons inside the disposable data root.
        self.env = patch.dict(os.environ, {'XDG_DATA_HOME': str(self.data)})
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_deb_identity_fields_from_record(self):
        raw = {'key': 'deb:demo', 'name': 'demo', 'format': 'deb', 'kind': 'deb',
               'version': '1.2', 'architecture': 'amd64', 'status': 'installed',
               'container': 'debian-apps', 'image': 'docker.io/library/debian:13',
               'desktop': str(self.desktop), 'installed_at': '2026-01-02'}
        record = manager.build_app_record('deb:demo', raw, 'container-registry')
        self.assertEqual(record['architecture'], 'amd64')
        self.assertEqual(record['component_id'], 'demo')
        self.assertEqual(record['scope'], 'user')
        self.assertEqual(record['owner'], 'appinstall-managed')
        self.assertEqual(record['update_source'], 'docker.io/library/debian:13')
        self.assertEqual(record['install_date'], '2026-01-02')

    def test_desktop_entry_fills_missing_name_icon_comment(self):
        raw = {'key': 'appimage:thing', 'format': 'appimage',
               'desktop': str(self.desktop), 'command': '/bin/true',
               'desktop_hash': hashlib.sha256(self.desktop.read_bytes()).hexdigest()}
        record = manager.build_app_record('appimage:thing', raw, 'launch-monitor')
        self.assertEqual(record['name'], 'Desktop Name')
        self.assertEqual(record['icon_name'], 'themed-icon-name')
        self.assertEqual(record['description'], 'A desktop comment')

    def test_invalid_icon_file_is_flagged_valid_one_passes(self):
        bad = self.data / 'bad.png'
        bad.write_bytes(b'\x89PNG garbage garbage garbage')
        raw = {'key': 'appimage:x', 'format': 'appimage', 'name': 'X',
               'desktop': str(self.desktop), 'icon': str(bad)}
        record = manager.build_app_record('appimage:x', raw, 'launch-monitor')
        self.assertFalse(record['icon_valid'])
        self.assertIn('invalid icon', record['problems'])

        good = self.data / 'good.png'
        shutil.copyfile(ROOT / 'appinstall-256.png', good)
        raw['icon'] = str(good)
        record = manager.build_app_record('appimage:x', raw, 'launch-monitor')
        self.assertTrue(record['icon_valid'])
        self.assertNotIn('invalid icon', record['problems'])

    def test_symlink_icon_inside_the_data_root_is_not_flagged(self):
        """Flatpak legitimately exports icons as symlinks. A link to a valid
        icon inside the allowed data root must not raise the invalid-icon
        problem; only the resolved target's bytes are validated."""
        real = self.data / 'real-icon.png'
        shutil.copyfile(ROOT / 'appinstall-256.png', real)
        link = self.data / 'link-icon.png'
        link.symlink_to(real)
        raw = {'key': 'appimage:x', 'format': 'appimage', 'name': 'X',
               'desktop': str(self.desktop), 'icon': str(link)}
        record = manager.build_app_record('appimage:x', raw, 'launch-monitor')
        self.assertTrue(record['icon_valid'])
        self.assertNotIn('invalid icon', record['problems'])

    def test_symlink_icon_escaping_the_allowed_roots_is_flagged(self):
        outside = tempfile.TemporaryDirectory(prefix='appinstall-outside-')
        self.addCleanup(outside.cleanup)
        foreign = Path(outside.name) / 'out.png'
        shutil.copyfile(ROOT / 'appinstall-256.png', foreign)
        link = self.data / 'escape-icon.png'
        link.symlink_to(foreign)
        raw = {'key': 'appimage:x', 'format': 'appimage', 'name': 'X',
               'desktop': str(self.desktop), 'icon': str(link)}
        record = manager.build_app_record('appimage:x', raw, 'launch-monitor')
        self.assertFalse(record['icon_valid'])
        self.assertIn('invalid icon', record['problems'])

    def test_flatpak_identity_fields(self):
        raw = {'key': 'flatpak:org.example.App', 'format': 'flatpak',
               'appid': 'org.example.App', 'name': 'Example',
               'desktop': str(self.desktop)}
        with patch.object(manager, '_flatpak_installed', return_value=True):
            record = manager.build_app_record('flatpak:org.example.App', raw, 'launch-monitor')
        self.assertEqual(record['component_id'], 'org.example.App')
        self.assertEqual(record['owner'], 'flatpak')


class RegistryMergeTests(unittest.TestCase):
    def test_launch_fields_fill_gaps_container_wins_conflicts(self):
        with tempfile.TemporaryDirectory(prefix='appinstall-merge-') as tmp:
            data = Path(tmp) / 'data'
            desktop = data / 'applications' / 'appinstall-x.desktop'
            desktop.parent.mkdir(parents=True)
            desktop.write_text('[Desktop Entry]\nType=Application\nName=Merged\nExec=/bin/true\n')
            with patch.dict(os.environ, {'XDG_DATA_HOME': str(data)}):
                manager._registry_cache.clear()
                manager._inventory_cache.clear()
                container_path = manager.container_registry_path()
                launch_path = manager.launch_registry_path()
                container_path.parent.mkdir(parents=True, exist_ok=True)
                launch_path.parent.mkdir(parents=True, exist_ok=True)
                container_path.write_text(json.dumps({'deb:demo': {
                    'key': 'deb:demo', 'name': 'Container Name', 'format': 'deb',
                    'version': '2.0', 'status': 'installed', 'desktop': str(desktop),
                    'container': 'debian-apps'}}))
                launch_path.write_text(json.dumps({'deb:demo': {
                    'key': 'deb:demo', 'name': 'Launch Name', 'icon_name': 'demo-icon',
                    'desktop_hash': 'abc123'}}))
                apps = manager.load_inventory()
                self.assertEqual(len(apps), 1)
                self.assertEqual(apps[0]['name'], 'Container Name')
                self.assertEqual(apps[0]['icon_name'], 'demo-icon')
                self.assertEqual(apps[0]['raw']['desktop_hash'], 'abc123')


class AppImagePreviewMetadataTests(unittest.TestCase):
    def test_display_metadata_reads_real_name_and_validated_icon(self):
        if not shutil.which('mksquashfs') or not shutil.which('unsquashfs'):
            self.skipTest('squashfs-tools not available')
        with tempfile.TemporaryDirectory(prefix='appinstall-preview-') as tmp:
            root = Path(tmp)
            home = root / 'home'
            for part in ('.local/share', '.local/state', '.cache', '.config'):
                (home / part).mkdir(parents=True, exist_ok=True)
            appdir = root / 'Demo.AppDir'
            appdir.mkdir()
            (appdir / 'demo.desktop').write_text(
                '[Desktop Entry]\nType=Application\nName=Real Demo\nExec=AppRun\nIcon=demo\nComment=Preview comment\n')
            shutil.copyfile(ROOT / 'appinstall-256.png', appdir / 'demo.png')
            runner = appdir / 'AppRun'
            runner.write_text('#!/bin/sh\nexit 0\n')
            runner.chmod(0o755)
            squashfs = root / 'demo.squashfs'
            subprocess.run(['mksquashfs', str(appdir), str(squashfs), '-no-progress',
                            '-all-time', '0', '-mkfs-time', '0'], capture_output=True, check=True)
            image = root / 'Demo.AppImage'
            with image.open('wb') as out:
                out.write(b'\x7fELF\x02\x01\x01\x00AI\x02' + b'\x00' * 504)
                out.write(squashfs.read_bytes())
            image.chmod(0o755)
            cache = home / '.cache'
            with patch.dict(os.environ, {
                    'HOME': str(home), 'XDG_CACHE_HOME': str(cache),
                    'XDG_DATA_HOME': str(home / '.local/share'),
                    'XDG_STATE_HOME': str(home / '.local/state')}):
                import package_meta
                meta = package_meta.display_metadata(image, 'appimage', [])
                self.assertEqual(meta['name'], 'Real Demo')
                self.assertEqual(meta['description'], 'Preview comment')
                self.assertTrue(meta.get('icon'))
                self.assertTrue(Path(meta['icon']).is_file())
                self.assertTrue(artwork.valid_icon_file(Path(meta['icon'])))


if __name__ == '__main__':
    unittest.main()
