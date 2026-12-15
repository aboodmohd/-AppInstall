"""M7: resumable downloads with partial retention, managed AppImage updates
(genuine install-then-replace), and read-only storage reporting."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import url_install as u
import install_engine as engine
import staging
import manager


class FakeResponse:
    def __init__(self, chunks, status=200, content_range=None, content_length=None,
                 url="https://example.com/file.flatpak"):
        self._chunks = list(chunks)
        self._url = url
        self._status = status
        headers = {"Content-Length": str(content_length) if content_length is not None else None,
                   "Content-Type": "application/octet-stream",
                   "Content-Range": content_range}
        self.headers = MagicMock()
        self.headers.get = lambda key, default=None: headers.get(key, default)

    def geturl(self):
        return self._url

    def getcode(self):
        return self._status

    def read(self, size=-1):
        if not self._chunks:
            return b""
        return self._chunks.pop(0)

    def close(self):
        pass


class FakeOpener:
    def __init__(self, response):
        self.response = response
        self.range_header = None

    def open(self, request, timeout=None):
        self.range_header = request.get_header("Range")
        return self.response


def stub_dns():
    return patch.object(u.socket, "getaddrinfo",
                        return_value=[("AF_INET", None, None, None, ("93.184.216.34", 0))])


class ResumeTests(unittest.TestCase):
    URL = "https://example.com/file.flatpak"
    DATA = b"resumable-payload-" * 500

    def _download(self, response, **kwargs):
        opener = FakeOpener(response)
        with stub_dns(), patch.object(u, "build_opener", lambda *h: opener), \
                tempfile.TemporaryDirectory() as tmp:
            result = u.download_url(self.URL, temp_root=tmp, **kwargs)
            payload = result.path.read_bytes()
            return result, payload, opener

    def test_resume_continues_from_partial_with_verified_digest(self):
        offset = 1000
        with tempfile.TemporaryDirectory() as tmp:
            partial = Path(tmp) / 'partial.bin'
            partial.write_bytes(self.DATA[:offset])
            remainder = self.DATA[offset:]
            response = FakeResponse([remainder], status=206,
                                    content_range=f"bytes {offset}-{len(self.DATA)-1}/{len(self.DATA)}",
                                    content_length=len(remainder))
            result, payload, opener = self._download(response, resume_from=partial)
        self.assertEqual(opener.range_header, f"bytes={offset}-")
        self.assertEqual(payload, self.DATA)
        self.assertEqual(result.size, len(self.DATA))
        self.assertEqual(result.sha256, hashlib.sha256(self.DATA).hexdigest())

    def test_server_ignoring_range_restarts_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            partial = Path(tmp) / 'partial.bin'
            partial.write_bytes(self.DATA[:1000])
            # 200 + full body (Range ignored): must not splice or duplicate.
            response = FakeResponse([self.DATA], status=200, content_length=len(self.DATA))
            result, payload, opener = self._download(response, resume_from=partial)
        self.assertEqual(payload, self.DATA)
        self.assertEqual(result.sha256, hashlib.sha256(self.DATA).hexdigest())

    def test_offset_mismatch_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            partial = Path(tmp) / 'partial.bin'
            partial.write_bytes(self.DATA[:1000])
            response = FakeResponse([b"x"], status=206,
                                    content_range="bytes 0-999/9000", content_length=1)
            with self.assertRaises(u.DownloadError):
                self._download(response, resume_from=partial)

    def test_spliced_oversized_body_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            partial = Path(tmp) / 'partial.bin'
            partial.write_bytes(self.DATA[:1000])
            # Declares bytes 1000-1999/2000 but sends far more: must refuse.
            response = FakeResponse([self.DATA[1000:] * 4], status=206,
                                    content_range=f"bytes 1000-{len(self.DATA)-1}/{len(self.DATA)}",
                                    content_length=len(self.DATA[1000:]) * 4)
            with self.assertRaises(u.DownloadError):
                self._download(response, resume_from=partial)

    def test_sidecar_mismatch_is_refused_before_range(self):
        with tempfile.TemporaryDirectory() as tmp:
            partial = Path(tmp) / 'partial.bin'
            partial.write_bytes(self.DATA[:1000])
            u._write_resume_sidecar(partial, "https://example.com/other.flatpak", None, len(self.DATA))
            response = FakeResponse([self.DATA[1000:]], status=206,
                                    content_range=f"bytes 1000-{len(self.DATA)-1}/{len(self.DATA)}",
                                    content_length=len(self.DATA[1000:]))
            with self.assertRaises(u.DownloadError):
                self._download(response, resume_from=partial)

    def test_keep_partial_preserves_cancelled_download_for_resume(self):
        cancel = threading.Event()
        with tempfile.TemporaryDirectory() as tmp:
            partials = []

            def progress(info):
                cancel.set()

            response = FakeResponse([self.DATA[:100], self.DATA[100:]],
                                    content_length=len(self.DATA))
            opener = FakeOpener(response)
            with stub_dns(), patch.object(u, "build_opener", lambda *h: opener):
                with self.assertRaises(u.DownloadCancelled) as caught:
                    u.download_url(self.URL, temp_root=tmp, cancel=cancel,
                                   progress=progress, keep_partial=True)
            partial_path = caught.exception.partial_path
            self.assertTrue(partial_path and Path(partial_path).is_file())
            self.assertEqual(Path(partial_path).read_bytes(), self.DATA[:100])
            partials.append(partial_path)


class StorageReportTests(unittest.TestCase):
    def test_usage_counts_and_candidates_without_deleting(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / 'data'; state = root / 'state'; cache = root / 'cache'
            portable = data / 'appinstall' / 'portable-apps' / 'demo'
            portable.mkdir(parents=True)
            (portable / 'run.sh').write_bytes(b'x' * 1234)
            staging_dir = state / 'appinstall' / 'staging' / 'appinstall-url-leftover'
            staging_dir.mkdir(parents=True)
            (staging_dir / 'part.bin').write_bytes(b'y' * 77)
            report = staging.usage_report(data, state, cache)
            self.assertEqual(report['areas']['portable-apps']['bytes'], 1234)
            self.assertEqual(len(report['cleanup_candidates']), 1)
            self.assertTrue((staging_dir / 'part.bin').exists())  # read-only
            self.assertEqual(report['reserve_bytes'], staging.MIN_FREE_BYTES)


class ManagedAppImageUpdateTests(unittest.TestCase):
    def setUp(self):
        if not shutil.which('mksquashfs') or not shutil.which('unsquashfs'):
            self.skipTest('squashfs-tools not available')
        self.temp = tempfile.TemporaryDirectory(prefix='appinstall-update-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.home = self.root / 'home'
        for part in ('.local/share', '.local/state', '.config', '.cache'):
            (self.home / part).mkdir(parents=True, exist_ok=True)
        self.env = patch.dict(os.environ, {
            'HOME': str(self.home),
            'XDG_DATA_HOME': str(self.home / '.local/share'),
            'XDG_STATE_HOME': str(self.home / '.local/state'),
            'XDG_CONFIG_HOME': str(self.home / '.config'),
            'XDG_CACHE_HOME': str(self.home / '.cache'),
            'APPINSTALL_APPIMAGES': str(self.root / 'Applications'),
            'QT_QPA_PLATFORM': 'offscreen',
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        manager._registry_cache.clear(); manager._inventory_cache.clear()
        self.addCleanup(manager._registry_cache.clear)
        self.addCleanup(manager._inventory_cache.clear)

    def make_image(self, name, version):
        appdir = self.root / f'{name}.AppDir'
        appdir.mkdir(parents=True, exist_ok=True)
        (appdir / 'demo.desktop').write_text(
            '[Desktop Entry]\nType=Application\nName=Demo App\nExec=AppRun\nIcon=demo\n')
        shutil.copyfile(ROOT / 'appinstall-256.png', appdir / 'demo.png')
        runner = appdir / 'AppRun'
        runner.write_text(f'#!/bin/sh\necho demo-{version}\n')
        runner.chmod(0o755)
        squashfs = self.root / f'{name}.squashfs'
        subprocess.run(['mksquashfs', str(appdir), str(squashfs), '-no-progress',
                        '-all-time', '0', '-mkfs-time', '0'], capture_output=True, check=True)
        image = self.root / f'{name}.AppImage'
        with image.open('wb') as out:
            out.write(b'\x7fELF\x02\x01\x01\x00AI\x02' + b'\x00' * 504)
            out.write(squashfs.read_bytes())
        image.chmod(0o755)
        return image

    def test_update_replaces_generation_and_keeps_single_identity(self):
        v1 = self.make_image('DemoV1', 'one')
        first = engine.install_file(v1, extract=True, confirmer=lambda p: True)
        inventory = manager.load_inventory()
        self.assertEqual(len(inventory), 1)
        key = inventory[0]['key']
        old_generation = Path(json.loads(Path(inventory[0]['manifest']).read_text())['generation'])
        self.assertTrue(old_generation.is_dir())
        # Unrelated user file must survive the update untouched.
        keep = self.home / 'keep.txt'
        keep.write_text('user data')

        v2 = self.make_image('DemoV2', 'two')
        outcome = engine.update_managed(key, v2)
        self.assertTrue(outcome['previous_removed'], outcome)
        self.assertFalse(old_generation.exists())
        self.assertEqual(keep.read_text(), 'user data')

        inventory = manager.load_inventory()
        self.assertEqual(len(inventory), 1)
        self.assertEqual(inventory[0]['name'], 'Demo App')
        self.assertNotEqual(inventory[0]['key'], key)
        self.assertTrue(Path(inventory[0]['target']).is_file())


if __name__ == '__main__':
    unittest.main()
