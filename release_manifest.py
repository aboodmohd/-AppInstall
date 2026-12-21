#!/usr/bin/env python3
"""Authenticated AppInstall release manifests.

The signature over the exact manifest bytes is verified BEFORE the manifest is
parsed. Verification uses gpgv with an isolated keyring containing only the
pinned public key, never the user's keyring, and never a key downloaded with
the release.

No environment variable or configuration can disable these checks.
"""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile

PRODUCT = 'abood-appinstall'
REPOSITORY = 'https://github.com/aboodmohd/-AppInstall'
CHANNEL = 'stable'

# The owner installs the production key here after approval. Empty means
# "no key configured": verification refuses rather than skipping.
KEY_FINGERPRINT = 'CD608392ABEF4574601F4F49C0DB2D1FC75C80DE'
PUBLIC_KEY = """-----BEGIN PGP PUBLIC KEY BLOCK-----

mDMEaxkfaRYJKwYBBAHaRw8BAQdA5KoVfGcG/XnVLPbLiXhxYCxv84d4KJ+Y6EG6
scMt8AO0JkFwcEluc3RhbGwgUmVsZWFzZSA8cmVsZWFzZUBsb2NhbGhvc3Q+iJAE
ExYKADgWIQTNYIOSq+9FdGAfT0nA2y0fx1yA3gUCaxkfaQIbAQULCQgHAgYVCgkI
CwIEFgIDAQIeAQIXgAAKCRDA2y0fx1yA3uj/AQCleAZ/3kXImTPdvM8pO278sPWK
6/9aQyMiMZL9NgDrVwD+ITAPDOZh9hZFXuyH0heEHJK8kFnyuPMdOCcuIlb7HgW4
MwRrGSArFgkrBgEEAdpHDwEBB0BaAl8CJ3D/fc0//XQWA81vieXE9xsQ6junaiFJ
ETv9pYj1BBgWCgAmFiEEzWCDkqvvRXRgH09JwNstH8dcgN4FAmsZICsCGwIFCQPC
ZwAAgQkQwNstH8dcgN52IAQZFgoAHRYhBIdarCr/q6H97ebNXIrUqrNS43OWBQJr
GSArAAoJEIrUqrNS43OW4GUBAOtuD1yWt3IEP0Ijhp7MnGhJyTQh1df7/CrqK/8Y
4OQjAQDNm3xzwRBESrbX3tvfRQocE0E2o7G81GSPdGkLXnarAJJvAQDx4fROLfJS
WTdjmlDaGIhICUYuLbuvsxoS2xsUBslYBAD/TQ5xMwdHieiVg76wnXs3iLoze+XB
E/9UidNymCpknQ4=
=2wRr
-----END PGP PUBLIC KEY BLOCK-----
"""

MAX_MANIFEST = 64 * 1024
MAX_SIGNATURE = 16 * 1024
MAX_KEY = 32 * 1024
MAX_SEQUENCE = 10 ** 9
BOOTSTRAP_MARKER = 'legacy-unsigned-migration'
UNSIGNED_MAX_VERSION = '1.10.3'
MIGRATION_CONTEXTS = ('portable-migration', 'native-migration')
SECURITY_ERA_POLICY = 'signed-updates'
SECURITY_ERA = 1
MAX_ARTIFACT = 4 * 1024 ** 3
FAMILIES = ('arch', 'debian', 'fedora', 'portable')
SHA256 = re.compile(r'[0-9a-f]{64}')
COMMIT = re.compile(r'[0-9a-f]{40}')
VERSION = re.compile(r'[0-9]+\.[0-9]+\.[0-9]+')
FINGERPRINT = re.compile(r'[0-9A-F]{40}')
TIMESTAMP = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z')
SAFE_NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9._+~-]{0,199}')
PACKAGE_PATTERNS = {
    'arch': re.compile(r'abood-appinstall-([0-9]+\.[0-9]+\.[0-9]+)-([0-9]+)-any\.pkg\.tar\.zst'),
    'debian': re.compile(r'abood-appinstall_([0-9]+\.[0-9]+\.[0-9]+)-([0-9]+)_all\.deb'),
    'fedora': re.compile(r'abood-appinstall-([0-9]+\.[0-9]+\.[0-9]+)-([0-9]+)\.noarch\.rpm'),
    'portable': re.compile(r'appinstall-([0-9]+\.[0-9]+\.[0-9]+)-portable\.tar\.gz'),
}
MANIFEST_KEYS = {'schema', 'product', 'repository', 'release', 'tag', 'channel',
                 'sequence', 'published_at', 'source_commit', 'next_key', 'artifacts'}
ARTIFACT_KEYS = {'family', 'name', 'size', 'sha256'}


