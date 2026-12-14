"""Publication verification tools tested with disposable keys and real files."""
import hashlib
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import release_manifest as rm
import tools.verify_owner_tag as owner
import tools.verify_release_assets as assets
from tests.test_release_manifest import generate_key, manifest, sign


class ReleaseAssetTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='appinstall-assets-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        environment = patch.dict(os.environ, {'XDG_STATE_HOME': str(self.root / 'state')})
        environment.start()
        self.addCleanup(environment.stop)
        self.directory = self.root / 'release'
        self.directory.mkdir()
        self.home = self.root / 'gnupg'
        self.fingerprint, self.public = generate_key(self.home, 'Assets <assets@example.invalid>')
        self.manifest = self.directory / 'appinstall-release.json'
        self.signature = self.directory / 'appinstall-release.json.asc'
        self.write()

    def write(self):
        items = []
        for family, name in rm.FAMILIES and (
                ('arch', 'abood-appinstall-1.10.4-1-any.pkg.tar.zst'),
                ('debian', 'abood-appinstall_1.10.4-1_all.deb'),
                ('fedora', 'abood-appinstall-1.10.4-1.noarch.rpm'),
                ('portable', 'appinstall-1.10.4-portable.tar.gz')):
            path = self.directory / name
            path.write_bytes(f'payload for {family}'.encode())
            items.append({'family': family, 'name': name, 'size': path.stat().st_size,
                          'sha256': hashlib.sha256(path.read_bytes()).hexdigest()})
        self.value = manifest(artifacts=items)
        self.manifest.write_text(json.dumps(self.value, sort_keys=True))
        (self.directory / 'SHA256SUMS').write_text(rm.sha256sums_text(self.value))
        sign(self.home, self.fingerprint, self.manifest, self.signature)

    def verify(self):
        with patch.object(rm, 'PUBLIC_KEY', self.public), \
             patch.object(rm, 'KEY_FINGERPRINT', self.fingerprint):
            return assets.verify_assets(self.directory, self.manifest, self.signature,
                                        tag='v1.10.4')

    def test_every_downloaded_asset_is_checked(self):
        self.assertEqual(len(self.verify()), 4)

    def test_modified_truncated_and_missing_assets_are_refused(self):
        target = self.directory / 'appinstall-1.10.4-portable.tar.gz'
        original = target.read_bytes()
        target.write_bytes(original[:-1] + b'X')
        with self.assertRaisesRegex(rm.ManifestError, 'mismatch'):
            self.verify()
        target.write_bytes(original[:-1])
        with self.assertRaisesRegex(rm.ManifestError, 'size mismatch'):
            self.verify()
        target.unlink()
        with self.assertRaisesRegex(rm.ManifestError, 'missing'):
            self.verify()
        target.write_bytes(original)
        (self.directory / 'extra.bin').write_bytes(b'extra')
        with self.assertRaisesRegex(rm.ManifestError, 'Unexpected files'):
            self.verify()

    def test_unauthenticated_manifest_is_refused_before_assets(self):
        self.manifest.write_text(self.manifest.read_text() + ' ')
        with self.assertRaises(rm.ManifestError):
            self.verify()


@unittest.skipUnless(shutil.which('git'), 'git is required for tag verification')
class OwnerTagTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='appinstall-tag-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.repo = self.root / 'repo'
        self.repo.mkdir()
        self.home = self.root / 'gnupg'
        self.fingerprint, _ = generate_key(self.home, 'Tag Owner <tag@example.invalid>')
        self.git('init', '-q')
        (self.repo / 'file').write_text('content')
        self.git('add', 'file')
        self.git('commit', '-qm', 'init')
        self.environment = patch.dict(os.environ, {'GNUPGHOME': str(self.home)})
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.git('-c', 'user.signingkey=' + self.fingerprint, 'tag', '-s', 'v1.0.0', '-m', 'signed')

    def git(self, *args):
        return subprocess.run(
            ['git', '-C', str(self.repo), '-c', 'user.name=Test',
             '-c', 'user.email=test@example.invalid', '-c', 'gpg.program=gpg', *args],
            check=True, capture_output=True, text=True)

    def test_owner_tag_is_accepted_only_for_the_expected_fingerprint(self):
        public = subprocess.run(['gpg', '--armor', '--export', self.fingerprint],
                                capture_output=True, text=True, check=True).stdout
        empty = self.root / 'empty-gnupg'
        empty.mkdir()
        with patch.dict(os.environ, {'GNUPGHOME': str(empty)}):
            self.assertEqual(owner.verify_owner_tag(
                'v1.0.0', self.repo, self.fingerprint, public), self.fingerprint)
            with self.assertRaisesRegex(ValueError, 'not the authorized owner key'):
                owner.verify_owner_tag('v1.0.0', self.repo, 'F' * 40, public)
            with patch.object(owner.release_manifest, 'PUBLIC_KEY', ''), \
                 patch.object(owner.release_manifest, 'KEY_FINGERPRINT', ''):
                with self.assertRaisesRegex(ValueError, 'public key'):
                    owner.verify_owner_tag('v1.0.0', self.repo, self.fingerprint)

    def test_unsigned_tag_is_refused(self):
        public = subprocess.run(['gpg', '--armor', '--export', self.fingerprint],
                                capture_output=True, text=True, check=True).stdout
        self.git('tag', 'lightweight')
        with self.assertRaisesRegex(ValueError, 'valid signature'):
            owner.verify_owner_tag('lightweight', self.repo, self.fingerprint, public)

    def test_unreadable_trust_state_does_not_restore_a_retired_key(self):
        state = self.root / 'state' / 'appinstall' / 'trust-state.json'
        state.parent.mkdir(parents=True)
        state.write_text('{corrupt')
        with patch.dict(os.environ, {'XDG_STATE_HOME': str(self.root / 'state')}):
            with self.assertRaisesRegex(ValueError, 'unreadable'):
                owner.expected_keys('A' * 40, 'key')


if __name__ == '__main__':
    unittest.main()
