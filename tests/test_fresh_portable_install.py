"""Genuine fresh signed portable installation in a disposable HOME."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.signed_release_fixture import NAMES, manifest_for, substitute_installer
from tests.test_release_manifest import generate_key, sign


class FreshPortableInstallTests(unittest.TestCase):
    def setUp(self):
        self.case = Path(tempfile.mkdtemp(prefix='appinstall-fresh-'))
        self.addCleanup(shutil.rmtree, self.case)
        self.home = self.case / 'home'
        self.home.mkdir()
        # Disposable "fresh machine": no native AppInstall package is visible.
        shims = self.case / 'shims'
        shims.mkdir()
        for tool in ('pacman', 'dpkg-query', 'rpm'):
            shim = shims / tool
            shim.write_text('#!/bin/sh\nexit 1\n')
            shim.chmod(0o755)
        self.env = dict(
            os.environ, HOME=str(self.home),
            PATH=str(shims) + os.pathsep + os.environ['PATH'],
            XDG_DATA_HOME=str(self.home / '.local/share'),
            XDG_CONFIG_HOME=str(self.home / '.config'),
            XDG_STATE_HOME=str(self.home / '.local/state'),
            QT_QPA_PLATFORM='offscreen', PYTHONDONTWRITEBYTECODE='1')
        self.gnupg = self.case / 'gnupg'
        self.fingerprint, self.public = generate_key(self.gnupg, 'Fresh <fresh@example.invalid>')
        # Build the archive from a copy whose test anchor matches the tree, so
        # the installer's tree-versus-archive check can be exercised genuinely.
        checkout = self.case / 'checkout'
        shutil.copytree(ROOT, checkout, ignore=shutil.ignore_patterns('.git', 'dist'))
        temporary = checkout / 'install-user.sh.new'
        substitute_installer(checkout / 'install-user.sh', temporary,
                             self.fingerprint, self.public)
        os.replace(temporary, checkout / 'install-user.sh')
        dist = self.case / 'dist'
        subprocess.run(['bash', 'tools/build_portable.sh', str(dist)], cwd=checkout,
                       check=True, capture_output=True, timeout=120)
        self.archive = next(dist.glob('appinstall-*-portable.tar.gz'))
        self.version = self.archive.name.split('-')[1]
        extract = self.case / 'extract'
        extract.mkdir()
        subprocess.run(['tar', '-xzf', str(self.archive), '-C', str(extract)],
                       check=True, timeout=60)
        self.source = extract / ('appinstall-' + self.version)

    def release(self, sequence=50, archive=None, signer=None, mutate=None, name=None):
        archive = Path(archive or self.archive)
        placeholders = self.case / ('unused-' + str(sequence))
        placeholders.mkdir(exist_ok=True)
        artifacts = {'portable': archive}
        for family, pattern in NAMES.items():
            if family != 'portable':
                path = placeholders / pattern.format(v=self.version)
                path.write_text('unused test asset\n')
                artifacts[family] = path
        metadata = manifest_for(self.version, artifacts, sequence)
        if mutate:
            mutate(metadata)
        label = name or ('release-' + str(sequence))
        manifest = self.case / (label + '.json')
        manifest.write_text(json.dumps(metadata, sort_keys=True))
        signature = self.case / (label + '.asc')
        sign(signer[0] if signer else self.gnupg,
             signer[1] if signer else self.fingerprint, manifest, signature)
        return manifest, signature

    def install(self, manifest, signature, archive=None, source=None, next_signature=None):
        extra = (['--release-next-signature', str(next_signature)]
                 if next_signature else [])
        return subprocess.run(
            ['bash', str((source or self.source) / 'install-user.sh'),
             '--release-manifest', str(manifest),
             '--release-signature', str(signature),
             '--release-archive', str(archive or self.archive), *extra],
            cwd=str(source or self.source), env=self.env,
            capture_output=True, text=True, timeout=180)

    def trust_state(self):
        return self.home / '.local/state/appinstall/trust-state.json'

    def test_authenticated_fresh_install_records_the_verified_sequence(self):
        manifest, signature = self.release(sequence=50)
        result = self.install(manifest, signature)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        floor = json.loads(self.trust_state().read_text())
        self.assertEqual(floor['sequence'], 50)
        self.assertEqual(floor['release'], self.version)
        self.assertTrue((self.home / '.local/state/appinstall/security-era.json').is_file())
        self.assertTrue((self.home / '.local/bin/abood-appinstall').is_file())

    def test_first_update_after_fresh_install_advances_the_floor(self):
        manifest, signature = self.release(sequence=50)
        self.assertEqual(self.install(manifest, signature).returncode, 0)
        later, later_signature = self.release(sequence=51, name='later')
        code = '''
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import release_manifest as rm
manifest = json.loads(Path(sys.argv[2]).read_text())
digest = rm.check_sequence(manifest)
rm.advance_trust_state(manifest, digest)
print(rm.read_trust_state()["sequence"])
'''
        result = subprocess.run(
            [sys.executable, '-c', code, str(self.home / '.local/share/appinstall'), str(later)],
            env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), '51')

    def test_invalid_signature_and_modified_archive_install_nothing(self):
        other = self.case / 'other'
        other.mkdir()
        other_fpr, _ = generate_key(other, 'Other <other@example.invalid>')
        manifest, signature = self.release(signer=(other, other_fpr))
        result = self.install(manifest, signature)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertFalse((self.home / '.local/bin/abood-appinstall').exists())
        self.assertFalse(self.trust_state().exists())

        manifest, signature = self.release(sequence=51)
        modified = self.case / self.archive.name
        data = self.archive.read_bytes()
        modified.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
        result = self.install(manifest, signature, modified)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertFalse((self.home / '.local/bin/abood-appinstall').exists())
        self.assertFalse(self.trust_state().exists())

    def test_transition_fresh_install_records_the_authorized_key(self):
        rotation = self.case / 'rotation'
        rotation.mkdir()
        new_fpr, new_public = generate_key(rotation, 'Rotation <rotation@example.invalid>')
        manifest, signature = self.release(
            sequence=50, mutate=lambda value: value.update(next_key=new_public))
        next_signature = self.case / 'next.asc'
        sign(rotation, new_fpr, manifest, next_signature)
        result = self.install(manifest, signature, next_signature=next_signature)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        floor = json.loads(self.trust_state().read_text())
        self.assertEqual(floor['authorized_fingerprint'], new_fpr)
        self.assertIn('BEGIN PGP PUBLIC KEY BLOCK', floor['authorized_public_key'])

    def test_transition_without_valid_next_signature_installs_nothing(self):
        rotation = self.case / 'rotation'
        rotation.mkdir()
        new_fpr, new_public = generate_key(rotation, 'Rotation <rotation@example.invalid>')
        manifest, signature = self.release(
            sequence=50, mutate=lambda value: value.update(next_key=new_public))
        next_signature = self.case / 'next.asc'
        sign(self.gnupg, self.fingerprint, manifest, next_signature)
        result = self.install(manifest, signature, next_signature=next_signature)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertFalse(self.trust_state().exists())

    def test_installed_tree_must_match_the_signed_archive(self):
        manifest, signature = self.release(sequence=50)
        faulty = self.case / 'faulty'
        shutil.copytree(self.source, faulty)
        with (faulty / 'manager_qml.py').open('a') as stream:
            stream.write('\n# modified after extraction\n')
        result = self.install(manifest, signature, source=faulty)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn('differs from the signed archive', result.stderr)
        self.assertFalse((self.home / '.local/bin/abood-appinstall').exists())
        self.assertFalse(self.trust_state().exists())

    def test_interrupted_floor_write_is_recovered_from_evidence(self):
        manifest, signature = self.release(sequence=50)
        self.assertEqual(self.install(manifest, signature).returncode, 0)
        value = json.loads(manifest.read_text())
        canonical = json.dumps(value, sort_keys=True, separators=(',', ':')).encode()
        portable = next(item for item in value['artifacts'] if item['family'] == 'portable')
        evidence = self.home / '.local/state/appinstall/authenticated-install.json'
        evidence.write_text(json.dumps({
            'schema': 1, 'authenticated': True, 'sequence': 50,
            'manifest_sha256': hashlib.sha256(canonical).hexdigest(),
            'release': self.version, 'tag': 'v' + self.version,
            'source_commit': value['source_commit'],
            'archive': {'name': portable['name'], 'size': portable['size'],
                        'sha256': portable['sha256']},
            'authorized_fingerprint': None, 'authorized_public_key': None,
        }))
        evidence.chmod(0o600)
        self.trust_state().unlink()
        (self.home / '.local/state/appinstall/security-era.json').unlink()
        result = self.install(manifest, signature)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads(self.trust_state().read_text())['sequence'], 50)
        self.assertFalse(evidence.exists())

    def test_existing_signed_era_install_without_floor_still_refuses(self):
        installed = self.home / '.local/bin/abood-appinstall'
        installed.parent.mkdir(parents=True)
        installed.write_bytes((self.source / 'appinstall').read_bytes())
        installed.chmod(0o755)
        manifest, signature = self.release(sequence=50)
        result = self.install(manifest, signature)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn('automatic bootstrap is refused', result.stderr)
        self.assertFalse(self.trust_state().exists())

    def test_deleted_floor_is_not_silently_reset(self):
        manifest, signature = self.release(sequence=50)
        self.assertEqual(self.install(manifest, signature).returncode, 0)
        self.trust_state().unlink()
        code = ('import sys; sys.path.insert(0, sys.argv[1]); import release_manifest as rm; '
                'rm.read_trust_state()')
        result = subprocess.run(
            [sys.executable, '-c', code, str(self.home / '.local/share/appinstall')],
            env=self.env, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('not silently reset', result.stderr)

    # --- U-F2 regression: a fresh authenticated install must never silently
    # discard its trust evidence when a differing floor already exists. ---

    def evidence_path(self):
        return self.home / '.local/state/appinstall/authenticated-install.json'

    def build_evidence(self, sequence, manifest_sha256):
        # Build a schema-valid evidence record describing the installed release.
        portable = next(item for item in json.loads(
            (self.case / 'release-50.json').read_text())['artifacts']
            if item['family'] == 'portable')
        return {
            'schema': 1, 'authenticated': True, 'sequence': sequence,
            'manifest_sha256': manifest_sha256, 'release': self.version,
            'tag': 'v' + self.version, 'source_commit': 'a' * 40,
            'archive': {'name': portable['name'], 'size': portable['size'],
                        'sha256': portable['sha256']},
            'authorized_fingerprint': None, 'authorized_public_key': None,
        }

    def write_evidence(self, sequence, manifest_sha256):
        path = self.evidence_path()
        path.write_text(json.dumps(self.build_evidence(sequence, manifest_sha256)))
        path.chmod(0o600)
        return path

    def run_integration(self):
        return subprocess.run(
            [sys.executable, str(ROOT / 'integration.py')],
            env=self.env, capture_output=True, text=True, timeout=180)

    def test_differing_floor_preserves_evidence_and_refuses(self):
        manifest, signature = self.release(sequence=50)
        self.assertEqual(self.install(manifest, signature).returncode, 0)
        floor = json.loads(self.trust_state().read_text())
        # A second, differing authenticated install arrives with evidence that
        # does not match the committed floor (higher sequence, different hash).
        other_hash = hashlib.sha256(b'differing').hexdigest()
        evidence = self.write_evidence(floor['sequence'] + 1, other_hash)
        before = evidence.read_bytes()
        result = self.run_integration()
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn('differing trust floor', result.stderr)
        # The evidence must still be on disk, byte-for-byte, and the floor untouched.
        self.assertTrue(evidence.is_file())
        self.assertEqual(evidence.read_bytes(), before)
        self.assertEqual(json.loads(self.trust_state().read_text()), floor)

    def test_matching_floor_consumes_evidence(self):
        manifest, signature = self.release(sequence=50)
        self.assertEqual(self.install(manifest, signature).returncode, 0)
        floor = json.loads(self.trust_state().read_text())
        # Re-running the source registration with evidence that matches the
        # existing floor is the interrupted-write recovery case: consume it.
        evidence = self.write_evidence(floor['sequence'], floor['manifest_sha256'])
        result = self.run_integration()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(evidence.exists())
        self.assertEqual(json.loads(self.trust_state().read_text())['sequence'], 50)


if __name__ == '__main__':
    unittest.main()