class ManifestError(RuntimeError):
    """A release could not be authenticated; nothing must be installed."""


class TrustStateError(ManifestError):
    """The anti-replay state is missing, corrupt or inconsistent."""


def _reject_duplicates(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ManifestError('Release manifest contains a duplicate key: ' + str(key))
        result[key] = value
    return result


def _is_int(value):
    return type(value) is int


def parse_manifest(data, *, tag=None, expected_names=None):
    """Validate a manifest that has ALREADY been authenticated."""
    if not isinstance(data, (bytes, bytearray)):
        raise ManifestError('Release manifest must be bytes.')
    if len(data) > MAX_MANIFEST:
        raise ManifestError('Release manifest exceeds the size limit.')
    try:
        text = bytes(data).decode('utf-8')
    except UnicodeError as error:
        raise ManifestError('Release manifest is not UTF-8.') from error
    try:
        manifest = json.loads(text, object_pairs_hook=_reject_duplicates)
    except ManifestError:
        raise
    except ValueError as error:
        raise ManifestError('Release manifest is not valid JSON: ' + str(error)) from error
    if not isinstance(manifest, dict) or set(manifest) != MANIFEST_KEYS:
        raise ManifestError('Release manifest has missing or unknown fields.')
    if not _is_int(manifest['schema']) or manifest['schema'] != 1:
        raise ManifestError('Unsupported release manifest schema.')
    if manifest['product'] != PRODUCT or manifest['repository'] != REPOSITORY:
        raise ManifestError('Release manifest is for a different product or repository.')
    if manifest['channel'] != CHANNEL:
        raise ManifestError('Release manifest is not for the stable channel.')
    release, release_tag = manifest['release'], manifest['tag']
    if not isinstance(release, str) or not VERSION.fullmatch(release):
        raise ManifestError('Release manifest has an invalid version.')
    if release_tag != 'v' + release:
        raise ManifestError('Release manifest tag does not match its version.')
    if tag is not None and release_tag != tag:
        raise ManifestError('Release manifest does not match the requested release tag.')
    if not _is_int(manifest['sequence']) or not 1 <= manifest['sequence'] <= MAX_SEQUENCE:
        raise ManifestError('Release manifest has an invalid sequence.')
    if not isinstance(manifest['published_at'], str) or not TIMESTAMP.fullmatch(manifest['published_at']):
        raise ManifestError('Release manifest has an invalid publication time.')
    if not isinstance(manifest['source_commit'], str) or not COMMIT.fullmatch(manifest['source_commit']):
        raise ManifestError('Release manifest has an invalid source commit.')
    if manifest['next_key'] is not None:
        key = manifest['next_key']
        if not isinstance(key, str) or len(key) > MAX_KEY or 'PRIVATE KEY' in key:
            raise ManifestError('Release manifest has an invalid next key.')
    artifacts = manifest['artifacts']
    if not isinstance(artifacts, list) or len(artifacts) != len(FAMILIES):
        raise ManifestError('Release manifest must describe exactly four artifacts.')
    seen_families, seen_names = set(), set()
    for item in artifacts:
        if not isinstance(item, dict) or set(item) != ARTIFACT_KEYS:
            raise ManifestError('Release manifest artifact fields are invalid.')
        family, name = item['family'], item['name']
        if family not in FAMILIES or family in seen_families:
            raise ManifestError('Release manifest repeats or invents an artifact family.')
        if not isinstance(name, str) or not SAFE_NAME.fullmatch(name) or name in seen_names:
            raise ManifestError('Release manifest has an unsafe or duplicate artifact name.')
        if not _is_int(item['size']) or not 0 < item['size'] <= MAX_ARTIFACT:
            raise ManifestError('Release manifest has an invalid artifact size.')
        if not isinstance(item['sha256'], str) or not SHA256.fullmatch(item['sha256']):
            raise ManifestError('Release manifest has an invalid artifact digest.')
        seen_families.add(family)
        seen_names.add(name)
    if seen_families != set(FAMILIES):
        raise ManifestError('Release manifest is missing an artifact family.')
    if expected_names:
        for family, name in expected_names.items():
            if name and artifact(manifest, family)['name'] != name:
                raise ManifestError('Release asset name changed for ' + family + '.')
    return manifest


def artifact(manifest, family):
    for item in manifest['artifacts']:
        if item['family'] == family:
            return item
    raise ManifestError('Release manifest has no ' + family + ' artifact.')


def package_identity(name):
    """Return (version, revision) from an AppInstall artifact filename."""
    for family, pattern in PACKAGE_PATTERNS.items():
        match = pattern.fullmatch(name)
        if match:
            version, revision = match.group(1), int(match.group(2))
            if revision < 1:
                raise ManifestError('Package revision must be positive.')
            return version, revision
    raise ManifestError('Unrecognized AppInstall artifact name: ' + str(name))


def compare_versions(first, second):
    """Order release versions numerically; revisions do not order releases.

    U-F5: both inputs must be well-formed dotted triples; a malformed version
    raises a clean ManifestError instead of an unvalidated int() ValueError.
    """
    if not isinstance(first, str) or not VERSION.fullmatch(first):
        raise ManifestError('Invalid release version for comparison: ' + repr(first))
    if not isinstance(second, str) or not VERSION.fullmatch(second):
        raise ManifestError('Invalid release version for comparison: ' + repr(second))
    left, right = tuple(map(int, first.split('.'))), tuple(map(int, second.split('.')))
    return (left > right) - (left < right)


def validate_artifact_identity(manifest, family, *, package_metadata=None):
    """The artifact's own version must match the signed manifest."""
    item = artifact(manifest, family)
    version, _ = package_identity(item['name'])
    if version != manifest['release']:
        raise ManifestError('Artifact filename version does not match the manifest.')
    if package_metadata:
        if package_metadata.get('name') not in (None, PRODUCT):
            raise ManifestError('Package name does not match the release product.')
        if package_metadata.get('version') and str(package_metadata['version']).split('-')[0] != manifest['release']:
            raise ManifestError('Package metadata version does not match the manifest.')
    return item


def sha256sums_text(manifest):
    return ''.join(f"{item['sha256']}  {item['name']}\n" for item in manifest['artifacts'])


def check_sha256sums(manifest, text):
    """SHA256SUMS must be exactly the authenticated artifact set."""
    lines = []
    for line in text.splitlines():
        match = re.fullmatch(r'([0-9a-fA-F]{64}) [ *](.+)', line)
        if not match:
            raise ManifestError('SHA256SUMS contains an invalid line.')
        lines.append((match.group(1).lower(), match.group(2)))
    expected = [(item['sha256'], item['name']) for item in manifest['artifacts']]
    if sorted(lines) != sorted(expected):
        raise ManifestError('SHA256SUMS does not match the authenticated manifest.')
    return True


def _run_keyring(public_key, fingerprint):
    if not public_key or not fingerprint:
        raise ManifestError('No release verification key is pinned; refusing to trust this release.')
    if not isinstance(fingerprint, str) or not FINGERPRINT.fullmatch(fingerprint):
        raise ManifestError('The pinned release fingerprint is malformed.')
    if 'PRIVATE KEY' in public_key or len(public_key) > MAX_KEY:
        raise ManifestError('The pinned release key is invalid.')
    for tool in ('gpg', 'gpgv'):
        if not shutil.which(tool):
            raise ManifestError(tool + ' is required to verify releases; install gnupg.')
    return fingerprint


def verify_signature(manifest_path, signature_path, *, public_key=None,
                     fingerprint=None, timeout=30):
    """Verify the detached signature over exact bytes with an isolated keyring."""
    public_key = PUBLIC_KEY if public_key is None else public_key
    fingerprint = KEY_FINGERPRINT if fingerprint is None else fingerprint
    fingerprint = _run_keyring(public_key, fingerprint)
    manifest_path, signature_path = Path(manifest_path), Path(signature_path)
    for path in (manifest_path, signature_path):
        if path.is_symlink() or not path.is_file():
            raise ManifestError('Signature input is not a regular file: ' + str(path))
    if manifest_path.stat().st_size > MAX_MANIFEST or signature_path.stat().st_size > MAX_SIGNATURE:
        raise ManifestError('Manifest or signature exceeds the size limit.')
    with tempfile.TemporaryDirectory(prefix='appinstall-trust-') as folder:
        home = Path(folder)
        home.chmod(0o700)
        env = dict(os.environ, GNUPGHOME=str(home), LC_ALL='C')
        imported = subprocess.run(['gpg', '--batch', '--quiet', '--import'],
                                  input=public_key.encode(), env=env,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  timeout=timeout)
        if imported.returncode:
            raise ManifestError('The pinned public key could not be loaded.')
        listing = subprocess.run(['gpg', '--batch', '--with-colons', '--fingerprint'],
                                 env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 text=True, timeout=timeout)
        if fingerprint not in listing.stdout:
            raise ManifestError('The pinned key does not contain the expected fingerprint.')
        keyring = home / 'pubring.kbx'
        if not keyring.is_file():
            raise ManifestError('The isolated keyring was not created.')
        result = subprocess.run(
            ['gpgv', '--status-fd', '1', '--keyring', str(keyring),
             str(signature_path), str(manifest_path)],
            env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, timeout=timeout)
        status = result.stdout
        valid = [line.split()[11] for line in status.splitlines()
                 if line.startswith('[GNUPG:] VALIDSIG') and len(line.split()) > 11]
        signers = [line.split()[2] for line in status.splitlines()
                   if line.startswith('[GNUPG:] VALIDSIG') and len(line.split()) > 2]
        # A revoked or expired sibling subkey must not invalidate a signature
        # made by another subkey of the same pinned primary key.
        unusable = [line.split()[2] for line in status.splitlines()
                    if line.startswith(('[GNUPG:] EXPKEYSIG', '[GNUPG:] REVKEYSIG'))
                    and len(line.split()) > 2]
        signer_unusable = any(fingerprint.endswith(item)
                              for item in unusable for fingerprint in signers)
        key_unusable = '[GNUPG:] KEYEXPIRED' in status or '[GNUPG:] KEYREVOKED' in status
        if result.returncode or signer_unusable or key_unusable or valid != [fingerprint]:
            raise ManifestError('Release signature is missing, invalid, expired, revoked or from an unpinned key.')
    return True


def public_key_fingerprint(public_key, timeout=30):
    """Return the single fingerprint contained in an armored public key."""
    if (not isinstance(public_key, str) or not public_key
            or len(public_key) > MAX_KEY or 'PRIVATE KEY' in public_key
            or 'BEGIN PGP PUBLIC KEY BLOCK' not in public_key):
        raise ManifestError('The rotation key is not a valid public key block.')
    with tempfile.TemporaryDirectory(prefix='appinstall-rotation-') as folder:
        home = Path(folder)
        home.chmod(0o700)
        env = dict(os.environ, GNUPGHOME=str(home), LC_ALL='C')
        imported = subprocess.run(['gpg', '--batch', '--quiet', '--import'],
                                  input=public_key.encode(), env=env,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  timeout=timeout)
        if imported.returncode:
            raise ManifestError('The rotation key could not be imported.')
        listing = subprocess.run(['gpg', '--batch', '--with-colons', '--fingerprint'],
                                 env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 text=True, timeout=timeout)
        primary, current_is_primary = [], False
        for line in listing.stdout.splitlines():
            if line.startswith('pub:'):
                current_is_primary = True
            elif line.startswith('sub:'):
                current_is_primary = False
            elif line.startswith('fpr:') and current_is_primary:
                primary.append(line.split(':')[9])
    if len(primary) != 1 or not FINGERPRINT.fullmatch(primary[0]):
        raise ManifestError('The rotation key must contain exactly one primary fingerprint.')
    return primary[0]


def verify_manifest(manifest_path, signature_path, *, sums_path=None, tag=None,
                    expected_names=None, public_key=None, fingerprint=None,
                    next_signature_path=None, authorized_public_key=None,
                    authorized_fingerprint=None):
    """Verify then parse then cross-check SHA256SUMS. Never executes a release.

    Once a replacement key has been authorized and recorded in trust state,
    it is the only accepted signing authority: the original pinned key is
    retired, not tried as a fallback.
    """
    if authorized_public_key and authorized_fingerprint:
        verify_signature(manifest_path, signature_path,
                         public_key=authorized_public_key,
                         fingerprint=authorized_fingerprint)
    else:
        verify_signature(manifest_path, signature_path, public_key=public_key,
                         fingerprint=fingerprint)
    manifest = parse_manifest(Path(manifest_path).read_bytes(), tag=tag,
                              expected_names=expected_names)
    if sums_path is not None:
        sums_file = Path(sums_path)
        if sums_file.stat().st_size > MAX_MANIFEST:
            raise ManifestError('SHA256SUMS exceeds the size limit.')
        check_sha256sums(manifest, sums_file.read_text(encoding='utf-8'))
    if manifest['next_key'] is not None:
        if next_signature_path is None:
            raise ManifestError('Key rotation requires a second signature.')
        verify_signature(manifest_path, next_signature_path,
                         public_key=manifest['next_key'],
                         fingerprint=public_key_fingerprint(manifest['next_key']))
    return manifest


# ── anti-replay trust state ──────────────────────────────────────────────────

def security_era_path():
    return trust_state_path().parent / 'security-era.json'


def read_security_era(path=None):
    """Return the validated marker, or None when it was never established."""
    path = Path(path) if path is not None else security_era_path()
    for parent in path.parents:
        if parent.is_symlink():
            raise TrustStateError('Security-era marker path crosses a symbolic link.')
    if not path.exists():
        if path.is_symlink():
            raise TrustStateError('Security-era marker is a symbolic link; refusing it.')
        return None
    if path.is_symlink():
        raise TrustStateError('Security-era marker is a symbolic link; refusing it.')
    if not path.is_file():
        raise TrustStateError('Security-era marker is not a regular file; refusing it.')
    for parent in path.parents:
        if parent.is_symlink():
            raise TrustStateError('Security-era marker path crosses a symbolic link.')
    try:
        value = json.loads(path.read_text(encoding='utf-8'),
                           object_pairs_hook=_reject_duplicates)
    except (OSError, ValueError, ManifestError) as error:
        raise TrustStateError('Security-era marker is corrupt; it was preserved. '
                              'Recovery is required: ' + str(error)) from error
    if (not isinstance(value, dict)
            or set(value) != {'schema', 'era', 'policy'}
            or value.get('schema') != 1
            or type(value.get('era')) is not int or value['era'] != SECURITY_ERA
            or value.get('policy') != SECURITY_ERA_POLICY):
        raise TrustStateError('Security-era marker is invalid; it was preserved. '
                              'Recovery is required.')
    return value


def _write_security_era(path):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    value = {'schema': 1, 'era': SECURITY_ERA, 'policy': SECURITY_ERA_POLICY}
    temporary = path.with_name('.' + path.name + '.' + os.urandom(8).hex() + '.tmp')
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, 'w', encoding='utf-8') as stream:
        json.dump(value, stream, sort_keys=True)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)
    directory = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def establish_security_era(path=None):
    """Adopt the signed-update policy once; never reset or overwrite it."""
    path = Path(path) if path is not None else security_era_path()
    if read_security_era(path):
        return False
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (path.parent / '.trust-state.lock').open('a') as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        try:
            if read_security_era(path):
                return False
            _write_security_era(path)
            return True
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def trust_state_path():
    return Path(os.environ.get('XDG_STATE_HOME', Path.home() / '.local/state')
                ) / 'appinstall/trust-state.json'


