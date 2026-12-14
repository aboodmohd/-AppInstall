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


def rm_public_key():
    import release_manifest
    return release_manifest.PUBLIC_KEY


class ReleaseKeyPinningTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='appinstall-pin-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'root'
        self.root.mkdir()
        import re
        for name, _, _ in pin.TARGETS:
            text = (ROOT / name).read_text()
            text = re.sub(r"(RELEASE_FINGERPRINT|KEY_FINGERPRINT)\s*=\s*[^\n]*",
                          lambda match: match.group(1) + (
                              "=''" if match.group(1).startswith('RELEASE') else " = ''"),
                          text, count=1)
            text = re.sub(r"RELEASE_PUBLIC_KEY\s*=\s*'[^']*'",
                          "RELEASE_PUBLIC_KEY=''", text, count=1)
            text = re.sub(r'PUBLIC_KEY\s*=\s*\"\"\".*?\"\"\"', "PUBLIC_KEY = ''",
                          text, count=1, flags=re.DOTALL)
            (self.root / name).write_text(text)
        self.home = Path(self.temp.name) / 'gnupg'
        self.fingerprint, self.public = generate_key(self.home, 'Pin <pin@example.invalid>')

    def test_current_tree_anchors_agree(self):
        import re
        found = {}
        for name, _, _ in pin.TARGETS:
            text = (ROOT / name).read_text()
            match = re.search(r"(?:RELEASE_FINGERPRINT|KEY_FINGERPRINT)\s*=\s*'([0-9A-F]*)'", text)
            self.assertIsNotNone(match, name)
            found[name] = match.group(1)
        self.assertEqual(len(set(found.values())), 1, found)
        configured = next(iter(found.values()))
        if configured:
            pin.check(ROOT, rm_public_key(), configured)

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
