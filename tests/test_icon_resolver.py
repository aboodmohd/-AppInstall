"""Shared icon resolver: real icons for records, shortcuts and the QML list.

The resolver turns an app record's recorded icon (path or theme name), the
theme icon name, and — for Flatpak — the application ID into the real icon
file behind strict byte validation. Symbolic links (Flatpak's export links
are the common case) resolve to their real target, but only inside the
allowed metadata roots; anything else is rejected. Results are cached in a
bounded LRU so repeated UI queries never re-scan the icon directories.
"""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import package_meta
import icon_resolver

SVG = b'<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16"><rect width="16" height="16"/></svg>'


class IconResolverTests(unittest.TestCase):
    def setUp(self):
        self.case = tempfile.TemporaryDirectory(prefix='appinstall-icon-')
        self.addCleanup(self.case.cleanup)
        self.root = Path(self.case.name)
        self.home = self.root / 'home'
        self.data = self.root / 'data'  # XDG_DATA_HOME
        self.data.mkdir()
        self.home.mkdir()
        self.env = patch.dict(os.environ, {
            'HOME': str(self.home),
            'XDG_DATA_HOME': str(self.data),
            'XDG_DATA_DIRS': '',
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        icon_resolver._cache.clear()
        self.addCleanup(icon_resolver._cache.clear)
        # Keep every lookup away from the host's real icon directories.
        roots = patch.object(package_meta, 'metadata_roots', return_value=[
            self.data,
            self.home / '.local/share/flatpak/exports/share',
            self.root / 'system-flatpak',
            self.root / 'usr-share',
        ])
        roots.start()
        self.addCleanup(roots.stop)
        (self.root / 'system-flatpak').mkdir()
        (self.root / 'usr-share').mkdir()
        self.png = self.data / 'appinstall-256.png'
        shutil.copyfile(ROOT / 'appinstall-256.png', self.png)

    def _record(self, **fields):
        record = {'key': 'appimage:demo', 'format': 'appimage', 'icon': '',
                  'icon_name': '', 'raw': {}}
        record.update(fields)
        return record

    def test_absolute_valid_icon_path_is_returned(self):
        self.assertEqual(
            icon_resolver.resolve_icon(self._record(icon=str(self.png))),
            str(self.png))

    def test_relative_path_is_rejected(self):
        self.assertEqual(
            icon_resolver.resolve_icon(self._record(icon='icons/demo.png')), '')

    def test_malformed_icon_bytes_are_rejected(self):
        bad = self.data / 'bad.png'
        bad.write_bytes(b'\x89PNG not really an image')
        self.assertEqual(
            icon_resolver.resolve_icon(self._record(icon=str(bad))), '')

    def test_non_image_file_is_rejected(self):
        entry = self.data / 'entry.desktop'
        entry.write_text('[Desktop Entry]\nType=Application\n')
        self.assertEqual(
            icon_resolver.resolve_icon(self._record(icon=str(entry))), '')

    def test_missing_path_is_rejected(self):
        self.assertEqual(
            icon_resolver.resolve_icon(
                self._record(icon=str(self.data / 'gone.png'))), '')

    def test_symlink_inside_allowed_root_resolves_to_real_target(self):
        real = self.data / 'icons' / 'real.svg'
        real.parent.mkdir()
        real.write_bytes(SVG)
        link = self.data / 'link.svg'
        link.symlink_to(real)
        self.assertEqual(
            icon_resolver.resolve_icon(self._record(icon=str(link))),
            str(real))

    def test_symlink_escaping_allowed_roots_is_rejected(self):
        outside_case = tempfile.TemporaryDirectory(prefix='appinstall-outside-')
        self.addCleanup(outside_case.cleanup)
        outside = Path(outside_case.name) / 'out.png'
        shutil.copyfile(ROOT / 'appinstall-256.png', outside)
        link = self.data / 'escape.png'
        link.symlink_to(outside)
        self.assertEqual(
            icon_resolver.resolve_icon(self._record(icon=str(link))), '')

    def test_theme_icon_name_is_found_in_the_icon_theme(self):
        themed = self.data / 'icons' / 'hicolor' / 'scalable' / 'apps' / 'demo.svg'
        themed.parent.mkdir(parents=True)
        themed.write_bytes(SVG)
        self.assertEqual(
            icon_resolver.resolve_icon(self._record(icon_name='demo')),
            str(themed))

    def test_flatpak_export_symlink_resolves_through_its_real_target(self):
        real = (self.data / 'flatpak' / 'app' / 'org.demo.App' / 'x86_64' /
                'stable' / 'abc' / 'export' / 'share' / 'icons' / 'hicolor' /
                'scalable' / 'apps' / 'org.demo.App.svg')
        real.parent.mkdir(parents=True)
        real.write_bytes(SVG)
        exports = (self.home / '.local/share/flatpak/exports/share' /
                   'icons' / 'hicolor' / 'scalable' / 'apps')
        exports.mkdir(parents=True)
        (exports / 'org.demo.App.svg').symlink_to(real)
        record = {'key': 'flatpak:org.demo.App', 'format': 'flatpak',
                  'icon': '', 'icon_name': '',
                  'raw': {'native_flatpak': True, 'appid': 'org.demo.App'}}
        self.assertEqual(icon_resolver.resolve_icon(record), str(real))

    def test_flatpak_appid_is_derived_from_the_key(self):
        real = self.data / 'icons' / 'hicolor' / '48x48' / 'apps' / 'org.demo.Key.svg'
        real.parent.mkdir(parents=True)
        real.write_bytes(SVG)
        record = {'key': 'flatpak:org.demo.Key', 'format': 'flatpak',
                  'icon': '', 'icon_name': '', 'raw': {}}
        self.assertEqual(icon_resolver.resolve_icon(record), str(real))

    def test_unknown_theme_name_returns_empty(self):
        self.assertEqual(
            icon_resolver.resolve_icon(
                self._record(icon_name='no-such-icon-xyz')), '')

    def test_invalid_path_falls_through_to_a_valid_theme_name(self):
        bad = self.data / 'bad.png'
        bad.write_bytes(b'not an image at all')
        themed = self.data / 'icons' / 'hicolor' / '256x256' / 'apps' / 'demo.png'
        themed.parent.mkdir(parents=True)
        shutil.copyfile(ROOT / 'appinstall-256.png', themed)
        self.assertEqual(
            icon_resolver.resolve_icon(
                self._record(icon=str(bad), icon_name='demo')),
            str(themed))

    def test_traversal_and_control_characters_are_rejected(self):
        self.assertEqual(
            icon_resolver.resolve_icon(
                self._record(icon=str(self.data) + '/../../etc/passwd')), '')
        self.assertEqual(
            icon_resolver.resolve_icon(self._record(icon_name='de\nmo')), '')

    def test_cache_stays_bounded(self):
        for index in range(icon_resolver._CACHE_LIMIT + 40):
            icon_resolver._cached(f'missing-{index}')
        self.assertLessEqual(len(icon_resolver._cache),
                             icon_resolver._CACHE_LIMIT)

    def test_valid_icon_source_flags_paths_not_theme_names(self):
        self.assertTrue(icon_resolver.valid_icon_source(str(self.png)))
        bad = self.data / 'bad.png'
        bad.write_bytes(b'not an image at all')
        self.assertFalse(icon_resolver.valid_icon_source(str(bad)))
        self.assertFalse(icon_resolver.valid_icon_source('com.demo.App'))
        self.assertFalse(icon_resolver.valid_icon_source(''))


class AppImageGenerationIconTests(unittest.TestCase):
    """Owner physical-test regression (ed23c59): AppImages installed into a
    custom directory (~/Applications/.appinstall-*) showed letter
    placeholders, 'invalid icon' and 'Needs attention' because the resolver
    only trusted the static metadata roots. A generation directory recorded
    by the application's own manifest is the legitimate custom-location
    trust; HOME and ~/Applications are never trusted broadly."""

    def setUp(self):
        self.case = tempfile.TemporaryDirectory(prefix='appinstall-genicon-')
        self.addCleanup(self.case.cleanup)
        self.root = Path(self.case.name)
        self.home = self.root / 'home'
        self.data = self.root / 'data'  # XDG_DATA_HOME
        self.apps = self.home / 'Applications'
        for path in (self.home, self.data, self.apps):
            path.mkdir(parents=True)
        self.env = patch.dict(os.environ, {
            'HOME': str(self.home),
            'XDG_DATA_HOME': str(self.data),
            'XDG_DATA_DIRS': '',
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        icon_resolver._cache.clear()
        self.addCleanup(icon_resolver._cache.clear)
        roots = patch.object(package_meta, 'metadata_roots',
                             return_value=[self.data])
        roots.start()
        self.addCleanup(roots.stop)
        self.generation = self.apps / '.appinstall-testgen'
        self.generation.mkdir(mode=0o700)
        self.icon = self.generation / 'icon.png'
        shutil.copyfile(ROOT / 'appinstall-256.png', self.icon)
        (self.generation / 'app.AppImage').write_bytes(b'payload')
        self.manifest = self.data / 'manifest.json'
        self._write_manifest(str(self.generation))

    def _write_manifest(self, generation):
        self.manifest.write_text(json.dumps({
            'generation': generation,
            'target': str(self.generation / 'app.AppImage'),
        }))

    def _record(self, raw=None, icon=None):
        return {'key': 'appimage:test', 'format': 'appimage', 'name': 'Test',
                'icon': str(icon if icon is not None else self.icon),
                'icon_name': '',
                'raw': {'manifest': str(self.manifest)} if raw is None else raw}

    def test_recorded_generation_icon_resolves(self):
        self.assertEqual(
            icon_resolver.resolve_icon(self._record()), str(self.icon))

    def test_runtime_generation_candidate_is_trusted(self):
        record = self._record(raw={'runtime': {'generation': str(self.generation)}})
        self.assertEqual(icon_resolver.resolve_icon(record), str(self.icon))

    def test_unrecorded_custom_directory_icon_is_not_trusted(self):
        record = self._record(raw={})
        self.assertEqual(icon_resolver.resolve_icon(record), '',
                         'a custom install directory is trusted only through '
                         'the recorded manifest chain')

    def test_generation_root_must_not_be_a_symlink(self):
        real = self.apps / '.appinstall-real'
        real.mkdir()
        link = self.apps / '.appinstall-link'
        link.symlink_to(real)
        self._write_manifest(str(link))
        icon = real / 'icon.png'
        shutil.copyfile(ROOT / 'appinstall-256.png', icon)
        self.assertEqual(
            icon_resolver.resolve_icon(self._record(icon=icon)), '')

    def test_generation_root_must_use_appinstall_naming(self):
        plain = self.apps / 'myapps'
        plain.mkdir()
        icon = plain / 'icon.png'
        shutil.copyfile(ROOT / 'appinstall-256.png', icon)
        self._write_manifest(str(plain))
        self.assertEqual(
            icon_resolver.resolve_icon(self._record(icon=icon)), '')

    def test_manifest_must_be_a_regular_non_symlink_file(self):
        real_manifest = self.data / 'real-manifest.json'
        real_manifest.write_text(self.manifest.read_text())
        self.manifest.unlink()
        self.manifest.symlink_to(real_manifest)
        self.assertEqual(
            icon_resolver.resolve_icon(self._record()), '',
            'a symlinked manifest is not ownership-verified evidence')

    def test_icon_symlink_escaping_the_generation_is_rejected(self):
        outside = self.home / 'outside.png'
        shutil.copyfile(ROOT / 'appinstall-256.png', outside)
        link = self.generation / 'link.png'
        link.symlink_to(outside)
        self.assertEqual(
            icon_resolver.resolve_icon(self._record(icon=link)), '',
            'generation trust never follows a symlink out of the recorded '
            'generation')

    def test_malformed_icon_in_trusted_generation_is_rejected(self):
        bad = self.generation / 'icon.png'
        bad.write_bytes(b'\x89PNG not really an image')
        self.assertEqual(icon_resolver.resolve_icon(self._record()), '')

    def test_missing_generation_directory_falls_back_gracefully(self):
        self._write_manifest(str(self.apps / '.appinstall-gone'))
        self.assertEqual(icon_resolver.resolve_icon(self._record()), '')
        self.assertFalse(icon_resolver.valid_icon_source(str(self.icon),
                                                         self._record()))

    def test_upgrade_manifest_pointing_at_new_generation(self):
        old_generation = self.apps / '.appinstall-old'
        new_generation = self.apps / '.appinstall-new'
        for generation in (old_generation, new_generation):
            generation.mkdir()
        old_icon = old_generation / 'icon.png'
        new_icon = new_generation / 'icon.png'
        shutil.copyfile(ROOT / 'appinstall-256.png', old_icon)
        shutil.copyfile(ROOT / 'appinstall-128.png', new_icon)
        self._write_manifest(str(new_generation))
        self.assertEqual(
            icon_resolver.resolve_icon(self._record(icon=new_icon)),
            str(new_icon))
        self.assertEqual(
            icon_resolver.resolve_icon(self._record(icon=old_icon)), '',
            'a stale generation from before an upgrade is not trusted by the '
            'new record')

    def test_valid_icon_source_accepts_record_context(self):
        record = self._record()
        self.assertTrue(
            icon_resolver.valid_icon_source(str(self.icon), record))
        self.assertFalse(icon_resolver.valid_icon_source(str(self.icon)),
                         'without the record context the custom directory is '
                         'not an allowed root')


if __name__ == '__main__':
    unittest.main()