def _other_state_present(state_dir):
    for name in ('launchers.json', 'deployment.json', 'containers', 'launchers',
                 'launcher-backups'):
        if (state_dir / name).exists():
            return True
    data_dir = Path(os.environ.get('XDG_DATA_HOME', Path.home() / '.local/share')) / 'appinstall'
    for name in ('launchers.json', 'deployment.json', 'containers', 'launchers',
                 'launcher-backups'):
        if (data_dir / name).exists():
            return True
    return False


def read_trust_state(path=None, era_path=None):
    """Return the floor, refusing to reset established protection to zero."""
    path = Path(path) if path is not None else trust_state_path()
    marker = read_security_era(era_path)
    if not path.is_file() and marker is not None:
        raise TrustStateError(
            'Trust state is missing although the signed-update security era is established. '
            'Protection is not silently reset; recovery is required.')
    if not path.is_file():
        if path.is_symlink():
            raise TrustStateError('Trust state is a symbolic link; refusing it.')
        if _other_state_present(path.parent):
            raise TrustStateError(
                'Trust state is missing although AppInstall state exists. Restore it or seek support; '
                'protection is not silently reset.')
        return {'schema': 1, 'sequence': 0, 'manifest_sha256': '', 'release': ''}
    try:
        if path.is_symlink():
            raise ValueError('symbolic link')
        value = json.loads(path.read_text(encoding='utf-8'),
                           object_pairs_hook=_reject_duplicates)
    except (OSError, ValueError, ManifestError) as error:
        raise TrustStateError('Trust state is corrupt; it was preserved. Recovery is required: ' + str(error)) from error
    _validate_trust_state(value)
    return value


