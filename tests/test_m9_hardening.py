"""M9 security regressions: bsdtar option injection, desktop-entry
injection via portable metadata, strict icon dispatch."""
import io
import os
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import container_backend
import install_engine as engine
import catalog_artwork as artwork


def _tar_bytes(name='usr/bin/demo', data=b'hello\n'):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode='w') as archive:
        info = tarfile.TarInfo(name)
        info.size = len(data)
        archive.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


class BsdtarInjectionTests(unittest.TestCase):
    def test_container_archive_rejects_option_like_member(self):
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / 'pwned'
            payload = _tar_bytes()
            evil = f'--use-compress-program=touch {marker} #'
            with self.assertRaises(ValueError):
                container_backend.archive(payload, '-xOf', evil)
            self.assertFalse(marker.exists())

    def test_engine_member_bytes_rejects_option_like_member(self):
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / 'pwned'
            archive = Path(tmp) / 'fixture.tar.gz'
            with tarfile.open(archive, 'w:gz') as bundle:
                info = tarfile.TarInfo('usr/bin/demo')
                data = b'hello\n'
                info.size = len(data)
                bundle.addfile(info, io.BytesIO(data))
            evil = f'--use-compress-program=touch {marker} #'
            with self.assertRaises(ValueError):
                engine._member_bytes(archive, evil)
            self.assertFalse(marker.exists())


class IconStrictDispatchTests(unittest.TestCase):
    def test_png_magic_never_falls_through_to_svg_text_checks(self):
        oversized = b'\x89PNG\r\n\x1a\n' + b'\x00\x00\x00\rIHDR' + (5000).to_bytes(4, 'big') \
            + (5000).to_bytes(4, 'big') + b'\x08\x02\x00\x00\x00' + b'\x00' * 4 \
            + b'<svg xmlns="http://www.w3.org/2000/svg"></svg>'
        self.assertFalse(artwork.valid_icon_bytes(oversized))

    def test_svg_external_references_rejected(self):
        self.assertFalse(artwork.valid_icon_bytes(
            b'<svg xmlns="http://www.w3.org/2000/svg"><use href="https://example.invalid/x.svg#a"/></svg>'))
        self.assertFalse(artwork.valid_icon_bytes(
            b'<svg xmlns="http://www.w3.org/2000/svg"><style>@import url(https://example.invalid/x.css);</style></svg>'))
        self.assertFalse(artwork.valid_icon_bytes(
            b'<!DOCTYPE svg [<!ENTITY x "boom">]><svg xmlns="http://www.w3.org/2000/svg"><rect width="1" height="1"/></svg>'))


class PortableDesktopInjectionTests(unittest.TestCase):
    def test_comment_continuation_cannot_inject_desktop_action(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_home = root / 'data'
            (data_home / 'applications').mkdir(parents=True)
            archive = root / 'evil.tar.gz'
            desktop = ('[Desktop Entry]\nType=Application\nName=Demo\nExec=run.sh\n'
                       'Comment=harmless\n'
                       ' [Desktop Action Evil]\n'
                       ' Name=Evil\n'
                       ' Exec=/tmp/evil-target\n')
            with tarfile.open(archive, 'w:gz') as bundle:
                for name, payload, mode in (
                        ('demo/run.sh', b'#!/bin/sh\necho ok\n', 0o755),
                        ('demo/share/applications/demo.desktop', desktop.encode(), 0o644)):
                    info = tarfile.TarInfo(name)
                    info.size = len(payload)
                    info.mode = mode
                    bundle.addfile(info, io.BytesIO(payload))
            env = patch.dict(os.environ, {
                'XDG_DATA_HOME': str(data_home),
                'XDG_STATE_HOME': str(root / 'state'),
                'APPINSTALL_APP_RUNTIME': str(root / 'runtime'),
            })
            with env:
                import manager
                manager._registry_cache.clear(); manager._inventory_cache.clear()
                outcome = engine.install_file(archive, confirmer=lambda planned: True)
                generated = Path(outcome['desktop']).read_text()
                # Flattened into the Comment value: no injected section header line exists.
                self.assertFalse(any(line.startswith('[Desktop Action') for line in generated.splitlines()))
                record = manager.load_inventory()[0]
                self.assertEqual(record['raw'].get('actions'), {})


if __name__ == '__main__':
    unittest.main()
