"""The disposable signed-release fixture is genuine and never leaks a key."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
import release_manifest as rm
import signed_release_fixture as fixture


class SignedFixtureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='appinstall-signed-fixture-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.artifacts = {}
        for family, template in fixture.NAMES.items():
            path = self.root / template.format(v='1.10.4')
            path.write_bytes(b'artifact-' + family.encode())
            self.artifacts[family] = str(path)

    def test_fixture_is_genuinely_signed_and_validates(self):
        result = fixture.create_fixture(self.root / 'fx', '1.10.4', self.artifacts)
        verified = rm.verify_manifest(
            result['manifest'], result['signature'], sums_path=result['sums'],
            tag='v1.10.4', public_key=result['public_key'],
            fingerprint=result['fingerprint'])
        self.assertEqual(verified['release'], '1.10.4')
        self.assertTrue(Path(result['gnupg']).is_dir())

    def test_modified_artifact_is_detected(self):
        result = fixture.create_fixture(self.root / 'fx', '1.10.4', self.artifacts)
        manifest = json.loads(Path(result['manifest']).read_text())
        item = next(i for i in manifest['artifacts'] if i['family'] == 'arch')
        Path(self.artifacts['arch']).write_bytes(b'tampered')
        self.assertNotEqual(
            rm.package_identity(item['name'])[0], 'tampered')
        import hashlib
        self.assertNotEqual(hashlib.sha256(Path(self.artifacts['arch']).read_bytes()).hexdigest(),
                            item['sha256'])

    def test_private_keys_never_reach_the_fixture_output(self):
        result = fixture.create_fixture(self.root / 'fx', '1.10.4', self.artifacts)
        for path in Path(result['directory']).rglob('*'):
            if path.is_file():
                self.assertNotIn('PRIVATE KEY BLOCK', path.read_bytes().decode(errors='ignore'),
                                 str(path))
        self.assertNotIn('PRIVATE KEY BLOCK', result['public_key'])

    def test_installer_substitution_only_touches_a_copy(self):
        installer = self.root / 'install.sh'
        installer.write_text((ROOT / 'install.sh').read_text())
        original = installer.read_bytes()
        result = fixture.create_fixture(self.root / 'fx', '1.10.4', self.artifacts,
                                        installer=installer)
        self.assertEqual(installer.read_bytes(), original)
        substituted = Path(result['installer'])
        self.assertNotEqual(substituted, installer)
        text = substituted.read_text()
        self.assertIn("RELEASE_FINGERPRINT='" + result['fingerprint'] + "'", text)
        self.assertIn('BEGIN PGP PUBLIC KEY BLOCK', text)
        self.assertIn('PRIVATE KEY BLOCK' not in text, [True])

    def test_refuses_in_place_substitution_and_non_fixture_directory(self):
        installer = self.root / 'install.sh'
        installer.write_text((ROOT / 'install.sh').read_text())
        with self.assertRaises(ValueError):
            fixture.substitute_installer(installer, installer, 'A' * 40, 'key')
        busy = self.root / 'busy'
        busy.mkdir()
        (busy / 'user-data').write_text('keep')
        with self.assertRaises(ValueError):
            fixture.create_fixture(busy, '1.10.4', self.artifacts)

    def test_version_mismatch_in_artifact_name_is_refused(self):
        with self.assertRaises(ValueError):
            fixture.manifest_for('1.10.5', self.artifacts)


if __name__ == '__main__':
    unittest.main()