def _validate_trust_state(value):
    """Enforce exactly two states: bootstrap pending or authenticated."""
    allowed = {'schema', 'sequence', 'manifest_sha256', 'release',
               'bootstrap', 'authenticated', 'legacy_version', 'migration_context',
               'authorized_fingerprint', 'authorized_public_key'}
    if (not isinstance(value, dict) or value.get('schema') != 1
            or not _is_int(value.get('sequence')) or value['sequence'] < 0
            or not isinstance(value.get('manifest_sha256'), str)
            or not isinstance(value.get('release'), str)
            or not set(value).issubset(allowed)):
        raise TrustStateError('Trust state is invalid; it was preserved. Recovery is required.')
    sequence, digest, release = value['sequence'], value['manifest_sha256'], value['release']
    if sequence == 0:
        legacy = value.get('legacy_version', '')
        context = value.get('migration_context', '')
        if not (digest == '' and release == ''
                and value.get('bootstrap') == BOOTSTRAP_MARKER
                and value.get('authenticated') is False
                and isinstance(legacy, str) and VERSION.fullmatch(legacy)
                and _version_tuple(legacy) <= _version_tuple(UNSIGNED_MAX_VERSION)
                and context in MIGRATION_CONTEXTS):
            raise TrustStateError(
                'Zero-sequence trust state must be the explicit unauthenticated legacy bootstrap; '
                'it was preserved. Recovery is required.')
    else:
        if (not SHA256.fullmatch(digest) or not VERSION.fullmatch(release)
                or 'bootstrap' in value or value.get('authenticated') is False
                or 'legacy_version' in value or 'migration_context' in value):
            raise TrustStateError(
                'Authenticated trust state is inconsistent; it was preserved. Recovery is required.')
        authorized_fingerprint = value.get('authorized_fingerprint')
        authorized_public_key = value.get('authorized_public_key')
        if authorized_fingerprint is not None or authorized_public_key is not None:
            if (not isinstance(authorized_fingerprint, str)
                    or not FINGERPRINT.fullmatch(authorized_fingerprint)
                    or not isinstance(authorized_public_key, str)
                    or len(authorized_public_key) > MAX_KEY
                    or 'PRIVATE KEY' in authorized_public_key
                    or 'BEGIN PGP PUBLIC KEY BLOCK' not in authorized_public_key):
                raise TrustStateError(
                    'Authorized rotation key in trust state is invalid; recovery is required.')


