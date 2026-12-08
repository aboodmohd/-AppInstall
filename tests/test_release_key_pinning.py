"""Release key pinning readiness, tested with a disposable key and temp copies."""
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import tools.pin_release_key as pin
from tests.test_release_manifest import generate_key


class ReleaseKeyPinningTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='appinstall-pin-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'root'
        self.root.mkdir()
        for name, _, _ in pin.TARGETS:
            shutil.copy(ROOT / name, self.root / name)
        self.home = Path(self.temp.name) / 'gnupg'
        self.fingerprint, self.public = generate_key(self.home, 'Pin <pin@example.invalid>')

    def test_current_tree_has_complete_empty_anchors(self):
        for name, fingerprint_line, key_line in pin.TARGETS:
            text = (ROOT / name).read_text()
            self.assertIn(fingerprint_line, text, name)
            self.assertIn(key_line, text, name)

    def test_pinning_is_consistent_and_idempotent_by_check(self):
        pin.pin(self.root, self.public, self.fingerprint)
        pin.check(self.root, self.public, self.fingerprint)
        for name, _, _ in pin.TARGETS:
            text = (self.root / name).read_text()
            self.assertIn(self.fingerprint, text)
            self.assertIn('BEGIN PGP PUBLIC KEY BLOCK', text)
        with self.assertRaisesRegex(ValueError, 'partial pin'):
            pin.pin(self.root, self.public, self.fingerprint)

    def test_wrong_fingerprint_is_refused_without_writes(self):
        before = {name: (self.root / name).read_bytes() for name, _, _ in pin.TARGETS}
        with self.assertRaisesRegex(ValueError, 'primary fingerprint'):
            pin.pin(self.root, self.public, 'F' * 40)
        self.assertEqual({name: (self.root / name).read_bytes()
                          for name, _, _ in pin.TARGETS}, before)

    def test_check_detects_an_inconsistent_pin(self):
        pin.pin(self.root, self.public, self.fingerprint)
        path = self.root / 'install.sh'
        path.write_text(path.read_text().replace(self.fingerprint, 'E' * 40, 1))
        with self.assertRaisesRegex(ValueError, 'mismatch in install.sh'):
            pin.check(self.root, self.public, self.fingerprint)


if __name__ == '__main__':
    unittest.main()
