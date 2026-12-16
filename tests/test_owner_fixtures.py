"""The owner test-package icon must itself be a valid, decodable PNG."""
import base64
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'tools/owner_test_packages.sh'
OLD_INVALID = ('iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAAAFElEQVR4nGP8z8Dwn4EIwESM'
               'olEDAQBKvwH/8m2zGQAAAABJRU5ErkJggg==')


def independent_decode(data):
    assert data[:8] == b'\x89PNG\r\n\x1a\n'
    position, chunks = 8, {}
    while position < len(data):
        length = struct.unpack('>I', data[position:position + 4])[0]
        kind = data[position + 4:position + 8]
        payload = data[position + 8:position + 8 + length]
        crc = struct.unpack('>I', data[position + 8 + length:position + 12 + length])[0]
        assert zlib.crc32(kind + payload) & 0xffffffff == crc
        chunks[kind] = chunks.get(kind, b'') + payload
        position += 12 + length
    width, height, depth, color = struct.unpack('>IIBB', chunks[b'IHDR'][:10])
    raw = zlib.decompress(chunks[b'IDAT'])
    assert len(raw) == height * (width * 3 + 1)
    return width, height


class OwnerFixtureTests(unittest.TestCase):
    def test_fixture_icon_is_a_decodable_png(self):
        with tempfile.TemporaryDirectory(prefix='appinstall-owner-fixtures-', dir=Path.home()) as tmp:
            result = subprocess.run(['bash', str(SCRIPT), tmp], cwd=ROOT,
                                    capture_output=True, text=True, timeout=180)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('fixture PNG decoded: 16 x 16', result.stdout)

    def test_known_invalid_png_is_rejected_by_the_same_validator(self):
        text = SCRIPT.read_text()
        start = text.index('validate_png() {')
        end = text.index('\nvalidate_png "$icon"')
        validator = text[start:end]
        with tempfile.TemporaryDirectory(prefix='appinstall-owner-png-') as tmp:
            path = Path(tmp) / 'bad.png'
            path.write_bytes(base64.b64decode(OLD_INVALID))
            script = validator + f'\nvalidate_png "{path}"\n'
            result = subprocess.run(['bash', '-c', script], capture_output=True,
                                    text=True, timeout=60)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn('fixture PNG', result.stderr)


if __name__ == '__main__':
    unittest.main()