def check_sequence(manifest, state=None):
    """Refuse lower sequences and different manifests claiming the same one."""
    state = state if state is not None else read_trust_state()
    digest = hashlib.sha256(json.dumps(manifest, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    if manifest['sequence'] < state['sequence']:
        raise TrustStateError(
            f"Release sequence {manifest['sequence']} is older than the trusted {state['sequence']}; "
            'refusing an unauthorized downgrade.')
    if manifest['sequence'] == state['sequence'] and state['manifest_sha256'] and digest != state['manifest_sha256']:
        raise TrustStateError('A different release claims an already trusted sequence; refusing it.')
    return digest


def advance_trust_state(manifest, digest, path=None, next_fingerprint=None):
    """Raise the floor after a successful install; it is never lowered."""
    path = Path(path) if path is not None else trust_state_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock_path = path.parent / '.trust-state.lock'
    with lock_path.open('a') as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        try:
            state = read_trust_state(path)
            if manifest['sequence'] < state['sequence']:
                raise TrustStateError('Refusing to lower the trust-state sequence.')
            if (manifest['sequence'] == state['sequence']
                    and state['manifest_sha256'] and digest != state['manifest_sha256']):
                raise TrustStateError('Refusing a different manifest at the trusted sequence.')
            if (manifest['sequence'], digest) == (state['sequence'], state['manifest_sha256']):
                return state
            value = {'schema': 1, 'sequence': manifest['sequence'],
                     'manifest_sha256': digest, 'release': manifest['release']}
            if manifest.get('next_key') is not None:
                if next_fingerprint != public_key_fingerprint(manifest['next_key']):
                    raise TrustStateError('Key rotation signature was not verified.')
                value['authorized_fingerprint'] = next_fingerprint
                value['authorized_public_key'] = manifest['next_key']
            elif state.get('authorized_fingerprint'):
                value['authorized_fingerprint'] = state['authorized_fingerprint']
                value['authorized_public_key'] = state['authorized_public_key']
            temporary = path.with_name('.' + path.name + '.' + os.urandom(8).hex() + '.tmp')
            descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, 'w', encoding='utf-8') as stream:
                json.dump(value, stream, sort_keys=True)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
            directory = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
            # Consumed evidence must not be replayed to restore an older floor.
            evidence = path.parent / 'authenticated-install.json'
            try:
                if evidence.is_file() and not evidence.is_symlink():
                    recorded = json.loads(evidence.read_text(encoding='utf-8'))
                    if recorded.get('sequence', 0) <= value['sequence']:
                        evidence.unlink()
            except (OSError, ValueError, AttributeError):
                pass
            return value
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)



