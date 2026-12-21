"""Authenticated release manifests tested with real, disposable GPG keys."""
import errno
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import release_manifest as rm


def gpg(home, *args, **kwargs):
    return subprocess.run(['gpg', '--batch', '--yes', *args], env=dict(os.environ, GNUPGHOME=str(home)),
                          capture_output=True, text=True, check=kwargs.get('check', True))


def generate_key(home, identity):
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    home.chmod(0o700)
    gpg(home, '--passphrase', '', '--quick-generate-key', identity, 'ed25519', 'sign', '0')
    listing = gpg(home, '--with-colons', '--list-secret-keys', identity).stdout
    fingerprint = next(line.split(':')[9] for line in listing.splitlines() if line.startswith('fpr'))
    public = gpg(home, '--armor', '--export', fingerprint).stdout
    return fingerprint, public


def sign(home, fingerprint, manifest, signature, extra=()):
    gpg(home, *extra, '--local-user', fingerprint, '--armor', '--detach-sign',
        '--output', str(signature), str(manifest))


def artifact_set(release='1.10.4'):
    return [
        {'family': 'arch', 'name': f'abood-appinstall-{release}-1-any.pkg.tar.zst', 'size': 100, 'sha256': 'a' * 64},
        {'family': 'debian', 'name': f'abood-appinstall_{release}-1_all.deb', 'size': 200, 'sha256': 'b' * 64},
        {'family': 'fedora', 'name': f'abood-appinstall-{release}-1.noarch.rpm', 'size': 300, 'sha256': 'c' * 64},
        {'family': 'portable', 'name': f'appinstall-{release}-portable.tar.gz', 'size': 400, 'sha256': 'd' * 64},
    ]


def manifest(sequence=5, release='1.10.4', **overrides):
    value = dict(schema=1, product='abood-appinstall',
                 repository='https://github.com/aboodmohd/-AppInstall',
                 release=release, tag='v' + release, channel='stable', sequence=sequence,
                 published_at='2026-12-07T00:00:00Z', source_commit='e' * 40,
                 next_key=None, artifacts=artifact_set(release))
    value.update(overrides)
    return value


class SignedFixture:
    """A real key and signed manifest in a temporary directory."""

    def __init__(self):
        self.temp = tempfile.TemporaryDirectory(prefix='appinstall-trust-test-')
        self.root = Path(self.temp.name)
        self.home = self.root / 'gnupg'
        self.fingerprint, self.public = generate_key(self.home, 'AppInstall Test <test@example.invalid>')
        self.write()

    def write(self, value=None, raw=None):
        self.manifest = self.root / 'appinstall-release.json'
        self.signature = self.root / 'appinstall-release.json.asc'
        self.sums = self.root / 'SHA256SUMS'
        if raw is not None:
            self.manifest.write_text(raw)
            value = None
        else:
            value = value or manifest()
            self.manifest.write_text(json.dumps(value, sort_keys=True))
        if value is not None:
            self.sums.write_text(rm.sha256sums_text(value))
            sign(self.home, self.fingerprint, self.manifest, self.signature)
        return value

    def verify(self, **kwargs):
        return rm.verify_manifest(self.manifest, self.signature, sums_path=self.sums,
                                 public_key=self.public, fingerprint=self.fingerprint, **kwargs)

    def close(self):
        self.temp.cleanup()


class SignatureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = SignedFixture()

    @classmethod
    def tearDownClass(cls):
        cls.fixture.close()

    def setUp(self):
        self.value = self.fixture.write()

    def test_valid_signature_accepts_the_manifest(self):
        result = self.fixture.verify(tag='v1.10.4')
        self.assertEqual(result['release'], '1.10.4')

    def test_modified_manifest_is_refused(self):
        self.fixture.manifest.write_text(self.fixture.manifest.read_text() + ' ')
        with self.assertRaisesRegex(rm.ManifestError, 'signature'):
            self.fixture.verify()

    def test_modified_artifact_is_detected_by_manifest_hash(self):
        # The manifest is authentic, but the downloaded artifact bytes differ.
        item = rm.artifact(self.value, 'arch')
        import hashlib
        payload = self.fixture.root / 'download'
        payload.write_bytes(b'not the artifact')
        self.assertNotEqual(hashlib.sha256(payload.read_bytes()).hexdigest(), item['sha256'])

    def test_wrong_signing_key_is_refused(self):
        other_home = self.fixture.root / 'other'
        other_fpr, other_public = generate_key(other_home, 'Other Signer <other@example.invalid>')
        sign(other_home, other_fpr, self.fixture.manifest, self.fixture.signature)
        with self.assertRaisesRegex(rm.ManifestError, 'unpinned key'):
            self.fixture.verify()

    def test_unauthorized_signing_subkey_is_refused(self):
        other_home = self.fixture.root / 'subkey'
        other_fpr, _ = generate_key(other_home, 'Unauthorized <sub@example.invalid>')
        gpg(other_home, '--passphrase', '', '--quick-add-key', other_fpr, 'ed25519', 'sign', '0')
        listing = gpg(other_home, '--with-colons', '--list-secret-keys', other_fpr).stdout
        subkey = next(line.split(':')[4] for line in listing.splitlines() if line.startswith('ssb'))
        sign(other_home, subkey, self.fixture.manifest, self.fixture.signature)
        with self.assertRaises(rm.ManifestError):
            self.fixture.verify()

    def test_signing_subkey_of_pinned_primary_is_accepted(self):
        home = self.fixture.root / 'primary-subkey'
        home.mkdir()
        gpg(home, '--passphrase', '', '--quick-generate-key',
            'Primary Signer <primary@example.invalid>', 'ed25519', 'cert', '0')
        primary = next(line.split(':')[9] for line in
                       gpg(home, '--with-colons', '--list-secret-keys').stdout.splitlines()
                       if line.startswith('fpr'))
        gpg(home, '--passphrase', '', '--quick-add-key', primary, 'ed25519', 'sign', '0')
        listing = gpg(home, '--with-colons', '--list-secret-keys').stdout.splitlines()
        subkey = next(line.split(':')[4] for line in reversed(listing) if line.startswith('ssb'))
        public = gpg(home, '--armor', '--export', primary).stdout
        sign(home, subkey, self.fixture.manifest, self.fixture.signature)
        result = rm.verify_manifest(self.fixture.manifest, self.fixture.signature,
                                    sums_path=self.fixture.sums, public_key=public,
                                    fingerprint=primary)
        self.assertEqual(result['schema'], 1)
        self.assertEqual(rm.public_key_fingerprint(public), primary)

    def test_missing_signature_is_refused(self):
        self.fixture.signature.unlink()
        with self.assertRaisesRegex(rm.ManifestError, 'regular file'):
            self.fixture.verify()

    def test_no_pinned_key_fails_closed(self):
        with self.assertRaisesRegex(rm.ManifestError, 'No release verification key'):
            rm.verify_signature(self.fixture.manifest, self.fixture.signature,
                                public_key='', fingerprint='')

    def test_missing_gpgv_is_refused(self):
        import shutil
        real = shutil.which
        shutil.which = lambda name: None if name == 'gpgv' else real(name)
        try:
            with self.assertRaisesRegex(rm.ManifestError, 'gpgv is required'):
                self.fixture.verify()
        finally:
            shutil.which = real

    def test_expired_key_is_refused(self):
        home = self.fixture.root / 'expired'
        home.mkdir(mode=0o700)
        gpg(home, '--faked-system-time', '20200101T000000', '--passphrase', '',
            '--quick-generate-key', 'Expired <expired@example.invalid>', 'ed25519', 'sign', '1d')
        listing = gpg(home, '--with-colons', '--list-secret-keys').stdout
        fingerprint = next(line.split(':')[9] for line in listing.splitlines() if line.startswith('fpr'))
        public = gpg(home, '--armor', '--export', fingerprint).stdout
        sign(home, fingerprint, self.fixture.manifest, self.fixture.signature,
             extra=('--faked-system-time', '20200101T000000'))
        with self.assertRaisesRegex(rm.ManifestError, 'expired|invalid'):
            rm.verify_signature(self.fixture.manifest, self.fixture.signature,
                                public_key=public, fingerprint=fingerprint)


    def test_revoked_key_is_refused(self):
        home = self.fixture.root / 'revoked'
        fingerprint, public = generate_key(home, 'Revoked <revoked@example.invalid>')
        sign(home, fingerprint, self.fixture.manifest, self.fixture.signature)
        revocation = self.fixture.root / 'revocation.asc'
        subprocess.run(['gpg', '--no-tty', '--pinentry-mode', 'loopback', '--passphrase', '',
                        '--command-fd', '0', '--status-fd', '2',
                        '--output', str(revocation), '--gen-revoke', fingerprint],
                       input='y\n0\n\ny\n', env=dict(os.environ, GNUPGHOME=str(home)),
                       capture_output=True, text=True, check=True)
        gpg(home, '--import', str(revocation))
        public = gpg(home, '--armor', '--export', fingerprint).stdout
        with self.assertRaises(rm.ManifestError):
            rm.verify_signature(self.fixture.manifest, self.fixture.signature,
                                public_key=public, fingerprint=fingerprint)


class SecurityEraTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='appinstall-era-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        environment = patch.dict(os.environ, {
            'XDG_DATA_HOME': str(self.root / 'data'),
            'XDG_STATE_HOME': str(self.root / 'state'),
        })
        environment.start()
        self.addCleanup(environment.stop)
        self.state = self.root / 'appinstall/trust-state.json'
        self.era = self.root / 'appinstall/security-era.json'

    def test_marker_is_created_once_and_never_overwritten(self):
        self.assertTrue(rm.establish_security_era(self.era))
        first = self.era.read_bytes()
        self.assertFalse(rm.establish_security_era(self.era))
        self.assertEqual(self.era.read_bytes(), first)
        self.assertEqual(rm.read_security_era(self.era),
                         {'schema': 1, 'era': 1, 'policy': 'signed-updates'})

    def test_corrupt_marker_is_refused_and_preserved(self):
        self.era.parent.mkdir(parents=True)
        self.era.write_text('{not json')
        with self.assertRaisesRegex(rm.TrustStateError, 'corrupt'):
            rm.read_security_era(self.era)
        self.assertEqual(self.era.read_text(), '{not json')

    def test_invalid_marker_fields_are_refused(self):
        self.era.parent.mkdir(parents=True)
        self.era.write_text(json.dumps({'schema': 1, 'era': 2, 'policy': 'signed-updates'}))
        with self.assertRaisesRegex(rm.TrustStateError, 'invalid'):
            rm.read_security_era(self.era)

    def test_symlinked_marker_is_refused(self):
        self.era.parent.mkdir(parents=True)
        target = self.root / 'outside.json'
        target.write_text('{}')
        self.era.symlink_to(target)
        with self.assertRaisesRegex(rm.TrustStateError, 'symbolic link'):
            rm.read_security_era(self.era)
        with self.assertRaisesRegex(rm.TrustStateError, 'symbolic link'):
            rm.read_trust_state(self.state, self.era)

    def test_marker_with_missing_floor_is_recovery_required(self):
        rm.establish_security_era(self.era)
        with self.assertRaisesRegex(rm.TrustStateError, 'recovery is required'):
            rm.read_trust_state(self.state, self.era)

    def test_authenticated_state_without_marker_still_reads(self):
        value = manifest(sequence=5)
        rm.advance_trust_state(value, rm.check_sequence(value, rm.read_trust_state(self.state)),
                               self.state)
        self.assertIsNone(rm.read_security_era(self.era))
        self.assertEqual(rm.read_trust_state(self.state, self.era)['sequence'], 5)

    def test_bootstrap_refuses_marker_without_floor(self):
        rm.establish_security_era(self.era)
        evidence = {'installed_version': '1.10.3', 'transaction_context': 'portable-migration',
                    'launcher': str(self._launcher()), 'registry': str(self._file('registry')),
                    'deployment': str(self._file('deployment'))}
        with self.assertRaisesRegex(rm.TrustStateError, 'Recovery is required'):
            rm.bootstrap_trust_state(evidence, self.state, self.era)
        self.assertFalse(self.state.exists())

    def test_corrupt_marker_is_not_ignored_when_a_floor_exists(self):
        value = manifest(sequence=5)
        rm.advance_trust_state(value, rm.check_sequence(value, rm.read_trust_state(self.state)),
                               self.state)
        self.era.parent.mkdir(parents=True, exist_ok=True)
        self.era.write_text('{broken')
        with self.assertRaisesRegex(rm.TrustStateError, 'corrupt'):
            rm.read_trust_state(self.state, self.era)

    def test_symlinked_ancestor_is_refused_before_the_marker_exists(self):
        real = self.root / 'real'
        real.mkdir()
        linked = self.root / 'linked'
        linked.symlink_to(real, target_is_directory=True)
        with self.assertRaisesRegex(rm.TrustStateError, 'symbolic link'):
            rm.read_security_era(linked / 'security-era.json')
        with self.assertRaisesRegex(rm.TrustStateError, 'symbolic link'):
            rm.establish_security_era(linked / 'security-era.json')

    def test_concurrent_establishment_adopts_policy_once(self):
        results = []
        def attempt():
            try:
                results.append(rm.establish_security_era(self.era))
            except rm.TrustStateError:
                results.append(False)
        threads = [threading.Thread(target=attempt) for _ in range(4)]
        for thread in threads: thread.start()
        for thread in threads: thread.join()
        self.assertEqual(results.count(True), 1, results)

    def test_bootstrap_writes_marker_after_the_floor(self):
        evidence = {'installed_version': '1.10.3', 'transaction_context': 'portable-migration',
                    'launcher': str(self._launcher()), 'registry': str(self._file('registry')),
                    'deployment': str(self._file('deployment'))}
        self.assertTrue(rm.bootstrap_trust_state(evidence, self.state, self.era))
        self.assertEqual(rm.read_trust_state(self.state, self.era)['sequence'], 0)
        self.assertIsNotNone(rm.read_security_era(self.era))

    def _launcher(self):
        path = Path.home() / '.local/bin/abood-appinstall'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('#!/bin/sh\n')
        path.chmod(0o755)
        return path

    def _file(self, name):
        data = Path(os.environ['XDG_DATA_HOME']) / 'appinstall'
        data.mkdir(parents=True, exist_ok=True)
        path = data / (name + '.json')
        path.write_text('{}')
        return path


class KeyRotationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='appinstall-rotation-'))
        self.addCleanup(lambda: __import__('shutil').rmtree(self.root))
        environment = patch.dict(os.environ, {
            'XDG_STATE_HOME': str(self.root / 'state'),
            'XDG_DATA_HOME': str(self.root / 'data'),
        })
        environment.start()
        self.addCleanup(environment.stop)
        self.old_home = self.root / 'old'
        self.old_fpr, self.old_public = generate_key(self.old_home, 'Old <old@example.invalid>')
        self.new_home = self.root / 'new'
        self.new_fpr, self.new_public = generate_key(self.new_home, 'New <new@example.invalid>')
        self.manifest_path = self.root / 'appinstall-release.json'
        self.signature = self.root / 'appinstall-release.json.asc'
        self.next_signature = self.root / 'appinstall-release.json.next.asc'
        self.sums = self.root / 'SHA256SUMS'
        self.value = manifest(sequence=6, next_key=self.new_public)
        self.manifest_path.write_text(json.dumps(self.value, sort_keys=True))
        self.sums.write_text(rm.sha256sums_text(self.value))
        sign(self.old_home, self.old_fpr, self.manifest_path, self.signature)

    def verify(self, **kwargs):
        return rm.verify_manifest(self.manifest_path, self.signature,
                                  sums_path=self.sums, public_key=self.old_public,
                                  fingerprint=self.old_fpr, **kwargs)

    def test_transition_manifest_requires_a_signature_from_the_next_key(self):
        with self.assertRaisesRegex(rm.ManifestError, 'rotation'):
            self.verify()
        other_home = self.root / 'other'
        other_fpr, _ = generate_key(other_home, 'Other <other@example.invalid>')
        sign(other_home, other_fpr, self.manifest_path, self.next_signature)
        with self.assertRaisesRegex(rm.ManifestError, 'unpinned key'):
            self.verify(next_signature_path=self.next_signature)
        sign(self.new_home, self.new_fpr, self.manifest_path, self.next_signature)
        self.assertEqual(self.verify(next_signature_path=self.next_signature)['sequence'], 6)

    def test_authorized_key_is_recorded_and_can_sign_later_releases(self):
        sign(self.new_home, self.new_fpr, self.manifest_path, self.next_signature)
        verified = self.verify(next_signature_path=self.next_signature)
        digest = rm.check_sequence(verified)
        state = rm.advance_trust_state(verified, digest,
                                       next_fingerprint=self.new_fpr)
        self.assertEqual(state['authorized_fingerprint'], self.new_fpr)
        self.assertIn('BEGIN PGP PUBLIC KEY BLOCK', state['authorized_public_key'])
        later = manifest(sequence=7, release='1.10.5')
        later_path = self.root / 'later.json'
        later_sig = self.root / 'later.json.asc'
        later_path.write_text(json.dumps(later, sort_keys=True))
        sign(self.new_home, self.new_fpr, later_path, later_sig)
        result = rm.verify_manifest(later_path, later_sig,
                                    public_key=state['authorized_public_key'],
                                    fingerprint=state['authorized_fingerprint'])
        self.assertEqual(result['release'], '1.10.5')

    def test_original_key_is_retired_after_replacement(self):
        sign(self.new_home, self.new_fpr, self.manifest_path, self.next_signature)
        verified = self.verify(next_signature_path=self.next_signature)
        state = rm.advance_trust_state(verified, rm.check_sequence(verified),
                                       next_fingerprint=self.new_fpr)
        authorized = {"authorized_public_key": state["authorized_public_key"],
                      "authorized_fingerprint": state["authorized_fingerprint"]}
        later = manifest(sequence=7, release="1.10.5")
        later_path = self.root / "later.json"
        later_signature = self.root / "later.json.asc"
        later_path.write_text(json.dumps(later, sort_keys=True))
        sign(self.old_home, self.old_fpr, later_path, later_signature)
        with self.assertRaises(rm.ManifestError):
            rm.verify_manifest(later_path, later_signature, public_key=self.old_public,
                               fingerprint=self.old_fpr, **authorized)
        sign(self.new_home, self.new_fpr, later_path, later_signature)
        self.assertEqual(rm.verify_manifest(
            later_path, later_signature, public_key=self.old_public,
            fingerprint=self.old_fpr, **authorized)["release"], "1.10.5")

    def test_rotation_without_verified_fingerprint_does_not_advance_state(self):
        sign(self.new_home, self.new_fpr, self.manifest_path, self.next_signature)
        verified = self.verify(next_signature_path=self.next_signature)
        with self.assertRaisesRegex(rm.TrustStateError, 'not verified'):
            rm.advance_trust_state(verified, rm.check_sequence(verified))
        self.assertFalse(rm.trust_state_path().exists())


class GenuineRotationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='appinstall-genuine-rotation-'))
        self.addCleanup(lambda: __import__('shutil').rmtree(self.root))
        environment = patch.dict(os.environ, {
            'XDG_STATE_HOME': str(self.root / 'state'),
            'XDG_DATA_HOME': str(self.root / 'data'),
        })
        environment.start()
        self.addCleanup(environment.stop)
        self.manifest = self.root / 'appinstall-release.json'
        self.signature = self.root / 'appinstall-release.json.asc'
        self.sums = self.root / 'SHA256SUMS'

    def write(self, value, signature_path=None, signer=None):
        self.manifest.write_text(json.dumps(value, sort_keys=True))
        self.sums.write_text(rm.sha256sums_text(value))
        if signer:
            sign(signer[0], signer[1], self.manifest, signature_path or self.signature)
        return value

    def primary(self, home):
        return next(line.split(':')[9] for line in
                    gpg(home, '--with-colons', '--list-secret-keys').stdout.splitlines()
                    if line.startswith('fpr'))

    def subkey(self, home):
        return next(line.split(':')[4] for line in
                    reversed(gpg(home, '--with-colons', '--list-secret-keys').stdout.splitlines())
                    if line.startswith('ssb'))

    def export(self, home, fingerprint):
        return gpg(home, '--armor', '--export', fingerprint).stdout

    def test_signing_subkey_rotation_and_revocation(self):
        home = self.root / 'gnupg'
        home.mkdir(mode=0o700)
        gpg(home, '--passphrase', '', '--quick-generate-key',
            'Subkey Rotation <sub@example.invalid>', 'ed25519', 'cert', '0')
        pinned = self.primary(home)
        gpg(home, '--passphrase', '', '--quick-add-key', pinned, 'ed25519', 'sign', '0')
        old_subkey = self.subkey(home)
        self.write(manifest(sequence=6), signer=(home, old_subkey + '!'))
        self.assertTrue(rm.verify_signature(self.manifest, self.signature,
                                           public_key=self.export(home, pinned), fingerprint=pinned))
        gpg(home, '--passphrase', '', '--quick-add-key', pinned, 'ed25519', 'sign', '0')
        new_subkey = self.subkey(home)
        next_signature = self.root / 'next.asc'
        self.write(manifest(sequence=6, next_key=self.export(home, pinned)))
        sign(home, old_subkey + '!', self.manifest, self.signature)
        sign(home, new_subkey + '!', self.manifest, next_signature)
        self.assertEqual(rm.public_key_fingerprint(self.export(home, pinned)), pinned)
        verified = rm.verify_manifest(self.manifest, self.signature, sums_path=self.sums,
                                      public_key=self.export(home, pinned),
                                      fingerprint=pinned,
                                      next_signature_path=next_signature)
        self.assertEqual(rm.advance_trust_state(
            verified, rm.check_sequence(verified), next_fingerprint=pinned)['authorized_fingerprint'],
            pinned)
        subprocess.run(['gpg', '--batch', '--yes', '--homedir', str(home),
                        '--command-fd', '0', '--edit-key', pinned],
                       input='key 1\nrevkey\ny\n0\n\ny\nsave\n', capture_output=True,
                       text=True, check=True)
        revoked = self.export(home, pinned)
        with self.assertRaisesRegex(rm.ManifestError, 'revoked'):
            rm.verify_signature(self.manifest, self.signature,
                                public_key=revoked, fingerprint=pinned)
        rm.verify_signature(self.manifest, next_signature, public_key=revoked,
                            fingerprint=pinned)

    def test_skipped_intermediate_rotation(self):
        keys = {}
        for name in ('a', 'b', 'c'):
            home = self.root / ('key-' + name)
            home.mkdir(mode=0o700)
            gpg(home, '--passphrase', '', '--quick-generate-key', name + ' <' + name + '@example.invalid>',
                'ed25519', 'sign', '0')
            fingerprint = self.primary(home)
            keys[name] = (home, fingerprint, self.export(home, fingerprint))
        next_signature = self.root / 'later.next.asc'
        self.write(manifest(sequence=8, next_key=keys['c'][2]))
        sign(keys['b'][0], keys['b'][1], self.manifest, self.signature)
        sign(keys['c'][0], keys['c'][1], self.manifest, next_signature)
        with self.assertRaisesRegex(rm.ManifestError, 'unpinned key'):
            rm.verify_manifest(self.manifest, self.signature, sums_path=self.sums,
                               public_key=keys['a'][2], fingerprint=keys['a'][1],
                               next_signature_path=next_signature)
        verified = rm.verify_manifest(
            self.manifest, self.signature, sums_path=self.sums,
            public_key=keys['a'][2], fingerprint=keys['a'][1],
            next_signature_path=next_signature,
            authorized_public_key=keys['b'][2], authorized_fingerprint=keys['b'][1])
        state = rm.advance_trust_state(verified, rm.check_sequence(verified),
                                       next_fingerprint=keys['c'][1])
        self.assertEqual(state['authorized_fingerprint'], keys['c'][1])
        later = manifest(sequence=9, release='1.10.5')
        self.write(later, self.root / 'final.asc', signer=keys['c'][:2])
        self.assertEqual(rm.verify_manifest(
            self.root / 'appinstall-release.json', self.root / 'final.asc',
            public_key=keys['a'][2], fingerprint=keys['a'][1],
            authorized_public_key=state['authorized_public_key'],
            authorized_fingerprint=state['authorized_fingerprint'])['sequence'], 9)


