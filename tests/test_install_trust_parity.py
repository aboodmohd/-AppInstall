"""Parity between install.sh's embedded verifier and release_manifest.py.

The installer must verify releases on a fresh system without importing
AppInstall modules, so it carries its own copy of the policy. These tests run
real GPG signatures through both implementations and require identical
accept/refuse decisions for every case.
"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import release_manifest as rm
from tests.test_release_manifest import generate_key, manifest, sign


class EmbeddedVerifierParityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix='appinstall-parity-')
        cls.root = Path(cls.temp.name)
        cls.home = cls.root / 'gnupg'
        cls.fingerprint, cls.public = generate_key(
            cls.home, 'Installer Parity <parity@example.invalid>')
        cls.script = cls.root / 'install.sh'
        text = (ROOT / 'install.sh').read_text()
        text = text.replace("RELEASE_FINGERPRINT=''",
                            "RELEASE_FINGERPRINT='" + cls.fingerprint + "'", 1)
        text = text.replace("RELEASE_PUBLIC_KEY=''",
                            "RELEASE_PUBLIC_KEY='" + cls.public + "'", 1)
        cls.script.write_text(text)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def case(self, name, *, sequence=7, mutate=None, signer_home=None, signer=None,
             remove_signature=False):
        directory = self.root / name
        directory.mkdir()
        value = manifest(sequence=sequence)
        manifest_file = directory / 'appinstall-release.json'
        manifest_file.write_text(json.dumps(value, sort_keys=True))
        signature = directory / 'appinstall-release.json.asc'
        sign(signer_home or self.home, signer or self.fingerprint, manifest_file, signature)
        (directory / 'SHA256SUMS').write_text(rm.sha256sums_text(value))
        if mutate is not None:
            mutate(directory, value)
        if remove_signature:
            signature.unlink()
        return directory, value

    def embedded(self, directory, state_home, next_signature='', authorized=None):
        snippet = (f'source "{self.script}"; '
                   f'verify_signed_release "{directory}" "abood-appinstall-1.10.4-1-any.pkg.tar.zst" '
                   f'"v1.10.4" arch "" "{next_signature}"')
        environment = dict(os.environ, XDG_STATE_HOME=str(state_home),
                           XDG_DATA_HOME=str(state_home / 'data'))
        if authorized:
            environment.update(authorized)
        result = subprocess.run(['bash', '-c', snippet], capture_output=True, text=True,
                                timeout=120, env=environment)
        return result.returncode == 0, result.stderr.strip()

    def shared(self, directory, state_home, next_signature=None, authorized=None):
        environment = patch.dict(os.environ, {
            'XDG_STATE_HOME': str(state_home), 'XDG_DATA_HOME': str(state_home / 'data')})
        environment.start()
        self.addCleanup(environment.stop)
        try:
            rm.verify_manifest(
                directory / 'appinstall-release.json',
                directory / 'appinstall-release.json.asc',
                sums_path=directory / 'SHA256SUMS', tag='v1.10.4',
                public_key=self.public, fingerprint=self.fingerprint,
                next_signature_path=next_signature,
                authorized_public_key=(authorized or {}).get('APPINSTALL_AUTHORIZED_PUBLIC_KEY'),
                authorized_fingerprint=(authorized or {}).get('APPINSTALL_AUTHORIZED_FINGERPRINT'))
            # The embedded verifier also enforces the floor; mirror the read.
            rm.check_sequence(rm.parse_manifest(
                (directory / 'appinstall-release.json').read_bytes()),
                rm.read_trust_state(state_home / 'appinstall/trust-state.json',
                                    state_home / 'appinstall/security-era.json'))
            return True, ''
        except rm.ManifestError as error:
            return False, str(error)

    def assert_parity(self, directory, state_home, expected):
        state_home.mkdir(parents=True, exist_ok=True)
        embedded_ok, embedded_error = self.embedded(directory, state_home)
        shared_ok, shared_error = self.shared(directory, state_home)
        self.assertEqual(embedded_ok, shared_ok,
                         f'installer={embedded_ok} ({embedded_error}) module={shared_ok} ({shared_error})')
        self.assertEqual(embedded_ok, expected, embedded_error)

    def test_valid_manifest_is_accepted_by_both(self):
        directory, _ = self.case('valid')
        self.assert_parity(directory, self.root / 'state-valid', True)

    def test_modified_manifest_is_refused_by_both(self):
        def mutate(directory, _):
            with (directory / 'appinstall-release.json').open('a') as stream:
                stream.write(' ')
        directory, _ = self.case('modified', mutate=mutate)
        self.assert_parity(directory, self.root / 'state-modified', False)

    def test_wrong_key_is_refused_by_both(self):
        other_home = self.root / 'other'
        other_fpr, _ = generate_key(other_home, 'Other <other@example.invalid>')
        directory, _ = self.case('wrongkey', signer_home=other_home, signer=other_fpr)
        self.assert_parity(directory, self.root / 'state-wrongkey', False)

    def test_native_recovery_keeps_the_rotation_signature(self):
        directory, _ = self.case('stage-next', sequence=8,
                                 mutate=lambda d, v: v.update(next_key='armored next key'))
        (directory / 'appinstall-release.json.next.asc').write_text('next signature')
        package = 'abood-appinstall-1.10.4-1-any.pkg.tar.zst'
        (directory / package).write_text('package bytes')
        state = self.root / 'state-stage-next'
        (state / 'appinstall').mkdir(parents=True)
        result = subprocess.run(
            ['bash', '-c',
             f'source "{self.script}"; stage_native_evidence "{directory}" "{package}"'],
            env=dict(os.environ, XDG_STATE_HOME=str(state), XDG_DATA_HOME=str(state / 'data')),
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        pending = state / 'appinstall/native-update-pending'
        self.assertEqual((pending / 'appinstall-release.json.next.asc').read_text(),
                         'next signature')

    def test_native_recorded_window_accepts_only_the_recorded_manifest(self):
        directory, value = self.case('recorded', sequence=8)
        digest = hashlib.sha256(
            json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        state = self.root / 'state-recorded'
        (state / 'appinstall').mkdir(parents=True)
        floor = state / 'appinstall/trust-state.json'
        floor.write_text(json.dumps({'schema': 1, 'sequence': 8,
                                     'manifest_sha256': digest, 'release': '1.10.4'}))
        call = (f'source "{self.script}"; '
                f'_trust_python recorded "{directory}" "" "" "" ""')
        environment = dict(os.environ, XDG_STATE_HOME=str(state),
                           XDG_DATA_HOME=str(state / 'data'))
        result = subprocess.run(['bash', '-c', call], env=environment,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        value['sequence'] = 9
        (directory / 'appinstall-release.json').write_text(json.dumps(value, sort_keys=True))
        result = subprocess.run(['bash', '-c', call], env=environment,
                                capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)

    def test_missing_signature_is_refused_by_both(self):
        directory, _ = self.case('nosig', remove_signature=True)
        self.assert_parity(directory, self.root / 'state-nosig', False)

    def test_sha256sums_mismatch_is_refused_by_both(self):
        def mutate(directory, _):
            (directory / 'SHA256SUMS').write_text('f' * 64 + '  appinstall-1.10.4-portable.tar.gz\n')
        directory, _ = self.case('sums', mutate=mutate)
        self.assert_parity(directory, self.root / 'state-sums', False)

    def test_lower_sequence_is_refused_by_both(self):
        directory, _ = self.case('lower', sequence=7)
        state = self.root / 'state-lower'
        (state / 'appinstall').mkdir(parents=True)
        (state / 'appinstall/trust-state.json').write_text(json.dumps(
            {'schema': 1, 'sequence': 9, 'manifest_sha256': 'a' * 64, 'release': '1.10.4'}))
        self.assert_parity(directory, state, False)

    def test_equal_sequence_substitution_is_refused_by_both(self):
        directory, _ = self.case('equal', sequence=7)
        state = self.root / 'state-equal'
        (state / 'appinstall').mkdir(parents=True)
        (state / 'appinstall/trust-state.json').write_text(json.dumps(
            {'schema': 1, 'sequence': 7, 'manifest_sha256': 'b' * 64, 'release': '1.10.4'}))
        self.assert_parity(directory, state, False)

    def test_missing_state_with_existing_appinstall_state_is_refused_by_both(self):
        directory, _ = self.case('missingstate')
        state = self.root / 'state-missing'
        (state / 'appinstall').mkdir(parents=True)
        (state / 'appinstall/launchers.json').write_text('{}')
        self.assert_parity(directory, state, False)

    def test_missing_floor_with_data_state_is_refused_by_both(self):
        directory, _ = self.case('data-state-no-floor')
        state = self.root / 'state-data-state-no-floor'
        data = state / 'data/appinstall'
        data.mkdir(parents=True)
        (data / 'launchers.json').write_text('{}')
        self.assert_parity(directory, state, False)

    def test_missing_state_with_launcher_backups_is_refused_by_both(self):
        directory, _ = self.case('missingbackups')
        state = self.root / 'state-missing-backups'
        (state / 'appinstall/launcher-backups').mkdir(parents=True)
        self.assert_parity(directory, state, False)

    def test_zero_sequence_requires_the_explicit_bootstrap(self):
        directory, _ = self.case('zero-plain')
        state = self.root / 'state-zero-plain'
        (state / 'appinstall').mkdir(parents=True)
        (state / 'appinstall/trust-state.json').write_text(json.dumps(
            {'schema': 1, 'sequence': 0, 'manifest_sha256': '', 'release': ''}))
        self.assert_parity(directory, state, False)

    def test_valid_bootstrap_is_accepted_by_both(self):
        for version in ('1.2.2', '1.10.3'):
            with self.subTest(version=version):
                directory, _ = self.case('zero-bootstrap-' + version)
                state = self.root / ('state-zero-bootstrap-' + version)
                (state / 'appinstall').mkdir(parents=True)
                (state / 'appinstall/trust-state.json').write_text(json.dumps(
                    {'schema': 1, 'sequence': 0, 'manifest_sha256': '', 'release': '',
                     'bootstrap': 'legacy-unsigned-migration', 'authenticated': False,
                     'legacy_version': version, 'migration_context': 'portable-migration'}))
                self.assert_parity(directory, state, True)

    def test_authenticated_state_with_bootstrap_fields_is_refused_by_both(self):
        for name, extra in (('auth-bootstrap', {'bootstrap': 'legacy-unsigned-migration'}),
                            ('auth-false', {'authenticated': False})):
            with self.subTest(name=name):
                directory, _ = self.case(name)
                state = self.root / ('state-' + name)
                (state / 'appinstall').mkdir(parents=True)
                value = {'schema': 1, 'sequence': 3, 'manifest_sha256': 'a' * 64,
                         'release': '1.10.4', **extra}
                (state / 'appinstall/trust-state.json').write_text(json.dumps(value))
                self.assert_parity(directory, state, False)

    def marker(self, state, text):
        folder = state / 'appinstall'
        folder.mkdir(parents=True, exist_ok=True)
        (folder / 'security-era.json').write_text(text)

    def test_marker_without_floor_is_refused_by_both(self):
        directory, _ = self.case('marker-no-floor')
        state = self.root / 'state-marker-no-floor'
        self.marker(state, json.dumps({'schema': 1, 'era': 1, 'policy': 'signed-updates'}))
        self.assert_parity(directory, state, False)

    def test_corrupt_marker_is_refused_by_both_even_with_a_floor(self):
        directory, _ = self.case('marker-corrupt')
        state = self.root / 'state-marker-corrupt'
        (state / 'appinstall').mkdir(parents=True)
        (state / 'appinstall/trust-state.json').write_text(json.dumps(
            {'schema': 1, 'sequence': 1, 'manifest_sha256': 'a' * 64, 'release': '1.10.4'}))
        self.marker(state, '{broken')
        self.assert_parity(directory, state, False)

    def test_valid_marker_with_matching_floor_is_accepted_by_both(self):
        directory, _ = self.case('marker-valid')
        state = self.root / 'state-marker-valid'
        (state / 'appinstall').mkdir(parents=True)
        (state / 'appinstall/trust-state.json').write_text(json.dumps(
            {'schema': 1, 'sequence': 1, 'manifest_sha256': 'a' * 64, 'release': '1.10.4'}))
        self.marker(state, json.dumps({'schema': 1, 'era': 1, 'policy': 'signed-updates'}))
        self.assert_parity(directory, state, True)

    def test_invalid_state_is_refused_by_both(self):
        directory, _ = self.case('invalidstate')
        state = self.root / 'state-invalid'
        (state / 'appinstall').mkdir(parents=True)
        (state / 'appinstall/trust-state.json').write_text(json.dumps(
            {'schema': 1, 'sequence': 1, 'manifest_sha256': 'not-a-hash', 'release': 5}))
        self.assert_parity(directory, state, False)

    def test_key_rotation_decisions_match_between_verifiers(self):
        from tests.test_release_manifest import generate_key
        new_home = self.root / 'parity-rotated-key'
        new_fpr, new_public = generate_key(new_home, 'Parity Rotation <rotate@example.invalid>')
        transition = self.case('rotation', sequence=8, mutate=lambda d, v: v.update(next_key=new_public))
        directory, value = transition
        next_signature = directory / 'appinstall-release.json.next.asc'
        sign(new_home, new_fpr, directory / 'appinstall-release.json', next_signature)
        state_home = self.root / 'state-rotation'
        state_home.mkdir(parents=True, exist_ok=True)
        embedded_ok, embedded_error = self.embedded(directory, state_home, str(next_signature))
        self.assertTrue(embedded_ok, embedded_error)
        authorized = {'APPINSTALL_AUTHORIZED_PUBLIC_KEY': new_public,
                      'APPINSTALL_AUTHORIZED_FINGERPRINT': new_fpr}
        later = self.root / 'rotation-later'
        later.mkdir()
        signed = manifest(sequence=9, release='1.10.4')
        later_file = later / 'appinstall-release.json'
        later_file.write_text(json.dumps(signed, sort_keys=True))
        sign(new_home, new_fpr, later_file, later / 'appinstall-release.json.asc')
        (later / 'SHA256SUMS').write_text(rm.sha256sums_text(signed))
        state_later = self.root / 'state-rotation-later'
        (state_later / 'appinstall').mkdir(parents=True, exist_ok=True)
        (state_later / 'appinstall/trust-state.json').write_text(json.dumps({
            'schema': 1, 'sequence': 8, 'manifest_sha256': 'a' * 64, 'release': '1.10.4',
            'authorized_fingerprint': new_fpr, 'authorized_public_key': new_public,
        }))
        embedded_ok, embedded_error = self.embedded(
            later, state_later,
            authorized={'APPINSTALL_AUTHORIZED_PUBLIC_KEY': 'malicious',
                        'APPINSTALL_AUTHORIZED_FINGERPRINT': 'A' * 40})
        shared_ok, shared_error = self.shared(later, state_later, authorized=authorized)
        self.assertTrue(embedded_ok, embedded_error)
        self.assertTrue(shared_ok, shared_error)

    def test_authorized_replacement_retires_the_original_key_in_both(self):
        from tests.test_release_manifest import generate_key
        new_home = self.root / 'parity-retire-key'
        new_fpr, new_public = generate_key(new_home, 'Retire Rotation <retire@example.invalid>')
        directory, _ = self.case('retire', sequence=6, mutate=lambda d, v: v.update(next_key=new_public))
        next_signature = directory / 'appinstall-release.json.next.asc'
        sign(new_home, new_fpr, directory / 'appinstall-release.json', next_signature)
        state_home = self.root / 'state-retire'
        (state_home / 'appinstall').mkdir(parents=True, exist_ok=True)
        (state_home / 'appinstall/trust-state.json').write_text(json.dumps({
            'schema': 1, 'sequence': 5, 'manifest_sha256': 'b' * 64, 'release': '1.10.4',
            'authorized_fingerprint': new_fpr, 'authorized_public_key': new_public,
        }))
        later = self.root / 'retire-later'
        later.mkdir()
        signed = manifest(sequence=7, release='1.10.4')
        later_file = later / 'appinstall-release.json'
        later_file.write_text(json.dumps(signed, sort_keys=True))
        (later / 'SHA256SUMS').write_text(rm.sha256sums_text(signed))
        sign(self.home, self.fingerprint, later_file, later / 'appinstall-release.json.asc')
        state_later = self.root / 'state-retire-later'
        state_later.mkdir(parents=True, exist_ok=True)
        (state_later / 'appinstall').mkdir(parents=True, exist_ok=True)
        (state_later / 'appinstall/trust-state.json').write_text(json.dumps({
            'schema': 1, 'sequence': 5, 'manifest_sha256': 'b' * 64, 'release': '1.10.4',
            'authorized_fingerprint': new_fpr, 'authorized_public_key': new_public,
        }))
        embedded_ok, embedded_error = self.embedded(later, state_later)
        shared_ok, shared_error = self.shared(
            later, state_later,
            authorized={'APPINSTALL_AUTHORIZED_PUBLIC_KEY': new_public,
                        'APPINSTALL_AUTHORIZED_FINGERPRINT': new_fpr})
        self.assertFalse(embedded_ok, 'retired key was accepted by the installer')
        self.assertFalse(shared_ok, 'retired key was accepted by the module')
        self.assertNotEqual(embedded_error, '', embedded_error)
        self.assertNotEqual(shared_error, '', shared_error)
        sign(new_home, new_fpr, later_file, later / 'appinstall-release.json.asc')
        embedded_ok, embedded_error = self.embedded(later, state_later)
        shared_ok, shared_error = self.shared(
            later, state_later,
            authorized={'APPINSTALL_AUTHORIZED_PUBLIC_KEY': new_public,
                        'APPINSTALL_AUTHORIZED_FINGERPRINT': new_fpr})
        self.assertTrue(embedded_ok, embedded_error)
        self.assertTrue(shared_ok, shared_error)

    def test_advance_refuses_unvalidated_pending_rotation(self):
        directory, _ = self.case('advance-invalid', sequence=8)
        pending = directory / 'trust-advance.json'
        state = self.root / 'state-advance-invalid'
        state.mkdir(parents=True, exist_ok=True)
        for payload in (
                {'schema': 1, 'sequence': 8, 'manifest_sha256': 'a' * 64,
                 'release': '1.10.4', 'authorized_fingerprint': 'A' * 40,
                 'authorized_public_key': 'not a key'},
                {'schema': 1, 'sequence': 8, 'manifest_sha256': 'short',
                 'release': '1.10.4'},
                {'schema': 1, 'sequence': 8, 'manifest_sha256': 'a' * 64,
                 'release': '1.10.4', 'unexpected': True}):
            with self.subTest(payload=payload):
                pending.write_text(json.dumps(payload))
                pending.chmod(0o644)
                result = subprocess.run(
                    ['bash', '-c', f'source "{self.script}"; advance_signed_release "{directory}"'],
                    env=dict(os.environ, XDG_STATE_HOME=str(state)),
                    capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertFalse((state / 'appinstall/trust-state.json').exists())

    def test_advance_records_and_never_lowers_the_floor(self):
        directory, value = self.case('advance', sequence=8)
        state = self.root / 'state-advance'
        env = dict(os.environ, XDG_STATE_HOME=str(state), XDG_DATA_HOME=str(state / 'data'))
        verify = (f'source "{self.script}"; verify_signed_release "{directory}" '
                  f'"abood-appinstall-1.10.4-1-any.pkg.tar.zst" "v1.10.4" arch')
        verified = subprocess.run(['bash', '-c', verify], env=env, capture_output=True, text=True)
        self.assertEqual(verified.returncode, 0, verified.stderr)
        advance = (f'source "{self.script}"; advance_signed_release "{directory}"')
        self.assertEqual(subprocess.run(['bash', '-c', advance], env=env,
                                        capture_output=True, text=True).returncode, 0)
        floor = json.loads((state / 'appinstall/trust-state.json').read_text())
        self.assertEqual(floor['sequence'], 8)
        lower, _ = self.case('advance-lower', sequence=5)
        result = subprocess.run(['bash', '-c',
                                 f'source "{self.script}"; advance_signed_release "{lower}"'],
                                env=env, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(json.loads((state / 'appinstall/trust-state.json').read_text())['sequence'], 8)


if __name__ == '__main__':
    unittest.main()