def _version_tuple(value):
    return tuple(map(int, value.split('.')))


def authenticated_install_path():
    return trust_state_path().parent / 'authenticated-install.json'


def initialize_authenticated_trust(evidence_path=None, installed_version=None,
                                   path=None, era_path=None):
    """Initialize the floor from a verified fresh-install transaction.

    Unlike the legacy bootstrap, this evidence is authenticated: it was written
    only after a signed manifest, its signature and the archive size/SHA-256
    were verified before installation. It never replaces an existing floor or
    marker and never accepts sequence zero.
    """
    evidence_path = (Path(evidence_path) if evidence_path is not None
                     else authenticated_install_path())
    if not os.path.lexists(evidence_path):
        return False
    path = Path(path) if path is not None else trust_state_path()
    if evidence_path.is_symlink() or not evidence_path.is_file():
        raise TrustStateError('Authenticated install evidence is not a regular file.')
    if evidence_path.stat().st_uid != os.geteuid() or evidence_path.stat().st_mode & 0o077:
        raise TrustStateError('Authenticated install evidence has unsafe ownership or mode.')
    try:
        value = json.loads(evidence_path.read_text(encoding='utf-8'),
                           object_pairs_hook=_reject_duplicates)
    except (OSError, ValueError) as error:
        raise TrustStateError('Authenticated install evidence is corrupt: ' + str(error)) from error
    keys = {'schema', 'authenticated', 'sequence', 'manifest_sha256', 'release',
            'tag', 'source_commit', 'archive',
            'authorized_fingerprint', 'authorized_public_key'}
    if (not isinstance(value, dict) or set(value) != keys
            or value.get('schema') != 1 or value.get('authenticated') is not True
            or not _is_int(value.get('sequence')) or value['sequence'] < 1
            or not isinstance(value.get('manifest_sha256'), str)
            or not SHA256.fullmatch(value['manifest_sha256'])
            or not isinstance(value.get('release'), str)
            or not VERSION.fullmatch(value['release'])
            or value.get('tag') != 'v' + value['release']
            or not isinstance(value.get('source_commit'), str)
            or not COMMIT.fullmatch(value['source_commit'])
            or not isinstance(value.get('archive'), dict)
            or set(value['archive']) != {'name', 'size', 'sha256'}
            or not isinstance(value['archive']['name'], str)
            or not SAFE_NAME.fullmatch(value['archive']['name'])
            or not _is_int(value['archive']['size']) or value['archive']['size'] < 1
            or not isinstance(value['archive']['sha256'], str)
            or not SHA256.fullmatch(value['archive']['sha256'])):
        raise TrustStateError('Authenticated install evidence is invalid; it was preserved.')
    authorized_fingerprint = value.get('authorized_fingerprint')
    authorized_public_key = value.get('authorized_public_key')
    if authorized_fingerprint is not None or authorized_public_key is not None:
        if (not isinstance(authorized_fingerprint, str)
                or not FINGERPRINT.fullmatch(authorized_fingerprint)
                or not isinstance(authorized_public_key, str)
                or len(authorized_public_key) > MAX_KEY
                or 'PRIVATE KEY' in authorized_public_key
                or public_key_fingerprint(authorized_public_key) != authorized_fingerprint):
            raise TrustStateError('Authenticated install rotation key is invalid.')
    era = Path(era_path) if era_path is not None else security_era_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (path.parent / '.trust-state.lock').open('a') as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        try:
            if os.path.lexists(path):
                # An interrupted marker write is repairable; the floor itself is
                # never replaced or recreated from evidence.
                floor = read_trust_state(path, era)
                if (floor['sequence'] == value['sequence']
                        and floor['manifest_sha256'] == value['manifest_sha256']
                        and floor['release'] == value['release']
                        and read_security_era(era) is None):
                    _write_security_era(era)
                return False
            if read_security_era(era) is not None:
                return False
            if installed_version is not None and value['release'] != installed_version:
                raise TrustStateError(
                    'Authenticated install evidence does not describe the installed release.')
            floor = {'schema': 1, 'sequence': value['sequence'],
                     'manifest_sha256': value['manifest_sha256'],
                     'release': value['release']}
            if authorized_fingerprint is not None:
                floor['authorized_fingerprint'] = authorized_fingerprint
                floor['authorized_public_key'] = authorized_public_key
            temporary = path.with_name('.' + path.name + '.' + os.urandom(8).hex() + '.tmp')
            descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, 'w', encoding='utf-8') as stream:
                json.dump(floor, stream, sort_keys=True)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
            directory = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
            _write_security_era(era)
            return True
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def validate_legacy_evidence(evidence):
    """Prove this is a pre-replacement unsigned-era installation.

    Existence alone is not enough: the recorded installed version, transaction
    context, path containment and file ownership must all agree.
    """
    if not isinstance(evidence, dict):
        raise TrustStateError('Legacy migration evidence is incomplete; refusing to initialize trust state.')
    version = evidence.get('installed_version', '')
    context = evidence.get('transaction_context', '')
    if (not isinstance(version, str) or not VERSION.fullmatch(version)
            or _version_tuple(version) > _version_tuple(UNSIGNED_MAX_VERSION)):
        raise TrustStateError(
            'Legacy bootstrap is only valid for an unsigned-era installation (<= '
            + UNSIGNED_MAX_VERSION + ').')
    if context not in MIGRATION_CONTEXTS:
        raise TrustStateError('Legacy migration context is missing or unknown.')
    required = {'launcher': True, 'registry': True,
                'deployment': context == 'portable-migration'}
    for name, must_exist in required.items():
        value = evidence.get(name, '')
        path = Path(value) if isinstance(value, str) and value else None
        if path is None or not path.is_absolute():
            raise TrustStateError(f'Legacy {name} evidence is missing or not an absolute path.')
        if not must_exist and not path.exists():
            continue
        if path.is_symlink() or not path.is_file():
            raise TrustStateError(f'Legacy {name} evidence is not a regular file: {path}')
        for parent in path.parents:
            if parent.is_symlink():
                raise TrustStateError(f'Legacy {name} path crosses a symbolic link: {parent}')
        if name in ('registry', 'deployment'):
            data_root = Path(os.environ.get(
                'XDG_DATA_HOME', Path.home() / '.local/share')) / 'appinstall'
            if not path.resolve().is_relative_to(data_root.resolve()):
                raise TrustStateError(
                    f'Legacy {name} is outside the expected AppInstall root: {path}')
        try:
            info = path.stat()
        except OSError as error:
            raise TrustStateError(f'Legacy {name} evidence is unreadable: {error}') from error
        owners = (0, os.geteuid()) if context == 'native-migration' else (os.geteuid(),)
        if info.st_uid not in owners:
            raise TrustStateError(f'Legacy {name} is not owned by the expected account: {path}')
        if name == 'launcher':
            if not os.access(path, os.X_OK):
                raise TrustStateError('Legacy launcher is not executable.')
            if path.parent not in (Path('/usr/bin'), Path.home() / '.local/bin'):
                raise TrustStateError('Legacy launcher is not in a supported location: ' + str(path))
    return {'installed_version': version, 'transaction_context': context}