class ManifestValidationTests(unittest.TestCase):
    def parse(self, value):
        return rm.parse_manifest(json.dumps(value, sort_keys=True).encode())

    def test_valid_manifest(self):
        self.assertEqual(self.parse(manifest())['sequence'], 5)

    def test_duplicate_json_keys_are_rejected(self):
        text = json.dumps(manifest(), sort_keys=True)
        text = text.replace('"sequence": 5', '"sequence": 5, "sequence": 6')
        with self.assertRaisesRegex(rm.ManifestError, 'duplicate key'):
            rm.parse_manifest(text.encode())

    def test_wrong_types_are_rejected(self):
        for field, value in (('schema', True), ('sequence', '5'), ('sequence', True),
                             ('artifacts', {})):
            with self.subTest(field=field), self.assertRaises(rm.ManifestError):
                self.parse(manifest(**{field: value}))

    def test_invalid_version_type_is_rejected(self):
        value = manifest()
        value['release'] = 1104
        with self.assertRaises(rm.ManifestError):
            self.parse(value)

    def test_unsupported_schema(self):
        with self.assertRaisesRegex(rm.ManifestError, 'schema'):
            self.parse(manifest(schema=2))

    def test_duplicate_artifact_family(self):
        artifacts = artifact_set()
        artifacts[1]['family'] = 'arch'
        with self.assertRaisesRegex(rm.ManifestError, 'family'):
            self.parse(manifest(artifacts=artifacts))

    def test_malformed_hash(self):
        artifacts = artifact_set()
        artifacts[0]['sha256'] = 'xyz'
        with self.assertRaisesRegex(rm.ManifestError, 'digest'):
            self.parse(manifest(artifacts=artifacts))

    def test_unsafe_filename(self):
        for name in ('../evil.AppImage', '/abs/pkg.tar.zst', 'a/b.deb', 'x\ny.rpm', ''):
            artifacts = artifact_set()
            artifacts[0]['name'] = name
            with self.subTest(name=name), self.assertRaises(rm.ManifestError):
                self.parse(manifest(artifacts=artifacts))

    def test_oversized_manifest(self):
        with self.assertRaisesRegex(rm.ManifestError, 'size'):
            rm.parse_manifest(b'{' + b' ' * (rm.MAX_MANIFEST + 1))

    def test_tag_mismatch(self):
        with self.assertRaisesRegex(rm.ManifestError, 'requested'):
            rm.parse_manifest(json.dumps(manifest()).encode(), tag='v1.10.5')

    def test_version_substitution_in_filename_is_rejected(self):
        value = manifest()
        item = rm.artifact(value, 'arch')
        rm.validate_artifact_identity(value, 'arch')
        value['artifacts'][0]['name'] = 'abood-appinstall-1.10.3-1-any.pkg.tar.zst'
        with self.assertRaisesRegex(rm.ManifestError, 'version'):
            rm.validate_artifact_identity(value, 'arch')

    def test_package_metadata_substitution_is_rejected(self):
        with self.assertRaisesRegex(rm.ManifestError, 'metadata version'):
            rm.validate_artifact_identity(manifest(), 'debian',
                                          package_metadata={'name': 'abood-appinstall',
                                                            'version': '1.10.3-1'})

    def test_revision_is_positive_and_does_not_order_releases(self):
        self.assertEqual(rm.package_identity('abood-appinstall-1.10.4-2-any.pkg.tar.zst'), ('1.10.4', 2))
        self.assertEqual(rm.compare_versions('1.10.10', '1.10.9'), 1)
        self.assertEqual(rm.compare_versions('1.10.4', '1.10.4'), 0)
        with self.assertRaisesRegex(rm.ManifestError, 'revision'):
            rm.package_identity('abood-appinstall-1.10.4-0-any.pkg.tar.zst')

    def test_compare_versions_rejects_malformed_input(self):
        # U-F5: a malformed version raises a clean ManifestError, never a bare
        # int() ValueError from unvalidated parsing.
        for bad in ('1.0', 'v1.0.0', '', '1.0.0.0', '1.0.x', ' 1.0.0', None, 200):
            with self.subTest(bad=bad):
                with self.assertRaises(rm.ManifestError):
                    rm.compare_versions(bad, '1.0.0')
                with self.assertRaises(rm.ManifestError):
                    rm.compare_versions('1.0.0', bad)

    def test_sha256sums_must_match_exactly(self):
        value = manifest()
        text = rm.sha256sums_text(value)
        rm.check_sha256sums(value, text)
        with self.assertRaises(rm.ManifestError):
            rm.check_sha256sums(value, text + 'f' * 64 + '  extra.tar.gz\n')
        with self.assertRaises(rm.ManifestError):
            rm.check_sha256sums(value, text.replace('a' * 64, 'f' * 64))


class TrustStateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='appinstall-state-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        environment = patch.dict(os.environ, {
            'XDG_DATA_HOME': str(self.root / 'data'),
            'XDG_STATE_HOME': str(self.root / 'state'),
        })
        environment.start()
        self.addCleanup(environment.stop)
        self.state = self.root / 'state/appinstall/trust-state.json'

    def test_fresh_install_starts_at_zero(self):
        self.assertEqual(rm.read_trust_state(self.state)['sequence'], 0)

    def test_missing_state_with_other_appinstall_state_is_refused(self):
        self.state.parent.mkdir(parents=True)
        (self.state.parent / 'launchers.json').write_text('{}')
        with self.assertRaisesRegex(rm.TrustStateError, 'not silently reset'):
            rm.read_trust_state(self.state)

    def test_corrupt_state_is_refused_and_preserved(self):
        self.state.parent.mkdir(parents=True)
        self.state.write_text('{broken')
        with self.assertRaisesRegex(rm.TrustStateError, 'corrupt'):
            rm.read_trust_state(self.state)
        self.assertEqual(self.state.read_text(), '{broken')

    def test_advance_is_monotonic(self):
        first = manifest(sequence=5)
        digest = rm.check_sequence(first)
        rm.advance_trust_state(first, digest, self.state)
        newer = manifest(sequence=6)
        rm.advance_trust_state(newer, rm.check_sequence(newer, rm.read_trust_state(self.state)), self.state)
        self.assertEqual(rm.read_trust_state(self.state)['sequence'], 6)
        with self.assertRaisesRegex(rm.TrustStateError, 'lower'):
            rm.advance_trust_state(first, digest, self.state)
        self.assertEqual(rm.read_trust_state(self.state)['sequence'], 6)

    def test_equal_sequence_with_different_manifest_is_refused(self):
        first = manifest(sequence=5)
        digest = rm.check_sequence(first, rm.read_trust_state(self.state))
        rm.advance_trust_state(first, digest, self.state)
        other = manifest(sequence=5, published_at='2027-01-01T00:00:00Z')
        with self.assertRaisesRegex(rm.TrustStateError, 'different release'):
            rm.check_sequence(other, rm.read_trust_state(self.state))

    def test_equal_sequence_same_manifest_is_idempotent(self):
        first = manifest()
        digest = rm.check_sequence(first, rm.read_trust_state(self.state))
        rm.advance_trust_state(first, digest, self.state)
        rm.advance_trust_state(first, digest, self.state)
        self.assertEqual(rm.read_trust_state(self.state)['manifest_sha256'], digest)

    def legacy(self, version='1.10.3', context='portable-migration'):
        launcher = Path.home() / '.local/bin/abood-appinstall'
        launcher.parent.mkdir(parents=True, exist_ok=True)
        if not launcher.exists():
            launcher.write_text('#!/bin/sh\n')
            launcher.chmod(0o755)
        data = Path(os.environ['XDG_DATA_HOME']) / 'appinstall'
        data.mkdir(parents=True, exist_ok=True)
        registry = data / 'launchers.json'
        registry.write_text('{}')
        deployment = data / 'deployment.json'
        deployment.write_text('{}')
        return {'installed_version': version, 'transaction_context': context,
                'launcher': str(launcher), 'registry': str(registry),
                'deployment': str(deployment)}

    def test_bootstrap_requires_structured_legacy_evidence(self):
        for evidence in ([self.root / 'missing'], {}, {'installed_version': '1.10.3'}):
            with self.subTest(evidence=evidence), self.assertRaises(rm.TrustStateError):
                rm.bootstrap_trust_state(evidence, self.state, self.root / 'era.json')

    def test_bootstrap_refuses_signed_era_version(self):
        with self.assertRaisesRegex(rm.TrustStateError, 'unsigned'):
            rm.bootstrap_trust_state(self.legacy(version='1.10.4'), self.state, self.root / 'era.json')

    def test_bootstrap_refuses_unknown_context_and_missing_portable_deployment(self):
        with self.assertRaises(rm.TrustStateError):
            rm.bootstrap_trust_state(self.legacy(context='repair'), self.state, self.root / 'era.json')
        evidence = self.legacy()
        Path(evidence['deployment']).unlink()
        with self.assertRaises(rm.TrustStateError):
            rm.bootstrap_trust_state(evidence, self.state, self.root / 'era.json')

    def test_bootstrap_refuses_evidence_outside_installation_roots(self):
        evidence = self.legacy()
        outside = self.root / 'elsewhere.json'
        outside.write_text('{}')
        evidence['registry'] = str(outside)
        with self.assertRaisesRegex(rm.TrustStateError, 'expected AppInstall root'):
            rm.bootstrap_trust_state(evidence, self.state, self.root / 'era.json')

    def test_bootstrap_refuses_symlinked_parent_directory(self):
        evidence = self.legacy()
        real = Path(evidence['registry']).parent
        linked = self.root / 'linked-data'
        linked.symlink_to(real, target_is_directory=True)
        evidence['registry'] = str(linked / 'launchers.json')
        with self.assertRaises(rm.TrustStateError):
            rm.bootstrap_trust_state(evidence, self.state, self.root / 'era.json')

    def test_bootstrap_refuses_symlinked_evidence(self):
        evidence = self.legacy()
        link = self.root / 'link.json'
        link.symlink_to(evidence['registry'])
        evidence['registry'] = str(link)
        with self.assertRaises(rm.TrustStateError):
            rm.bootstrap_trust_state(evidence, self.state, self.root / 'era.json')

    def test_bootstrap_records_verified_legacy_identity(self):
        self.assertTrue(rm.bootstrap_trust_state(self.legacy(), self.state, self.root / 'era.json'))
        value = rm.read_trust_state(self.state, self.root / 'era.json')
        self.assertEqual(value['legacy_version'], '1.10.3')
        self.assertEqual(value['migration_context'], 'portable-migration')

    def test_bootstrap_is_explicit_unauthenticated_and_never_overwrites(self):
        evidence = self.legacy()
        self.assertTrue(rm.bootstrap_trust_state(evidence, self.state, self.root / 'era.json'))
        value = rm.read_trust_state(self.state)
        self.assertEqual(value['sequence'], 0)
        self.assertEqual(value['bootstrap'], rm.BOOTSTRAP_MARKER)
        self.assertFalse(value['authenticated'])
        self.assertFalse(rm.bootstrap_trust_state(evidence, self.state, self.root / 'era.json'))
        # A later authenticated floor is never replaced by a bootstrap.
        signed = manifest(sequence=5)
        rm.advance_trust_state(signed, rm.check_sequence(signed, rm.read_trust_state(self.state)),
                               self.state)
        self.assertFalse(rm.bootstrap_trust_state(evidence, self.state, self.root / 'era.json'))
        self.assertEqual(rm.read_trust_state(self.state)['sequence'], 5)

    def test_interrupted_marker_write_is_repaired_without_resetting_the_floor(self):
        evidence = self.root / 'evidence.json'
        launcher = self.root / 'bin/abood-appinstall'
        launcher.parent.mkdir(parents=True, exist_ok=True)
        launcher.write_text('#!/bin/sh\n'); launcher.chmod(0o755)
        registry = self.root / 'data/appinstall/launchers.json'
        registry.parent.mkdir(parents=True, exist_ok=True)
        registry.write_text('{}')
        deployment = self.root / 'data/appinstall/deployment.json'
        deployment.write_text('{}')
        value = {'schema': 1, 'authenticated': True, 'sequence': 12,
                 'manifest_sha256': 'a' * 64, 'release': '1.10.4', 'tag': 'v1.10.4',
                 'source_commit': 'b' * 40,
                 'archive': {'name': 'appinstall-1.10.4-portable.tar.gz',
                             'size': 3, 'sha256': 'c' * 64},
                 'authorized_fingerprint': None, 'authorized_public_key': None}
        evidence.write_text(json.dumps(value))
        evidence.chmod(0o600)
        with patch.dict(os.environ, {'XDG_STATE_HOME': str(self.root / 'state'),
                                     'XDG_DATA_HOME': str(self.root / 'data')}):
            state = self.root / 'state/appinstall/trust-state.json'
            era = self.root / 'state/appinstall/security-era.json'
            self.assertTrue(rm.initialize_authenticated_trust(evidence, '1.10.4', state, era))
            era.unlink()
            self.assertFalse(rm.initialize_authenticated_trust(evidence, '1.10.4', state, era))
            self.assertEqual(rm.read_trust_state(state, era)['sequence'], 12)
            self.assertIsNotNone(rm.read_security_era(era))

    def test_concurrent_bootstrap_creates_one_state(self):
        evidence = self.legacy()
        results = []
        def attempt():
            try:
                results.append(rm.bootstrap_trust_state(evidence, self.state, self.root / 'era.json'))
            except rm.TrustStateError:
                results.append(False)
        threads = [threading.Thread(target=attempt) for _ in range(4)]
        for thread in threads: thread.start()
        for thread in threads: thread.join()
        self.assertEqual(results.count(True), 1, results)
        self.assertEqual(rm.read_trust_state(self.state)['sequence'], 0)

    def test_failed_write_leaves_the_floor_unchanged_and_retry_succeeds(self):
        first = manifest(sequence=5)
        rm.advance_trust_state(first, rm.check_sequence(first, rm.read_trust_state(self.state)),
                               self.state)
        newer = manifest(sequence=6)
        with patch('release_manifest.os.replace', side_effect=OSError(errno.ENOSPC, 'full')):
            with self.assertRaises(OSError):
                rm.advance_trust_state(
                    newer, rm.check_sequence(newer, rm.read_trust_state(self.state)), self.state)
        self.assertEqual(rm.read_trust_state(self.state)['sequence'], 5)
        rm.advance_trust_state(newer, rm.check_sequence(newer, rm.read_trust_state(self.state)),
                               self.state)
        self.assertEqual(rm.read_trust_state(self.state)['sequence'], 6)

    def test_leftover_temporary_file_does_not_block_advance(self):
        self.state.parent.mkdir(parents=True)
        (self.state.parent / '.trust-state.json.tmp').write_text('stale')
        value = manifest()
        rm.advance_trust_state(value, rm.check_sequence(value, rm.read_trust_state(self.state)),
                               self.state)
        self.assertEqual(rm.read_trust_state(self.state)['sequence'], 5)

    def test_concurrent_advances_never_lower_the_floor(self):
        errors = []
        def advance(sequence):
            try:
                value = manifest(sequence=sequence)
                rm.advance_trust_state(value, rm.check_sequence(value, rm.read_trust_state(self.state)), self.state)
            except Exception as error:  # a losing race may legitimately refuse
                errors.append(error)
        threads = [threading.Thread(target=advance, args=(n,)) for n in (2, 3, 4)]
        for thread in threads: thread.start()
        for thread in threads: thread.join()
        self.assertGreaterEqual(rm.read_trust_state(self.state)['sequence'], 2)
        self.assertLessEqual(rm.read_trust_state(self.state)['sequence'], 4)


if __name__ == '__main__':
    unittest.main()