def _legacy_file_evidence(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, 'rb') as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise TrustStateError('Legacy evidence is not a regular file: ' + path)
        digest = hashlib.sha256()
        for chunk in iter(lambda: stream.read(64 * 1024), b''):
            digest.update(chunk)
    return {'path': path, 'sha256': digest.hexdigest()}


def _persist_legacy_evidence(path, evidence, verified):
    files = {name: _legacy_file_evidence(evidence[name])
             for name in ('launcher', 'registry', 'deployment')}
    if (files['launcher'] is None or files['registry'] is None
            or (verified['transaction_context'] == 'portable-migration'
                and files['deployment'] is None)):
        raise TrustStateError('Legacy migration evidence disappeared before it could be recorded.')
    payload = json.dumps({'schema': 1, 'authenticated': False, **verified, 'files': files},
                         sort_keys=True).encode('utf-8')
    record = path.parent / 'legacy-migration-evidence.json'
    if os.path.lexists(record):
        fd = os.open(record, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                    or stat.S_IMODE(info.st_mode) != 0o600
                    or stream.read(len(payload) + 1) != payload):
                raise TrustStateError('Recorded legacy evidence changed; recovery is required.')
    else:
        fd, temporary = tempfile.mkstemp(prefix='.legacy-evidence-', dir=record.parent)
        try:
            with os.fdopen(fd, 'wb') as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.link(temporary, record)
        finally:
            os.unlink(temporary)
    directory = os.open(record.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def bootstrap_trust_state(legacy_evidence, path=None, era_path=None):
    """Create the explicit zero floor for a verified legacy migration only.

    ``legacy_evidence`` must name pre-existing legacy artifacts (for example
    the launcher registry and the deployment record). The state is marked
    unauthenticated so it can never be confused with an authenticated floor.
    Existing state is never overwritten and missing state is never recreated
    by normal registration.
    """
    verified = validate_legacy_evidence(legacy_evidence)
    path = Path(path) if path is not None else trust_state_path()
    if path.exists() or path.is_symlink():
        return False
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock_path = path.parent / '.trust-state.lock'
    with lock_path.open('a') as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        try:
            if path.exists() or path.is_symlink():
                return False
            era = Path(era_path) if era_path is not None else security_era_path()
            if read_security_era(era) is not None:
                raise TrustStateError(
                    'Security-era marker exists without a trust floor; refusing to bootstrap. '
                    'Recovery is required.')
            verified = validate_legacy_evidence(legacy_evidence)
            _persist_legacy_evidence(path, legacy_evidence, verified)
            value = {'schema': 1, 'sequence': 0, 'manifest_sha256': '',
                     'release': '', 'bootstrap': BOOTSTRAP_MARKER,
                     'authenticated': False,
                     'legacy_version': verified['installed_version'],
                     'migration_context': verified['transaction_context']}
            temporary = path.with_name('.' + path.name + '.' + os.urandom(8).hex() + '.tmp')
            descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, 'w', encoding='utf-8') as stream:
                json.dump(value, stream, sort_keys=True)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
            directory = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
            # Marker last: an interruption leaves authenticated state without a
            # marker (repairable), never a marker without a floor (blocks).
            if read_security_era(era) is None:
                _write_security_era(era)
            return True
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
