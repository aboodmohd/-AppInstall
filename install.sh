#!/usr/bin/env bash
#
# AppInstall — one-command installer (stable releases, native pacman, APT and Fedora DNF packages).
#
# Public command:
#   curl -fsSL https://raw.githubusercontent.com/aboodmohd/-AppInstall/main/install.sh | bash
#
# What this script does:
#   1. Detects distribution family, architecture and desktop environment.
#   2. Resolves the latest GitHub *stable* release (drafts and prereleases are
#      never used).
#   3. Downloads the package and its SHA256SUMS manifest and verifies the
#      checksum before anything else happens.
#   4. Installs with the native package manager (pacman, APT or Fedora DNF). The script runs as
#      the invoking user; only package-manager commands are elevated, with their
#      stdin handed back to the terminal so `curl | bash` keeps working.
#   5. Offers to install missing optional backends via pacman.
#   6. Offers ONE clear confirmation to make AppInstall the default handler
#      for every MIME type advertised in io.github.aboodmohd.AppInstall.desktop. Previous per-user
#      defaults are backed up first and a restore script is written.
#
# What this script NEVER does:
#   - never executes AppInstall itself, and never runs it as root;
#   - never auto-creates Distrobox containers or runs third-party packages;
#   - never touches system-wide MIME configuration (per-user only);
#   - never silently replaces an existing installation without asking;
#   - never installs an Arch package with another distro's package manager;
#   - never pipes remote content into sudo.
#
# Exit codes: 0 ok, 1 generic error, 2 unsupported environment or refused
# conflict, 3 checksum verification failure, 4 network/API failure,
# 5 package installation failure, 6 trust-state could not be recorded, 130 interrupted.

# Propagate strictness when sourced into a test harness too. Function bodies
# assume errexit/unset-nounset exist (this file is bash >= 4 only).
set -euo pipefail

REPO_SLUG="aboodmohd/-AppInstall"
API_BASE="https://api.github.com"
RAW_URL="https://raw.githubusercontent.com/${REPO_SLUG}/main/install.sh"

DESKTOP_ID="io.github.aboodmohd.AppInstall.desktop"
APP_BIN="/usr/bin/abood-appinstall"
PACKAGE_ID="abood-appinstall"
PROJECT_URL="https://github.com/aboodmohd/-AppInstall"

# Signed release trust. The owner installs the production public key after
# approval; empty means "not configured" and verification refuses. There is no
# environment or configuration bypass.
RELEASE_FINGERPRINT='CD608392ABEF4574601F4F49C0DB2D1FC75C80DE'
RELEASE_PUBLIC_KEY='-----BEGIN PGP PUBLIC KEY BLOCK-----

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
'

# Self-contained verifier for fresh systems: it must not import AppInstall
# modules from the release it is checking. Policy parity with
# release_manifest.py is enforced by tests/test_install_trust_parity.py.
_trust_python() { # mode dir [pkg tag family]
  local dir="${2:-}"
  if [ -n "$dir" ] && [ -n "$RELEASE_PUBLIC_KEY" ]; then
    printf '%s\n' "$RELEASE_PUBLIC_KEY" > "$dir/release-key.asc" || return 3
  fi
  python3 - "$@" "$RELEASE_FINGERPRINT" <<'TRUST'
import fcntl, hashlib, json, os, re, shutil, stat, subprocess, sys, tempfile
from pathlib import Path

mode, directory = sys.argv[1], Path(sys.argv[2])
pkg = sys.argv[3] if len(sys.argv) > 3 else ''
tag = sys.argv[4] if len(sys.argv) > 4 else ''
family = sys.argv[5] if len(sys.argv) > 5 else ''
fingerprint = sys.argv[-1]
native_old = sys.argv[6] if len(sys.argv) > 7 else ''
MAX_MANIFEST = 64 * 1024
FAMILIES = {'arch', 'debian', 'fedora', 'portable'}

def fail(message):
    print('Release verification failed: ' + message, file=sys.stderr)
    sys.exit(3)

def check(value, message):
    if not value:
        fail(message)

def pairs(items):
    result = {}
    for key, value in items:
        check(key not in result, 'duplicate manifest key')
        result[key] = value
    return result

def read_state(path, legacy=None):
    if not path.is_file():
        check(not path.is_symlink(), 'trust state is a symbolic link')
        data = Path(os.environ.get('XDG_DATA_HOME', Path.home() / '.local/share')) / 'appinstall'
        names = ('launchers.json', 'deployment.json', 'containers', 'launchers', 'launcher-backups')
        check(marker is None,
              'trust state is missing although the signed-update security era is established')
        check(legacy is not None or
              not any((folder / n).exists() for folder in (path.parent, data) for n in names),
              'trust state is missing although AppInstall state exists; not resetting')
        return {'sequence': 0, 'manifest_sha256': '', 'release': ''}
    check(not path.is_symlink(), 'trust state is a symbolic link')
    try:
        value = json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=pairs)
    except (OSError, ValueError):
        fail('trust state is corrupt; it was preserved')
    allowed = {'schema', 'sequence', 'manifest_sha256', 'release',
               'bootstrap', 'authenticated', 'legacy_version', 'migration_context',
               'authorized_fingerprint', 'authorized_public_key'}
    if value.get('authorized_fingerprint') is not None or value.get('authorized_public_key') is not None:
        check(isinstance(value.get('authorized_fingerprint'), str)
              and re.fullmatch(r'[0-9A-F]{40}', value['authorized_fingerprint'])
              and isinstance(value.get('authorized_public_key'), str)
              and len(value['authorized_public_key']) <= 32768
              and 'PRIVATE KEY' not in value['authorized_public_key'],
              'authorized rotation key in trust state is invalid')
    check(isinstance(value, dict) and value.get('schema') == 1
          and type(value.get('sequence')) is int and value['sequence'] >= 0
          and isinstance(value.get('manifest_sha256'), str)
          and isinstance(value.get('release'), str)
          and set(value).issubset(allowed),
          'trust state is invalid; it was preserved')
    if value['sequence'] == 0:
        check(value['manifest_sha256'] == '' and value['release'] == ''
              and value.get('bootstrap') == 'legacy-unsigned-migration'
              and value.get('authenticated') is False
              and isinstance(value.get('legacy_version'), str)
              and re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', value['legacy_version'])
              and tuple(map(int, value['legacy_version'].split('.'))) <= (1, 10, 3)
              and value.get('migration_context') in ('portable-migration', 'native-migration'),
              'zero-sequence trust state is not the explicit legacy bootstrap; it was preserved')
    else:
        check(re.fullmatch(r'[0-9a-f]{64}', value['manifest_sha256'])
              and re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', value['release'])
              and 'bootstrap' not in value and value.get('authenticated') is not False
              and 'legacy_version' not in value and 'migration_context' not in value,
              'authenticated trust state is inconsistent; it was preserved')
    return value

state_path = Path(os.environ.get('XDG_STATE_HOME', Path.home() / '.local/state')) / 'appinstall/trust-state.json'
era_path = state_path.parent / 'security-era.json'
pending_native = state_path.parent / 'native-update-pending'


def read_era():
    if not era_path.exists():
        check(not era_path.is_symlink(), 'security-era marker is a symbolic link')
        return None
    check(not era_path.is_symlink() and era_path.is_file(), 'security-era marker is not a regular file')
    try:
        value = json.loads(era_path.read_text(encoding='utf-8'), object_pairs_hook=pairs)
    except (OSError, ValueError):
        fail('security-era marker is corrupt; it was preserved')
    check(isinstance(value, dict) and set(value) == {'schema', 'era', 'policy'}
          and value.get('schema') == 1 and value.get('era') == 1
          and value.get('policy') == 'signed-updates',
          'security-era marker is invalid; it was preserved')
    return value


def write_era():
    value = {'schema': 1, 'era': 1, 'policy': 'signed-updates'}
    temporary = era_path.with_name('.' + era_path.name + '.' + os.urandom(8).hex() + '.tmp')
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as stream:
        json.dump(value, stream, sort_keys=True)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, era_path)


def native_legacy_evidence(installed):
    version = installed.split('-')[0]
    check(re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+-[1-9][0-9]*', installed)
          and tuple(map(int, version.split('.'))) <= (1, 10, 3),
          'Native migration requires an unsigned-era package version')
    launcher = Path('/usr/lib/abood-appinstall/appinstall')
    data = Path(os.environ.get('XDG_DATA_HOME', Path.home() / '.local/share')) / 'appinstall'
    registry = data / 'launchers.json'
    check(Path('/usr/bin/abood-appinstall').resolve() == launcher,
          'Legacy native launcher is not the package-owned target')
    files = {}
    for name, path in (('launcher', launcher), ('registry', registry)):
        check(path.is_file() and not path.is_symlink()
              and all(not parent.is_symlink() for parent in path.parents),
              'Legacy native ' + name + ' evidence is missing or unsafe')
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(stream.fileno())
            owner = 0 if name == 'launcher' else os.geteuid()
            check(stat.S_ISREG(info.st_mode) and info.st_uid == owner
                  and info.st_size <= 4 * 1024 * 1024,
                  'Legacy native ' + name + ' evidence has invalid ownership, type or size')
            content = stream.read(4 * 1024 * 1024 + 1)
        if name == 'launcher':
            check(os.access(path, os.X_OK) and
                  re.search(rb'(?m)^VERSION="' + re.escape(version.encode()) + rb'"$', content),
                  'Legacy native launcher does not match the installed package version')
        else:
            try:
                check(isinstance(json.loads(content, object_pairs_hook=pairs), dict),
                      'Legacy native registry evidence is not an object')
            except (ValueError, UnicodeError):
                fail('Legacy native registry evidence is invalid JSON')
        files[name] = {'path': str(path), 'sha256': hashlib.sha256(content).hexdigest()}
    return {'schema': 1, 'authenticated': False, 'installed_version': version,
            'transaction_context': 'native-migration', 'files': {**files, 'deployment': None}}


def write_private_record(path, payload):
    fd, temporary = tempfile.mkstemp(prefix='.native-trust-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    parent = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(parent)
    finally:
        os.close(parent)


def key_fingerprint(key_text):
    check(isinstance(key_text, str) and key_text and len(key_text) <= 32768
          and 'PRIVATE KEY' not in key_text
          and 'BEGIN PGP PUBLIC KEY BLOCK' in key_text,
          'rotation key is not a valid public key block')
    with tempfile.TemporaryDirectory(prefix='.appinstall-rotation-') as folder:
        home = Path(folder)
        home.chmod(0o700)
        env = dict(os.environ, GNUPGHOME=str(home), LC_ALL='C')
        imported = subprocess.run(['gpg', '--batch', '--quiet', '--import'],
                                  input=key_text.encode(), env=env, capture_output=True)
        check(imported.returncode == 0, 'rotation key could not be imported')
        listing = subprocess.run(['gpg', '--batch', '--with-colons', '--fingerprint'],
                                 env=env, capture_output=True, text=True).stdout
    found, current_is_primary = [], False
    for line in listing.splitlines():
        if line.startswith('pub:'):
            current_is_primary = True
        elif line.startswith('sub:'):
            current_is_primary = False
        elif line.startswith('fpr:') and current_is_primary:
            found.append(line.split(':')[9])
    check(len(found) == 1 and re.fullmatch(r'[0-9A-F]{40}', found[0]),
          'rotation key must contain exactly one primary fingerprint')
    return found[0]


def gpg_verify(manifest_file, signature_file, key_text, expected, label):
    for tool in ('gpg', 'gpgv'):
        if not shutil.which(tool):
            raise ValueError(tool + ' is required to verify releases')
    with tempfile.TemporaryDirectory(prefix='.appinstall-trust-') as folder:
        home = Path(folder)
        home.chmod(0o700)
        env = dict(os.environ, GNUPGHOME=str(home), LC_ALL='C')
        imported = subprocess.run(['gpg', '--batch', '--quiet', '--import'],
                                  input=key_text.encode(), env=env, capture_output=True)
        if imported.returncode:
            raise ValueError(label + ' public key could not be loaded')
        listing = subprocess.run(['gpg', '--batch', '--with-colons', '--fingerprint'],
                                 env=env, capture_output=True, text=True).stdout
        if expected not in listing:
            raise ValueError(label + ' fingerprint does not match')
        result = subprocess.run(['gpgv', '--status-fd', '1', '--keyring', str(home / 'pubring.kbx'),
                                 str(signature_file), str(manifest_file)],
                                env=env, capture_output=True, text=True)
        status = result.stdout
        valid = [line.split()[11] for line in status.splitlines()
                 if line.startswith('[GNUPG:] VALIDSIG') and len(line.split()) > 11]
        signers = [line.split()[2] for line in status.splitlines()
                   if line.startswith('[GNUPG:] VALIDSIG') and len(line.split()) > 2]
        unusable = [line.split()[2] for line in status.splitlines()
                    if line.startswith(('[GNUPG:] EXPKEYSIG', '[GNUPG:] REVKEYSIG'))
                    and len(line.split()) > 2]
        signer_unusable = any(expected.endswith(item)
                              for item in unusable for expected in signers)
        key_unusable = '[GNUPG:] KEYEXPIRED' in status or '[GNUPG:] KEYREVOKED' in status
        if not (result.returncode == 0 and valid == [expected]
                and not signer_unusable and not key_unusable):
            raise ValueError(label + ' signature is missing, invalid, expired, revoked or from another key')


marker = read_era()
if mode == 'recorded':
    manifest_path = directory / 'appinstall-release.json'
    check(manifest_path.is_file() and not manifest_path.is_symlink(),
          'Pending native manifest is missing')
    value = json.loads(manifest_path.read_text(encoding='utf-8'), object_pairs_hook=pairs)
    digest = hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    current = read_state(state_path)
    if not (current['sequence'] > 0 and current['manifest_sha256'] == digest):
        sys.exit(1)
    sys.exit(0)

if mode == 'native-status':
    check(not os.path.lexists(pending_native), 'Native update has pending signed recovery evidence')
    if marker is not None or os.path.lexists(state_path):
        current = read_state(state_path)
        installed = native_old.split('-')[0]
        check(not installed or not current['release'] or current['release'] == installed,
              'Installed native version and trust floor differ without recovery evidence')
    sys.exit(0)

if mode == 'stage-native':
    check(not os.path.lexists(pending_native), 'Native recovery evidence already exists')
    staging = Path(tempfile.mkdtemp(prefix='.native-update-', dir=pending_native.parent))
    try:
        names = ['appinstall-release.json', 'appinstall-release.json.asc', 'SHA256SUMS', pkg]
        if (directory / 'appinstall-release.json.next.asc').is_file():
            names.append('appinstall-release.json.next.asc')
        for name in names:
            check(name and Path(name).name == name, 'Unsafe native recovery file name')
            target = staging / name
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, 'wb') as saved, (directory / name).open('rb') as source:
                shutil.copyfileobj(source, saved)
                saved.flush()
                os.fsync(saved.fileno())
        fd = os.open(staging, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        staging.rename(pending_native)
        fd = os.open(pending_native.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        if staging.exists():
            shutil.rmtree(staging)
    sys.exit(0)

if mode == 'retire-native':
    check(pending_native.is_dir() and not pending_native.is_symlink(),
          'Native recovery evidence is not a directory')
    with tempfile.TemporaryDirectory(prefix='.native-retired-', dir=pending_native.parent) as retired:
        pending_native.rename(Path(retired) / 'evidence')
        fd = os.open(pending_native.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    sys.exit(0)

if mode == 'bootstrap-native':
    snapshot = directory / 'legacy-native.json'
    if not snapshot.exists():
        sys.exit(0)
    state_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(state_path.parent / '.trust-state.lock',
                 os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w') as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        check(not os.path.lexists(state_path) and read_era() is None,
              'Trust state changed during native migration; recheck before installing')
        evidence = native_legacy_evidence(native_old)
        payload = json.dumps(evidence, sort_keys=True).encode()
        check(payload == snapshot.read_bytes(), 'Legacy native evidence changed; nothing was installed')
        record = state_path.parent / 'legacy-migration-evidence.json'
        if os.path.lexists(record):
            check(record.is_file() and not record.is_symlink()
                  and record.stat().st_uid == os.geteuid()
                  and stat.S_IMODE(record.stat().st_mode) == 0o600
                  and record.stat().st_size == len(payload) and record.read_bytes() == payload,
                  'Recorded legacy evidence changed; recovery is required')
        else:
            write_private_record(record, payload)
        bootstrap = {'schema': 1, 'sequence': 0, 'manifest_sha256': '', 'release': '',
                     'bootstrap': 'legacy-unsigned-migration', 'authenticated': False,
                     'legacy_version': evidence['installed_version'], 'migration_context': 'native-migration'}
        write_private_record(state_path, json.dumps(bootstrap, sort_keys=True).encode())
        write_era()
    sys.exit(0)

if mode == 'advance':
    advance_path = directory / 'trust-advance.json'
    check(advance_path.is_file() and not advance_path.is_symlink()
          and stat.S_IMODE(advance_path.stat().st_mode) == 0o600
          and advance_path.stat().st_uid == os.geteuid()
          and directory.stat().st_uid == os.geteuid()
          and not (directory.stat().st_mode & 0o022),
          'pending trust advance is not a private user-owned file')
    pending = json.loads(advance_path.read_text(encoding='utf-8'), object_pairs_hook=pairs)
    allowed_pending = {'schema', 'sequence', 'manifest_sha256', 'release',
                       'authorized_fingerprint', 'authorized_public_key'}
    check(isinstance(pending, dict) and pending.get('schema') == 1
          and set(pending).issubset(allowed_pending)
          and type(pending.get('sequence')) is int and pending['sequence'] >= 0
          and isinstance(pending.get('manifest_sha256'), str)
          and re.fullmatch(r'[0-9a-f]{64}', pending['manifest_sha256'])
          and isinstance(pending.get('release'), str)
          and re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', pending['release'])
          and (('authorized_fingerprint' in pending) == ('authorized_public_key' in pending)),
          'pending trust advance is invalid')
    if 'authorized_fingerprint' in pending:
        check(pending['authorized_fingerprint'] == key_fingerprint(pending['authorized_public_key']),
              'pending rotation key fingerprint does not match its key')
    state_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (state_path.parent / '.trust-state.lock').open('a') as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        current = read_state(state_path)
        check(pending['sequence'] >= current['sequence'], 'refusing to lower the trust sequence')
        check(not (pending['sequence'] == current['sequence'] and current['manifest_sha256']
                   and pending['manifest_sha256'] != current['manifest_sha256']),
              'refusing a different manifest at the trusted sequence')
        if pending['sequence'] != current['sequence'] or not current['manifest_sha256']:
            temporary = state_path.with_name('.' + state_path.name + '.' + os.urandom(8).hex() + '.tmp')
            fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, 'w', encoding='utf-8') as stream:
                json.dump(pending, stream, sort_keys=True)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, state_path)
            if read_era() is None:
                write_era()
            directory = os.open(state_path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
    print('Trust state recorded: v' + pending['release'])
    sys.exit(0)

check(fingerprint and re.fullmatch(r'[0-9A-F]{40}', fingerprint), 'no pinned release key is configured')
key_file = directory / 'release-key.asc'
manifest_path = directory / 'appinstall-release.json'
signature_path = directory / 'appinstall-release.json.asc'
sums_path = directory / 'SHA256SUMS'
for path in (key_file, manifest_path, signature_path, sums_path):
    check(path.is_file() and not path.is_symlink(), 'signed manifest, signature, key or SHA256SUMS is missing')
authorized_key, authorized_fingerprint = '', ''
if os.path.lexists(state_path):
    trusted = read_state(state_path)
    authorized_key = trusted.get('authorized_public_key', '')
    authorized_fingerprint = trusted.get('authorized_fingerprint', '')
if authorized_key and authorized_fingerprint:
    # An authorized replacement retires the original pinned key.
    gpg_verify(manifest_path, signature_path, authorized_key,
               authorized_fingerprint, 'authorized rotation key')
else:
    gpg_verify(manifest_path, signature_path, key_file.read_text(encoding='utf-8'),
               fingerprint, 'pinned release key')
raw = manifest_path.read_bytes()
check(len(raw) <= MAX_MANIFEST, 'manifest exceeds the size limit')
try:
    manifest = json.loads(raw.decode('utf-8'), object_pairs_hook=pairs)
except (ValueError, UnicodeError):
    fail('manifest is not valid UTF-8 JSON')
required = {'schema', 'product', 'repository', 'release', 'tag', 'channel', 'sequence',
            'published_at', 'source_commit', 'next_key', 'artifacts'}
check(isinstance(manifest, dict) and set(manifest) == required, 'manifest fields are invalid')
check(type(manifest['schema']) is int and manifest['schema'] == 1, 'unsupported manifest schema')
check(manifest['product'] == 'abood-appinstall'
      and manifest['repository'] == 'https://github.com/aboodmohd/-AppInstall'
      and manifest['channel'] == 'stable', 'manifest is for another product, repository or channel')
check(isinstance(manifest['release'], str)
      and re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', manifest['release']),
      'invalid release version')
check(manifest['tag'] == 'v' + manifest['release'] and manifest['tag'] == tag,
      'manifest does not match the requested tag')
check(type(manifest['sequence']) is int and 1 <= manifest['sequence'] <= 10**9,
      'invalid release sequence')
check(isinstance(manifest['source_commit'], str)
      and re.fullmatch(r'[0-9a-f]{40}', manifest['source_commit']), 'invalid source commit')
check(isinstance(manifest['published_at'], str)
      and re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z',
                       manifest['published_at']), 'invalid publication time')
check(manifest['next_key'] is None or (isinstance(manifest['next_key'], str)
      and len(manifest['next_key']) <= 32768
      and 'PRIVATE KEY' not in manifest['next_key']), 'invalid next key')
artifacts = manifest['artifacts']
check(isinstance(artifacts, list) and len(artifacts) == 4, 'manifest must describe four artifacts')
seen_families, seen_names = set(), set()
for item in artifacts:
    check(isinstance(item, dict) and set(item) == {'family', 'name', 'size', 'sha256'},
          'artifact fields are invalid')
    check(item['family'] in FAMILIES and item['family'] not in seen_families,
          'artifact family is repeated or invalid')
    check(isinstance(item['name'], str)
          and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._+~-]{0,199}', item['name'])
          and item['name'] not in seen_names, 'artifact name is unsafe or duplicated')
    check(type(item['size']) is int and 0 < item['size'] <= 4 * 1024 ** 3,
          'artifact size is invalid')
    check(isinstance(item['sha256'], str) and re.fullmatch(r'[0-9a-f]{64}', item['sha256']),
          'artifact hash is invalid')
    seen_families.add(item['family'])
    seen_names.add(item['name'])
check(seen_families == FAMILIES, 'artifact families are incomplete')
selected = [item for item in artifacts if item['family'] == family]
check(len(selected) == 1 and selected[0]['name'] == pkg, 'selected package is not the signed artifact')
if os.path.lexists(directory / pkg):
    asset = directory / pkg
    check(asset.is_file() and not asset.is_symlink() and asset.stat().st_size == selected[0]['size'],
          'Native recovery package size does not match signed evidence')
patterns = {
    'arch': r'abood-appinstall-([0-9]+\.[0-9]+\.[0-9]+)-([0-9]+)-any\.pkg\.tar\.zst',
    'debian': r'abood-appinstall_([0-9]+\.[0-9]+\.[0-9]+)-([0-9]+)_all\.deb',
    'fedora': r'abood-appinstall-([0-9]+\.[0-9]+\.[0-9]+)-([0-9]+)\.noarch\.rpm',
    'portable': r'appinstall-([0-9]+\.[0-9]+\.[0-9]+)-portable\.tar\.gz',
}
match = re.fullmatch(patterns.get(family, r'(never)'), pkg)
check(match and match.group(1) == manifest['release'] and int(match.group(2)) >= 1,
      'package identity does not match the signed manifest')
check(sums_path.is_file() and not sums_path.is_symlink()
      and sums_path.stat().st_size <= MAX_MANIFEST, 'SHA256SUMS is missing or too large')
sums = []
for line in sums_path.read_text(encoding='utf-8').splitlines():
    item = re.fullmatch(r'([0-9a-fA-F]{64}) [ *](.+)', line)
    check(item, 'SHA256SUMS contains an invalid line')
    sums.append((item.group(1).lower(), item.group(2)))
check(sorted(sums) == sorted((a['sha256'], a['name']) for a in artifacts),
      'SHA256SUMS does not match the signed manifest')
if manifest['next_key'] is not None:
    next_signature = Path(sys.argv[7]) if len(sys.argv) > 8 else Path('')
    check(next_signature.is_file() and not next_signature.is_symlink(),
          'key rotation requires a second signature')
    gpg_verify(manifest_path, next_signature, manifest['next_key'],
               key_fingerprint(manifest['next_key']), 'rotation key')
legacy = None
if native_old and not os.path.lexists(state_path) and marker is None:
    legacy = native_legacy_evidence(native_old)
    (directory / 'legacy-native.json').write_text(json.dumps(legacy, sort_keys=True), encoding='utf-8')
current = read_state(state_path, legacy)
digest = hashlib.sha256(json.dumps(manifest, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
check(manifest['sequence'] >= current['sequence'],
      'release is older than the trusted sequence (unauthorized downgrade)')
check(not (manifest['sequence'] == current['sequence'] and current['manifest_sha256']
           and digest != current['manifest_sha256']),
      'a different release claims an already trusted sequence')
pending = {'schema': 1, 'sequence': manifest['sequence'], 'manifest_sha256': digest,
           'release': manifest['release']}
if manifest['next_key'] is not None:
    pending['authorized_fingerprint'] = key_fingerprint(manifest['next_key'])
    pending['authorized_public_key'] = manifest['next_key']
elif current.get('authorized_fingerprint'):
    pending['authorized_fingerprint'] = current['authorized_fingerprint']
    pending['authorized_public_key'] = current['authorized_public_key']
advance_fd = os.open(directory / 'trust-advance.json',
                     os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(advance_fd, 'w', encoding='utf-8') as stream:
    json.dump(pending, stream, sort_keys=True)
    stream.flush()
    os.fsync(stream.fileno())
print('Signed release verified: v' + manifest['release'] + ' sequence ' + str(manifest['sequence']))
TRUST
}
verify_signed_release() { _trust_python verify "$@"; }
advance_signed_release() { _trust_python advance "$@"; }
bootstrap_native_release() { _trust_python bootstrap-native "$1" "" "" "" "$2"; }
stage_native_evidence() { _trust_python stage-native "$1" "$2" "" "" ""; }
retire_native_evidence() { _trust_python retire-native "$1" "" "" "" ""; }
APP_LOCAL_BIN="$HOME/.local/bin/abood-appinstall"

# Every MIME type advertised in io.github.aboodmohd.AppInstall.desktop (handlers + aliases).
MIME_TYPES=(
  "application/vnd.debian.binary-package"
  "application/x-deb"
  "application/x-rpm"
  "application/vnd.flatpak"
  "application/vnd.flatpak.ref"
  "application/vnd.flatpak.repo"
  "application/vnd.appimage"
  "application/x-iso9660-appimage"
  "application/x-quickdrop-appimage"
  "application/x-compressed-tar"
  "application/x-xz-compressed-tar"
  "application/x-bzip2-compressed-tar"
  "application/x-zstd-compressed-tar"
  "application/zip"
)

# Distribution IDs enabled without extra consent (tested systems only).
SUPPORTED_IDS="arch cachyos fedora"

# Optional backends offered after core installation (pacman package names).
OPTIONAL_PKGS=(flatpak podman distrobox squashfs-tools fuse2 kdialog zenity libnotify)

INSTALLER_VERSION="2.0.2"

# ---------------------------------------------------------------------------
# Flags / state. Defaults respect pre-existing environment values so the test
# harness (and CI) can inject flags via env vars; parse_flags() overrides them
# from real command-line arguments.
# ---------------------------------------------------------------------------
DRY_RUN="${DRY_RUN:-0}"
ASSUME_YES="${ASSUME_YES:-0}"
SET_DEFAULTS="${SET_DEFAULTS:-0}"
NO_DEFAULTS="${NO_DEFAULTS:-0}"
WITH_OPTIONAL="${WITH_OPTIONAL:-0}"
NO_OPTIONAL="${NO_OPTIONAL:-0}"
ALLOW_ARCH_LIKE="${ALLOW_ARCH_LIKE:-0}"
REMOVE_SOURCE_INSTALL="${REMOVE_SOURCE_INSTALL:-0}"
UNINSTALL="${UNINSTALL:-0}"
RECOVER_TRUST="${RECOVER_TRUST:-0}"
REANCHOR_TRUST="${REANCHOR_TRUST:-0}"

# Test hooks (only used by tests/test_install_sh.py and CI; undocumented on
# purpose so they don't become false compatibility claims in real usage).
# U-F6: the hooks stay inert unless APPINSTALL_TEST_HOOKS=1 is also set, so a
# stray APPINSTALL_TEST_RELEASES_JSON / APPINSTALL_TEST_OS_RELEASE in a
# production environment cannot redirect release resolution to a local source.
TEST_HOOKS_ENABLED="${APPINSTALL_TEST_HOOKS:-0}"
if [[ "$TEST_HOOKS_ENABLED" == 1 ]]; then
  TEST_OS_RELEASE="${APPINSTALL_TEST_OS_RELEASE:-}"
  TEST_RELEASES_JSON="${APPINSTALL_TEST_RELEASES_JSON:-}"
else
  TEST_OS_RELEASE=""
  TEST_RELEASES_JSON=""
fi

STATE_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/appinstall/installer"
LOG_FILE=""
TMP_DIR=""
TTY_OK=0
DESKTOP_CHECK=0
DESKTOP_UPDATE=""

# ---------------------------------------------------------------------------
# Output helpers
# ---------------------------------------------------------------------------
info() { printf '==> %s\n' "$*"; }
warn() { printf 'WARN: %s\n' "$*" >&2; }
bad()  { printf 'ERROR: %s\n' "$*" >&2; }
die()  { local code="$1"; shift; bad "$*"; exit "$code"; }

log_write() {
  if [[ $DRY_RUN -eq 0 && -n "$LOG_FILE" ]]; then
    printf '%s %s\n' "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" "$*" >>"$LOG_FILE" 2>/dev/null || true
  fi
}

cleanup() { [[ -n "$TMP_DIR" && -d "$TMP_DIR" ]] && rm -rf -- "$TMP_DIR" || true; }
trap cleanup EXIT
trap 'bad "Interrupted."; exit 130' INT TERM

# ---------------------------------------------------------------------------
# Basic tool checks
# ---------------------------------------------------------------------------
have_cmd() { command -v "$1" >/dev/null 2>&1; }

need_cmds() {
  local missing=() c
  for c in "$@"; do
    have_cmd "$c" || missing+=("$c")
  done
  if ((${#missing[@]})); then
    bad "Missing required tools: ${missing[*]}"
    return 2
  fi
  return 0
}

# ---------------------------------------------------------------------------
# Distribution detection (pure bash against os-release)
# ---------------------------------------------------------------------------
os_release_file() { printf '%s\n' "${TEST_OS_RELEASE:-/etc/os-release}"; }

read_os_release() { # -> "id|id_like"
  local file id="" id_like=""
  file="$(os_release_file)"
  [[ -r $file ]] || return 1
  local line
  while IFS= read -r line; do
    case $line in
      ID=\'*|ID=*)       id="${line#ID=}";       id="${id#\'}"; id="${id%\'}"; id="${id#\"}"; id="${id%\"}" ;;
      ID_LIKE=\'*|ID_LIKE=*) id_like="${line#ID_LIKE=}"; id_like="${id_like#\'}"; id_like="${id_like%\'}"; id_like="${id_like#\"}"; id_like="${id_like%\"}" ;;
    esac
  done <"$file"
  [[ -n "$id" ]] || return 1
  printf '%s|%s\n' "$id" "$id_like"
}

# Group distributions by packaging ecosystem.
detect_family() {
  local fields id rest
  if ! fields="$(read_os_release)"; then printf 'unknown\n'; return 0; fi
  id="${fields%%|*}"
  rest="${fields#*|}"
  case "$id" in
    arch|cachyos|endeavouros|manjaro|artix|garuda) printf 'arch\n'; return 0 ;;
  esac
  if [[ "$rest" == *arch* ]]; then printf 'arch\n'; return 0; fi
  case "$id" in
    debian|ubuntu|linuxmint|pop|elementary|zorin|kali|neon|mx) printf 'debian\n'; return 0 ;;
    fedora|rhel|centos|rocky|alma|nobara|bazzite) printf 'fedora\n'; return 0 ;;
    opensuse*|sles) printf 'opensuse\n'; return 0 ;;
  esac
  if [[ "$rest" == *debian* || "$rest" == *ubuntu* ]]; then printf 'debian\n'; return 0; fi
  if [[ "$rest" == *fedora* || "$rest" == *rhel* || "$rest" == *suse* ]]; then
    printf 'fedora\n'; return 0
  fi
  printf 'unknown\n'
}

detect_distro_id() {
  local fields
  if ! fields="$(read_os_release)"; then printf 'unknown\n'; return 0; fi
  printf '%s\n' "${fields%%|*}"
}

# Treat os-release as inert data, never source or evaluate it as shell code.
detect_distro_version() {
  local file="${TEST_OS_RELEASE:-/etc/os-release}" line value=""
  if [[ -r "$file" ]]; then
    while IFS= read -r line || [[ -n "$line" ]]; do
      case "$line" in
        VERSION_ID=*)
          value="${line#VERSION_ID=}"
          value="${value#\"}"; value="${value%\"}"
          value="${value#\'}"; value="${value%\'}"
          break ;;
      esac
    done <"$file"
  fi
  printf '%s\n' "$value"
}

detect_arch() { uname -m; }

# Native x86_64 and aarch64 hosts only. Emulation is never enabled implicitly:
# an unrecognised machine is refused rather than routed to a foreign package.
supported_arch() { case "${1:-$(detect_arch)}" in x86_64|aarch64) return 0;; *) return 1;; esac; }

detect_de() {
  local de="${XDG_CURRENT_DESKTOP:-}"
  case "$de" in
    *KDE*|*Plasma*) printf 'kde\n' ;;
    *GNOME*) printf 'gnome\n' ;;
    *XFCE*) printf 'xfce\n' ;;
    "") printf 'unknown\n' ;;
    *) printf '%s\n' "$(printf '%s' "$de" | tr 'A-Z:' 'a-z-')" ;;
  esac
}

# ---------------------------------------------------------------------------
# Interactive prompts (never read stdin — always /dev/tty)
# ---------------------------------------------------------------------------
prepare_tty() {
  if [[ -r /dev/tty ]] && ( : </dev/tty ) 2>/dev/null; then
    TTY_OK=1
    TTY_IN="/dev/tty"
    TTY_OUT="/dev/tty"
  else
    TTY_OK=0
    TTY_IN=""
    TTY_OUT=""
  fi
}

tty_read_line() { # prompt -> prints answer
  local prompt="$1" line=""
  printf '%s' "$prompt" >"$TTY_OUT" 2>/dev/null || return 1
  IFS= read -r line <"$TTY_IN" || return 1
  printf '%s\n' "$line"
}

# ask "question" default(y|n): returns 0 for yes, 1 for no.
ask() {
  if [[ $DRY_RUN -eq 1 ]]; then
    printf '[dry-run] would ask: %s\n' "$1"
    return 1
  fi
  if [[ $ASSUME_YES -eq 1 ]]; then
    printf '%s [y] (auto-yes)\n' "$1"
    return 0
  fi
  if [[ $TTY_OK -eq 0 ]]; then
    printf 'noninteractive: action requires consent: %s\n' "$1" >&2
    return 1
  fi
  local answer
  if [[ "$2" == "y" ]]; then
    answer="$(tty_read_line "$1 [Y/n] ")" || answer="n"
  else
    answer="$(tty_read_line "$1 [y/N] ")" || answer="n"
  fi
  case "$answer" in
    [Yy]|[Yy][Ee][Ss]) return 0 ;;
    "") [[ "$2" == "y" ]] && return 0; return 1 ;;
    *) return 1 ;;
  esac
}

# ---------------------------------------------------------------------------
# Privileged execution (least privilege; stdin handback to terminal)
# ---------------------------------------------------------------------------
run_root() {
  if [[ $DRY_RUN -eq 1 ]]; then
    printf '[dry-run] (root) %s\n' "$*"
    return 0
  fi
  if ((EUID == 0)); then
    "$@"
  elif [[ -n "$DESKTOP_UPDATE" ]]; then
    local executable
    case "$1" in
      pacman|apt-get|dnf) executable="/usr/bin/$1" ;;
      *) return 2 ;;
    esac
    shift
    /usr/bin/pkexec --disable-internal-agent "$executable" "$@"
  elif have_cmd sudo; then
    if [[ $TTY_OK -eq 1 ]]; then
      sudo -- "$@" <"$TTY_IN"
    elif sudo -n true >/dev/null 2>&1; then
      # Non-interactive context where passwordless (NOPASSWD) sudo is
      # configured (CI containers). Never blocks on a password prompt.
      sudo -n -- "$@"
    else
      bad "No interactive terminal for the sudo password prompt, and passwordless sudo is not configured."
      bad "Run this installer from a real terminal, or configure NOPASSWD sudo for automation."
      return 2
    fi
  else
    bad "Neither root (EUID=0) nor sudo was available; cannot run: $*"
    return 2
  fi
}

# ---------------------------------------------------------------------------
# Release discovery (GitHub stable releases only)
# ---------------------------------------------------------------------------
api_get() { # path -> stdout
  local token="${GITHUB_TOKEN:-${GH_TOKEN:-}}"
  local out rc=0
  if [[ -n "$TEST_RELEASES_JSON" ]]; then
    cat -- "$TEST_RELEASES_JSON"
    return 0
  fi
  if [[ -n "$token" ]]; then
    # GitHub token formats may include punctuation. Reject header injection,
    # and pass the header over stdin so it never appears in curl arguments.
    [[ "$token" != *$'\n'* && "$token" != *$'\r'* ]] || return 4
    out="$(printf 'Authorization: Bearer %s\n' "$token" |
      curl -q -fsSL --proto '=https' --proto-redir '=https' --connect-timeout 15 --max-time 120 -H @- -H "Accept: application/vnd.github+json" "${API_BASE}$1" 2>/dev/null)" || rc=$?
  else
    out="$(curl -q -fsSL --proto "=https" --proto-redir "=https" --connect-timeout 15 --max-time 120 -H "Accept: application/vnd.github+json" "${API_BASE}$1" 2>/dev/null)" || rc=$?
  fi
  if ((rc)); then
    case "$rc" in
      6)  printf 'APPINSTALL_UPDATE_ERROR=network: Could not resolve api.github.com. Check DNS and your connection.\n' >&2 ;;
      7)  printf 'APPINSTALL_UPDATE_ERROR=network: Could not reach GitHub. Check your connection, firewall or proxy.\n' >&2 ;;
      28) printf 'APPINSTALL_UPDATE_ERROR=timeout: The GitHub release request timed out. Try again shortly.\n' >&2 ;;
      22) printf 'APPINSTALL_UPDATE_ERROR=http: GitHub rejected the release request. Check API rate limits and retry.\n' >&2 ;;
      35|51|60) printf 'APPINSTALL_UPDATE_ERROR=tls: TLS verification for api.github.com failed. Check certificates and system time.\n' >&2 ;;
      *)  printf 'APPINSTALL_UPDATE_ERROR=network: GitHub release request failed (curl exit %s).\n' "$rc" >&2 ;;
    esac
    return 4
  fi
  printf '%s\n' "$out"
}

# Parse a GitHub release JSON document (read from stdin) into the
# "tag|pkg_url|sums_url|pkg_name|manifest_url|signature_url|next_signature_url"
# contract. argv: <releases-json-path> <family> [expected-tag].
parse_release_assets() {
  local family="${1:-arch}"
  local expected_tag="${2:-}"
  python3 -c '
import json, re, sys
from urllib.parse import urlparse
try:
    data = json.load(sys.stdin)
    tag = data["tag_name"]
    if data.get("draft") is not False or data.get("prerelease") is not False:
        raise ValueError("not a stable release")
    if not re.fullmatch(r"v[0-9][A-Za-z0-9.+_-]*", tag):
        raise ValueError("invalid tag")
    if len(sys.argv) > 3 and sys.argv[3] and tag != sys.argv[3]:
        raise ValueError("release tag does not match the requested tag")
    package_pattern = {
        "arch": r"abood-appinstall-[0-9][A-Za-z0-9.+_-]*-any\.pkg\.tar\.zst",
        "debian": r"abood-appinstall_[0-9][A-Za-z0-9.+~-]*_all\.deb",
        "fedora": r"abood-appinstall-[0-9][A-Za-z0-9.+_~-]*-[0-9][A-Za-z0-9._+~]*\.noarch\.rpm",
    }[sys.argv[2]]
    found = {}
    for asset in data["assets"]:
        name, url = asset["name"], asset["browser_download_url"]
        if (name in ("SHA256SUMS", "appinstall-release.json",
                    "appinstall-release.json.asc", "appinstall-release.json.next.asc")
                or re.fullmatch(package_pattern, name)):
            expected = "https://github.com/aboodmohd/-AppInstall/releases/download/" + tag + "/" + name
            local_fixture = bool(sys.argv[1]) and urlparse(url).scheme == "file" and url.endswith("/" + name)
            if url != expected and not local_fixture:
                raise ValueError("unexpected asset URL")
            key = {"SHA256SUMS": "sums", "appinstall-release.json": "manifest",
                   "appinstall-release.json.asc": "signature",
                   "appinstall-release.json.next.asc": "next_signature"}.get(name, "pkg")
            if key in found:
                raise ValueError("ambiguous release assets")
            found[key] = (name, url)
    pkg, sums = found["pkg"], found["sums"]
    manifest_asset, signature = found["manifest"], found["signature"]
    if sys.argv[2] == "debian" and not pkg[0].startswith("abood-appinstall_" + tag[1:] + "-"):
        raise ValueError("Debian package version does not match release")
    if sys.argv[2] == "fedora" and not pkg[0].startswith("abood-appinstall-" + tag[1:] + "-"):
        raise ValueError("Fedora RPM version does not match release")
    next_signature = found.get("next_signature", ("", ""))[1]
    print("|".join((tag, pkg[1], sums[1], pkg[0], manifest_asset[1], signature[1], next_signature)))
except (ValueError, KeyError, TypeError):
    sys.exit(4)
' "$TEST_RELEASES_JSON" "$family" "$expected_tag"
}

# resolve_release -> latest stable release.
# Contract: "tag|pkg_url|sums_url|pkg_name|manifest_url|signature_url|next_signature_url"
resolve_release() {
  local family="${1:-arch}" json
  json="$(api_get "/repos/${REPO_SLUG}/releases/latest")" || return 4
  parse_release_assets "$family" "" <<<"$json"
}

# resolve_release_for_tag family tag -> the official published stable release for
# one exact tag (used by --reanchor-trust to re-verify the installed version).
resolve_release_for_tag() {
  local family="${1:-arch}" tag="${2:-}" json
  [[ "$tag" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] || return 2
  json="$(api_get "/repos/${REPO_SLUG}/releases/tags/${tag}")" || return 4
  parse_release_assets "$family" "$tag" <<<"$json"
}

# ---------------------------------------------------------------------------
# Download + checksum verification
# ---------------------------------------------------------------------------
download_to() { # url dest
  local protocols='=https'
  [[ -n "$TEST_RELEASES_JSON" && "$1" == file://* ]] && protocols='=file'
  curl -q -fsSL --proto "$protocols" --proto-redir '=https' --connect-timeout 15 --max-time 600 --retry 2 -o "$2" -- "$1" || { rm -f -- "$2"; return 4; }
  chmod 0644 "$2" 2>/dev/null || true
}

# verify_checksums dir pkg_name — exactly one matching line must validate.
verify_checksums() {
  local dir="$1" pkg="$2" line
  # Release manifests can list other assets. Validate only the selected
  # basename, without letting manifest paths cause reads outside the temp dir.
  line="$(python3 - "$dir/SHA256SUMS" "$pkg" <<'CHECKSUM'
import re, sys
lines = []
for line in open(sys.argv[1], encoding="utf-8"):
    match = re.fullmatch(r"([0-9a-fA-F]{64}) [ *](.+)\n?", line)
    if match and match[2].rstrip("\n") == sys.argv[2]:
        lines.append(match[1] + "  " + sys.argv[2])
if len(lines) != 1:
    sys.exit(3)
print(lines[0])
CHECKSUM
)" || return 3
  (cd "$dir" && printf '%s\n' "$line" | sha256sum --check --strict - >/dev/null 2>&1) || return 3
  return 0
}

# ---------------------------------------------------------------------------
# Existing installation and conflict handling
# ---------------------------------------------------------------------------
installed_version() { # -> version string, empty when absent
  local owner metadata status version url
  if [[ "${1:-arch}" == fedora ]]; then
    rpm -qf --qf '%{NAME}|%{URL}|%{VERSION}-%{RELEASE}\n' "$APP_BIN" 2>/dev/null |
      awk -F'|' -v name="$PACKAGE_ID" -v url="$PROJECT_URL" '$1==name && $2==url {print $3}'
    return 0
  fi
  if [[ "${1:-arch}" == debian ]]; then
    owner="$(dpkg-query -S "$APP_BIN" 2>/dev/null)" || return 0
    [[ "$owner" == "$PACKAGE_ID: $APP_BIN" ]] || return 0
    IFS='|' read -r status url version < <(dpkg-query -W -f='${Status}|${Homepage}|${Version}\n' "$PACKAGE_ID" 2>/dev/null) || return 0
    [[ "$url" == "$PROJECT_URL" && ( "$status" == 'install ok installed' || "$status" == 'hold ok installed' ) ]] && printf '%s\n' "$version"
    return 0
  fi
  owner="$(LC_ALL=C pacman -Qoq -- "$APP_BIN" 2>/dev/null)" || return 0
  [[ "$owner" == "$PACKAGE_ID" ]] || return 0
  metadata="$(LC_ALL=C pacman -Qi "$PACKAGE_ID" 2>/dev/null)" || return 0
  awk -v url="$PROJECT_URL" '
    /^URL[[:space:]]*:/ { sub(/^[^:]*:[[:space:]]*/, ""); official=($0 == url) }
    /^Version[[:space:]]*:/ { sub(/^[^:]*:[[:space:]]*/, ""); version=$0 }
    END { if (official) print version }
  ' <<<"$metadata"
}

package_slot_occupied() {
  case "$1" in
    fedora) rpm -q "$PACKAGE_ID" >/dev/null 2>&1 ;;
    debian) dpkg-query -W -f='${db:Status-Status}\n' "$PACKAGE_ID" 2>/dev/null |
      grep -qx installed ;;
    *) pacman -Qq "$PACKAGE_ID" >/dev/null 2>&1 ;;
  esac
}

version_relation() { # a b -> a>b:1  a==b:0  a<b:-1  (empty comparison generic)
  if [[ "${3:-arch}" == fedora ]]; then
    # Native RPM's EVR comparison. The strict whitelist prevents Lua injection.
    local result=""
    if [[ ! "$1" =~ ^[A-Za-z0-9._:+~^-]+$ || ! "$2" =~ ^[A-Za-z0-9._:+~^-]+$ ]]; then
      printf 'unk\n'; return 0
    fi
    result="$(rpm --eval "%{lua:print(rpm.vercmp('$1','$2'))}" 2>/dev/null)" || result="?"
    case "$result" in
      -1) printf 'lt\n' ;;
       0) printf 'eq\n' ;;
       1) printf 'gt\n' ;;
       *) printf 'unk\n' ;;
    esac
    return 0
  fi
  if [[ "${3:-arch}" == debian ]]; then
    if dpkg --compare-versions "$1" eq "$2"; then printf 'eq\n'
    elif dpkg --compare-versions "$1" gt "$2"; then printf 'gt\n'
    elif dpkg --compare-versions "$1" lt "$2"; then printf 'lt\n'
    else printf 'unk\n'
    fi
    return 0
  fi
  if have_cmd vercmp; then
    local r
    r="$(vercmp "$1" "$2")" || r="?"
    case "$r" in 1) printf 'gt\n';; 0) printf 'eq\n';; -1) printf 'lt\n';; *) printf 'unk\n';; esac
    return 0
  fi
  [[ "$1" == "$2" ]] && { printf 'eq\n'; return 0; }
  printf 'unk\n'
}

# Returns 0 when no blocking conflict remains; may remove with consent, else exits.
check_shadow_conflicts() {
  local found=0
  [[ -e "$APP_LOCAL_BIN" ]] && found=$((found+1))
  [[ -e "/usr/local/bin/abood-appinstall" ]] && found=$((found+1))
  if ((found == 0)); then
    return 0
  fi
  warn "A user-local AppInstall installation was found that would shadow /usr/bin/abood-appinstall:"
  [[ -e "$APP_LOCAL_BIN" ]] && warn "  $APP_LOCAL_BIN"
  [[ -e "/usr/local/bin/abood-appinstall" ]] && warn "  /usr/local/bin/abood-appinstall"
  info "Records, containers and settings under ~ are never touched by cleanup."
  if [[ $DRY_RUN -eq 1 ]]; then
    printf '[dry-run] would ask to remove the conflicting source install first\n'
    return 0
  fi
  local consented=0
  if [[ $REMOVE_SOURCE_INSTALL -eq 1 ]]; then
    # Explicit opt-in flag: the only noninteractive way to authorize removal.
    consented=1
  elif [[ $TTY_OK -eq 1 && $DRY_RUN -eq 0 ]]; then
    # Interactive terminal only. --yes / ASSUME_YES does NOT authorize source
    # removal: removing an existing installation is a destructive decision that
    # always needs either --remove-source-install or a live confirmation.
    ASSUME_YES=0 ask "Remove the conflicting user-local AppInstall now (runs its uninstaller; your records, containers and settings are preserved)?" n && consented=1
  fi
  if ((consented == 0)); then
    bad "Refusing to continue while a user-local AppInstall shadows the package. See INSTALL.md."
    bad "Re-run with --remove-source-install if you want it removed, or remove it manually first."
    exit 2
  fi
  if [[ -e "$APP_LOCAL_BIN" && -x "$HOME/.local/bin/abood-appinstall-uninstall" ]]; then
    "$HOME/.local/bin/abood-appinstall-uninstall" || die 2 "Source uninstaller failed; resolve it manually before continuing."
  fi
  [[ ! -e "$APP_LOCAL_BIN" ]] || die 2 "Could not verify and remove $APP_LOCAL_BIN; inspect it manually."
  if [[ -e "/usr/local/bin/abood-appinstall" ]]; then
    bad "/usr/local/bin/abood-appinstall is outside this installer's scope — inspect it manually before continuing."
    exit 2
  fi
  log_write "shadow-conflict-cleared"
  return 0
}

# ---------------------------------------------------------------------------
# Per-user MIME default management (backup → set → restore)
# ---------------------------------------------------------------------------
STATE_BACKUP_TSV="${STATE_DIR}/previous-mime-defaults.tsv"
STATE_RESTORE_SCRIPT="${STATE_DIR}/restore-mime-defaults.sh"

mimeapps_path() {
  printf '%s/mimeapps.list\n' "${XDG_CONFIG_HOME:-$HOME/.config}"
}

xdg_query_default() { xdg-mime query default "$1" 2>/dev/null || printf '\n'; }

backup_mime_defaults() { # idempotent: first backup wins; returns backup path
  mkdir -p "$STATE_DIR"
  if [[ -f "$STATE_BACKUP_TSV" ]]; then
    log_write "backup-kept path=$STATE_BACKUP_TSV"
    printf '%s\n' "$STATE_BACKUP_TSV"
    return 0
  fi
  local mime prev staging
  staging="$(mktemp "$STATE_DIR/.mime-backup-XXXXXX")"
  for mime in "${MIME_TYPES[@]}"; do
    prev="$(xdg_query_default "$mime")"
    printf '%s\t%s\n' "$mime" "$prev" >>"$staging"
  done
  mv -- "$staging" "$STATE_BACKUP_TSV"
  if [[ -f "$(mimeapps_path)" ]]; then
    cp -p -- "$(mimeapps_path)" "${STATE_DIR}/previous-mimeapps.list.bak" || true
  fi
  chmod 600 "$STATE_BACKUP_TSV" 2>/dev/null || true
  log_write "backup-created path=$STATE_BACKUP_TSV"
  printf '%s\n' "$STATE_BACKUP_TSV"
}

write_restore_script() {
  mkdir -p "$STATE_DIR"
  cat >"$STATE_RESTORE_SCRIPT" <<'RESTORE'
#!/usr/bin/env bash
# Restores the per-user MIME defaults that were active before AppInstall was
# made the default handler for supported package formats. Written by install.sh.
# Per-user only; never touches system-wide settings; safe to run repeatedly.
set -euo pipefail
TSV="${XDG_DATA_HOME:-$HOME/.local/share}/appinstall/installer/previous-mime-defaults.tsv"
MIMEAPPS="${XDG_CONFIG_HOME:-$HOME/.config}/mimeapps.list"
if [[ ! -r "$TSV" ]]; then
  echo "No saved MIME default backup found at: $TSV" >&2
  echo "Nothing to restore." >&2
  exit 0
fi
if [[ ! -f "$MIMEAPPS" ]]; then
  mkdir -p -- "${MIMEAPPS%/*}" 2>/dev/null || true
fi
if ! touch "$MIMEAPPS" 2>/dev/null; then
  echo "Cannot write $MIMEAPPS" >&2
  exit 1
fi
DESKTOP_ID="io.github.aboodmohd.AppInstall.desktop"
python3 - "$TSV" "$MIMEAPPS" <<'PY'
import os
import sys
tsv_path, mimeapps_path = sys.argv[1], sys.argv[2]
DESKTOP_ID = "io.github.aboodmohd.AppInstall.desktop"

ours = set()   # every MIME the installer may have set a default for
prev = {}      # only those that had a non-empty previous default
for raw in open(tsv_path, encoding="utf-8"):
    line = raw.rstrip("\n")
    if not line or "\t" not in line:
        continue
    mime, val = line.split("\t", 1)
    ours.add(mime)
    if val.strip():
        prev[mime] = val.strip()


try:
    text = open(mimeapps_path, encoding="utf-8").read()
except FileNotFoundError:
    text = ""
out = []
section = None
for line in text.splitlines(keepends=True):
    stripped = line.strip()
    if stripped.startswith("[") and stripped.endswith("]"):
        section = stripped[1:-1]
    if section in ("Default Applications", "Added Associations") and "=" in stripped:
        key, value = stripped.split("=", 1)
        mime = key.strip()
        handlers = [item for item in value.split(";") if item]
        if mime in ours and DESKTOP_ID in handlers:
            if section == "Default Applications" and handlers[0] == DESKTOP_ID:
                saved = prev.get(mime, "")
                handlers = [item for item in saved.split(";") if item and item != DESKTOP_ID]
            else:
                handlers = [item for item in handlers if item != DESKTOP_ID]
            if not handlers:
                continue
            line = mime + "=" + ";".join(handlers) + ";\n"
    out.append(line)
# Replace atomically so a failed write leaves the original configuration intact.
import tempfile
fd, staging = tempfile.mkstemp(prefix=".appinstall-mime-", dir=os.path.dirname(mimeapps_path))
try:
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        stream.writelines(out)
    os.chmod(staging, os.stat(mimeapps_path).st_mode & 0o777)
    os.replace(staging, mimeapps_path)
finally:
    if os.path.exists(staging):
        os.unlink(staging)
print("Restored AppInstall defaults; later user choices were preserved.")
PY
if command -v kbuildsycoca6 >/dev/null 2>&1; then
  kbuildsycoca6 --noincremental >/dev/null 2>&1 || true
fi
if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "${XDG_DATA_HOME:-$HOME/.local/share}/applications" >/dev/null 2>&1 || true
fi
echo "Per-user MIME defaults restoration attempted."
RESTORE
  chmod 0700 "$STATE_RESTORE_SCRIPT"
}

set_mime_defaults() {
  local mime got ok=0 fail=0
  for mime in "${MIME_TYPES[@]}"; do
    if xdg-mime default "$DESKTOP_ID" "$mime" >/dev/null 2>&1; then
      got="$(xdg_query_default "$mime")"
      if [[ "$got" == "$DESKTOP_ID" ]]; then
        ok=$((ok + 1))
      else
        fail=$((fail + 1))
        warn "Default for $mime did not resolve to $DESKTOP_ID (got '${got}')."
      fi
    else
      fail=$((fail + 1))
      warn "xdg-mime failed for $mime."
    fi
  done
  if ((ok == ${#MIME_TYPES[@]} && fail == 0)); then
    info "Default handler set for all ${#MIME_TYPES[@]} supported package MIME types (per-user only)."
    log_write "set-mime-defaults ok=$ok"
  else
    warn "Applied $ok of ${#MIME_TYPES[@]} defaults ($fail unresolved). Reset any time:"
    warn "  $STATE_RESTORE_SCRIPT"
    log_write "set-mime-defaults ok=$ok fail=$fail"
  fi
}

maybe_set_defaults() {
  if [[ $DRY_RUN -eq 1 ]]; then
    info "[dry-run] would offer per-user MIME defaults; no associations changed."
    return 0
  fi
  if [[ $NO_DEFAULTS -eq 1 ]]; then
    info "Skipping file-association changes (--no-defaults)."
    return 0
  fi
  if ! have_cmd xdg-mime; then
    warn "xdg-mime not found (xdg-utils). Cannot manage per-user defaults; skipping."
    return 0
  fi
  local want=0
  if [[ $SET_DEFAULTS -eq 1 ]]; then
    want=1
  elif [[ $DRY_RUN -eq 1 ]]; then
    printf '[dry-run] would ask: make AppInstall the default handler for AppImage/Flatpak/DEB/RPM files (9 MIME types)?\n'
    return 0
  elif [[ $ASSUME_YES -eq 0 ]] && ask "Make AppInstall the default application for AppImage, Flatpak, DEB and RPM files (all 9 advertised MIME types)? Your previous per-user defaults are backed up and can be restored." n; then
    want=1
  fi
  if ((want == 0)); then
    info "Keeping existing file associations. You can set defaults later with:"
    info "  xdg-mime default $DESKTOP_ID application/vnd.appimage   (repeat for other types)"
    return 0
  fi
  backup_mime_defaults >/dev/null
  write_restore_script
  set_mime_defaults
  info "Backup of previous defaults: $STATE_BACKUP_TSV"
  info "Restore script (safe):        $STATE_RESTORE_SCRIPT"
}

# ---------------------------------------------------------------------------
# Optional backends and container readiness
# ---------------------------------------------------------------------------
missing_optional_pkgs() { # prints missing, one per line
  local p
  for p in "${OPTIONAL_PKGS[@]}"; do
    pacman -Q -- "$p" >/dev/null 2>&1 || printf '%s\n' "$p"
  done
}

audit_optional_backends() {
  if [[ $DRY_RUN -eq 1 ]]; then
    info "[dry-run] would audit optional backends; no packages installed."
    return 0
  fi
  local missing
  missing="$(missing_optional_pkgs)"
  if [[ -z "$missing" ]]; then
    info "Optional backends: all present (flatpak, podman, distrobox, squashfs-tools, fuse2, kdialog/zenity, libnotify)."
    return 0
  fi
  local display
  display="$(tr '\n' ', ' <<<"$missing")"
  display="${display%%,}"
  info "Optional backends not installed: $display"
  local want=0
  if [[ $WITH_OPTIONAL -eq 1 ]]; then
    want=1
  elif [[ $NO_OPTIONAL -eq 0 && $DRY_RUN -eq 0 ]]; then
    ask "Install the optional backends above with pacman? Recommended for Flatpak/AppImage preview and DEB/RPM via Distrobox." n && want=1
  elif [[ $DRY_RUN -eq 1 ]]; then
    printf '[dry-run] would ask to install optional backends\n'
  fi
  if ((want == 0)); then
    info "Skipping optional backends. Add later with: sudo pacman -S --needed flatpak podman distrobox squashfs-tools fuse2"
    return 0
  fi
  mapfile -t to_install <<<"$missing"
  info "Installing optional backends: ${to_install[*]}"
  local pacman_flags=(--needed)
  [[ $ASSUME_YES -eq 1 ]] && pacman_flags+=(--noconfirm)
  if ! run_root pacman -S "${pacman_flags[@]}" -- "${to_install[@]}"; then
    warn "Optional backend installation had errors — AppInstall core still works; review pacman's output."
    return 0
  fi
  log_write "optional-backends-installed $(echo "$missing" | tr '\n' ' ')"
}

rootless_podman_report() {
  if [[ $DRY_RUN -eq 1 ]]; then
    info "[dry-run] skipping Podman runtime probe."
    return 0
  fi
  if ! have_cmd podman; then
    info "Podman not present — DEB/RPM via Distrobox stays unavailable until installed."
    return 0
  fi
  if podman unshare true >/dev/null 2>&1; then
    info "Rootless Podman verified working (user namespaces OK)."
    if have_cmd distrobox; then
      info "Distrobox present. Containers are NOT created by setup — only when you install your first .deb/.rpm with AppInstall."
    else
      warn "Distrobox missing; install 'distrobox' for DEB/RPM support."
    fi
  else
    warn "Podman present but rootless user namespaces do not work yet (podman unshare failed)."
    warn "Often fixed by logging out/in once (user session restart) or enabling user namespaces."
    warn "AppInstall itself works; only DEB/RPM-through-Distrobox needs this."
    log_write "rootless-podman-unshare-failed"
  fi
}

# ---------------------------------------------------------------------------
# Package install
# ---------------------------------------------------------------------------
package_version_from_asset() { # native package filename -> version-release
  local base="${1##*/}"
  if [[ "$base" == abood-appinstall-*.noarch.rpm ]]; then
    base="${base%.noarch.rpm}"
    printf '%s\n' "${base#abood-appinstall-}"
    return 0
  fi
  if [[ "$base" == abood-appinstall_*_all.deb ]]; then
    base="${base#abood-appinstall_}"
    printf '%s\n' "${base%_all.deb}"
    return 0
  fi
  base="${base%.pkg.tar.zst}"
  base="${base%-any}"
  printf '%s\n' "${base#abood-appinstall-}"
}

pkg_installed_state_hint() { # installed_version target_version -> words for dry-run
  if [[ -z "$1" ]]; then printf 'fresh install\n'; return 0; fi
  case "$(version_relation "$1" "$2" "${3:-arch}")" in
    eq) printf 'skip (already this version)\n' ;;
    gt) printf 'skip (installed %s is newer)\n' "$1" ;;
    unk) printf 'refuse (cannot compare %s with %s)\n' "$1" "$2" ;;
    *)  printf "upgrade %s -> %s\n" "$1" "$2" ;;
  esac
}

native_artifact_name() { # family version-release
  case "$1" in
    debian) printf 'abood-appinstall_%s_all.deb\n' "$2" ;;
    fedora) printf 'abood-appinstall-%s.noarch.rpm\n' "$2" ;;
    arch) printf 'abood-appinstall-%s-any.pkg.tar.zst\n' "$2" ;;
  esac
}

verify_native_payload() { # compare the installed launcher to the signed package
  local pkg="$1" family="$2" path=/usr/lib/abood-appinstall/appinstall expected actual
  [[ -f "$path" && ! -L "$path" && "$(readlink -f "$APP_BIN")" == "$path" ]] || return 1
  case "$family" in
    debian) expected="$(dpkg-deb --fsys-tarfile "$pkg" | tar -xOf - ".$path" | sha256sum)" || return 1 ;;
    arch) expected="$(bsdtar -xOf "$pkg" "${path#/}" | sha256sum)" || return 1 ;;
    fedora)
      [[ "$(rpm -qp --qf '%{FILEDIGESTALGO}' "$pkg")" == 8 ]] || return 1
      expected="$(rpm -qp --qf '[%{FILENAMES}|%{FILEDIGESTS}\n]' "$pkg" |
        awk -F'|' -v path="$path" '$1 == path {print $2}')" || return 1
      ;;
  esac
  actual="$(sha256sum "$path")" || return 1
  [[ "${expected%% *}" =~ ^[0-9a-f]{64}$ && "${actual%% *}" == "${expected%% *}" ]]
}

native_recovery_required() {
  printf 'APPINSTALL_UPDATE_ERROR=recovery-required: %s\n' "$*" >&2
  die 6 "$*"
}

recover_native_update() { # pending-directory family installed-version-release
  local pending="$1" family="$2" installed="$3" pkg tag name
  [[ -d "$pending" && ! -L "$pending" && "$installed" =~ ^[0-9]+\.[0-9]+\.[0-9]+-[1-9][0-9]*$ ]] || return 1
  pkg="$(native_artifact_name "$family" "$installed")"
  tag="v${installed%-*}"
  TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/appinstall-install-XXXXXX")"
  local names=(appinstall-release.json appinstall-release.json.asc SHA256SUMS "$pkg")
  local next_signature=""
  if [[ -f "$pending/appinstall-release.json.next.asc" && ! -L "$pending/appinstall-release.json.next.asc" ]]; then
    names+=(appinstall-release.json.next.asc)
  fi
  for name in "${names[@]}"; do
    if [[ ! -f "$pending/$name" || -L "$pending/$name" ]] || ! cp -- "$pending/$name" "$TMP_DIR/$name"; then
      bad "Native recovery evidence is missing: $name"
      return 1
    fi
  done
  [[ -f "$TMP_DIR/appinstall-release.json.next.asc" ]] &&
    next_signature="$TMP_DIR/appinstall-release.json.next.asc"
  if ! verify_signed_release "$TMP_DIR" "$pkg" "$tag" "$family" "" "$next_signature"; then
    # The floor may already contain this exact manifest (interrupted after the
    # advance). Its key is recorded, so the evidence is safe to retire.
    if _trust_python recorded "$TMP_DIR" "" "" "" ""; then
      _trust_python retire-native "$TMP_DIR" || { bad "Native recovery evidence could not be cleared"; return 1; }
      cleanup
      TMP_DIR=""
      return 0
    fi
    bad "Native recovery signature verification failed"
    return 1
  fi
  verify_checksums "$TMP_DIR" "$pkg" || {
    bad "Native recovery package checksum failed"
    return 1
  }
  verify_native_payload "$TMP_DIR/$pkg" "$family" || {
    bad "Installed native payload does not match signed evidence"
    return 1
  }
  [[ "$(installed_version "$family")" == "$installed" ]] || {
    bad "Installed native version changed during recovery"
    return 1
  }
  advance_signed_release "$TMP_DIR" || {
    bad "Native trust floor could not be advanced"
    return 1
  }
  _trust_python retire-native "$TMP_DIR" || {
    bad "Native recovery evidence could not be cleared"
    return 1
  }
  cleanup
  TMP_DIR=""
}

# Re-anchor the native trust floor to the installed version's official signed
# release. This re-verifies the signed manifest, checksums and installed payload
# for the installed version's tag and advances the floor. It installs nothing,
# stages no evidence and never changes the package. Used to escape a
# trust-floor/installed-version mismatch without a reinstall (U-F1).
reanchor_native_trust() { # family installed-version-release
  local family="${1:-arch}" installed="${2:-}"
  [[ "$installed" =~ ^[0-9]+\.[0-9]+\.[0-9]+-[1-9][0-9]*$ ]] ||
    die 2 "No installed native AppInstall package to re-anchor."
  local tag="v${installed%-*}"
  local release pkg_url sums_url pkg_name manifest_url signature_url next_signature_url resolved_tag
  release="$(resolve_release_for_tag "$family" "$tag")" ||
    die 4 "The official ${tag} release could not be fetched; nothing was changed."
  IFS='|' read -r resolved_tag pkg_url sums_url pkg_name manifest_url signature_url next_signature_url <<<"$release"
  [[ "$resolved_tag" == "$tag" ]] || die 4 "The fetched release tag does not match ${tag}; nothing was changed."
  local pkg_ver
  pkg_ver="$(package_version_from_asset "$pkg_name")"
  [[ "$pkg_ver" == "$installed" ]] ||
    die 4 "The official ${tag} package does not describe the installed version; nothing was changed."

  if [[ $DRY_RUN -eq 1 ]]; then
    printf '[dry-run] would download:  %s\n' "$manifest_url"
    printf '[dry-run] would download:  %s\n' "$signature_url"
    printf '[dry-run] would download:  %s\n' "$sums_url"
    printf '[dry-run] would download:  %s\n' "$pkg_url"
    printf '[dry-run] then: verify signature, checksums and installed payload; advance the trust floor to %s without installing.\n' "$tag"
    printf '[dry-run] done — no changes were made.\n'
    return 0
  fi

  TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/appinstall-install-XXXXXX")"
  info "Downloading the official signed release for ${tag}…"
  download_to "$manifest_url" "${TMP_DIR}/appinstall-release.json" ||
    { rm -rf -- "$TMP_DIR"; TMP_DIR=""; die 4 "Signed release manifest download failed; nothing was changed."; }
  download_to "$signature_url" "${TMP_DIR}/appinstall-release.json.asc" ||
    { rm -rf -- "$TMP_DIR"; TMP_DIR=""; die 4 "Release signature download failed; nothing was changed."; }
  download_to "$sums_url" "${TMP_DIR}/SHA256SUMS" ||
    { rm -rf -- "$TMP_DIR"; TMP_DIR=""; die 4 "Checksum manifest download failed; nothing was changed."; }
  local next_signature_file=""
  if [[ -n "$next_signature_url" ]]; then
    download_to "$next_signature_url" "${TMP_DIR}/appinstall-release.json.next.asc" ||
      { rm -rf -- "$TMP_DIR"; TMP_DIR=""; die 4 "Rotation signature download failed; nothing was changed."; }
    next_signature_file="${TMP_DIR}/appinstall-release.json.next.asc"
  fi
  info "Verifying the signed release manifest for ${tag}…"
  if ! verify_signed_release "$TMP_DIR" "$pkg_name" "$tag" "$family" "" "$next_signature_file"; then
    bad "Release signature verification FAILED. Nothing was changed."
    rm -rf -- "$TMP_DIR"; TMP_DIR=""
    return 3
  fi
  info "Downloading package to the private temp directory…"
  download_to "$pkg_url" "${TMP_DIR}/${pkg_name}" ||
    { rm -rf -- "$TMP_DIR"; TMP_DIR=""; die 4 "Package download failed; nothing was changed."; }
  if ! verify_checksums "$TMP_DIR" "$pkg_name"; then
    bad "Checksum verification FAILED. Nothing was changed."
    rm -rf -- "$TMP_DIR"; TMP_DIR=""
    return 3
  fi
  verify_native_payload "${TMP_DIR}/${pkg_name}" "$family" || {
    bad "Installed native payload does not match the signed release. Nothing was changed."
    rm -rf -- "$TMP_DIR"; TMP_DIR=""
    return 3
  }
  [[ "$(installed_version "$family")" == "$installed" ]] || {
    bad "The installed native version changed during re-anchoring; nothing was changed."
    rm -rf -- "$TMP_DIR"; TMP_DIR=""
    return 5
  }
  if ! advance_signed_release "$TMP_DIR"; then
    bad "The trust-state floor could not be recorded. Nothing was installed."
    rm -rf -- "$TMP_DIR"; TMP_DIR=""
    return 6
  fi
  rm -rf -- "$TMP_DIR"; TMP_DIR=""
  info "Trust state re-anchored for installed ${tag}. Nothing was installed or changed."
}

install_package_file() { # verified pkg path
  local pkg="$1"
  if [[ "${2:-arch}" == fedora ]]; then
    local flags=()
    [[ $ASSUME_YES -eq 1 ]] && flags+=(-y)
    info "Installing package with Fedora DNF: $(basename "$pkg")"
    run_root dnf "${flags[@]}" install "$pkg" || { bad "DNF installation failed. Review its output."; return 5; }
    [[ -e "$APP_BIN" ]] || die 5 "DNF finished but $APP_BIN is missing."
    return 0
  fi
  if [[ "${2:-arch}" == debian ]]; then
    local flags=(--no-install-recommends)
    [[ $ASSUME_YES -eq 1 ]] && flags+=(-y)
    info "Installing package with APT: $(basename "$pkg")"
    run_root apt-get "${flags[@]}" install "$pkg" || { bad "APT installation failed. Review its output."; return 5; }
    [[ -e "$APP_BIN" ]] || die 5 "APT finished but $APP_BIN is missing."
    return 0
  fi
  info "Installing package: pacman -U $(basename "$pkg")"
  if [[ $TTY_OK -eq 1 && -z "$DESKTOP_UPDATE" ]]; then
    run_root pacman -U --needed -- "$pkg" || { bad "pacman reported an error. Review its output."; return 5; }
  else
    if [[ $ASSUME_YES -ne 1 ]]; then
      die 2 "Package install needs explicit consent in a noninteractive context. Re-run with --yes (or from a terminal)."
    fi
    run_root pacman -U --needed --noconfirm -- "$pkg" || { bad "pacman reported an error. Review its output."; return 5; }
  fi
  [[ -e "$APP_BIN" ]] || die 5 "pacman finished but $APP_BIN is missing — treat the install as failed and re-run."
  if [[ -f /usr/lib/abood-appinstall/install_mode.py ]]; then
    python3 /usr/lib/abood-appinstall/install_mode.py --repair-native-desktop >/dev/null 2>&1 || true
  fi
  info "AppInstall installed: $APP_BIN exists."
  log_write "pacman-U-ok pkg=$(basename "$pkg")"
}

# ---------------------------------------------------------------------------
# Uninstall path (--uninstall)
# ---------------------------------------------------------------------------
uninstall_flow() {
  local family="${1:-arch}"
  local remove_command=(pacman -R)
  [[ "$family" == debian ]] && remove_command=(apt-get remove)
  [[ "$family" == fedora ]] && remove_command=(dnf remove)
  if [[ $DRY_RUN -eq 1 ]]; then
    info "[dry-run] would offer package removal and association restoration."
    return 0
  fi
  info "Removing AppInstall package and optionally restoring previous file associations."
  info "Your application records, containers, launchers, logs and settings under ~ are always preserved."
  if ! ask "Remove the system package now (${remove_command[*]} $PACKAGE_ID)? AppInstall windows should be closed first." n; then
    info "Keeping the package; nothing was changed."
    return 0
  fi
  if [[ -z "$(installed_version "$family")" ]]; then
    info "AppInstall does not appear to be installed through the native package manager; nothing to remove."
  else
    if python3 /usr/lib/abood-appinstall/launch_monitor.py --help 2>/dev/null |
         grep -q -- '--detach-launchers'; then
      python3 /usr/lib/abood-appinstall/launch_monitor.py --detach-launchers ||
        die 5 "Could not detach managed launchers safely. AppInstall was not removed."
    else
      info "Installed helper has no launcher-detach support; leaving launchers unchanged."
    fi
    if [[ "$family" == fedora ]]; then
      local dnf_flags=()
      [[ $ASSUME_YES -eq 1 ]] && dnf_flags+=(-y)
      run_root dnf "${dnf_flags[@]}" remove --no-autoremove "$PACKAGE_ID" || die 5 "DNF removal failed."
    elif [[ "$family" == debian ]]; then
      local apt_flags=()
      [[ $ASSUME_YES -eq 1 ]] && apt_flags+=(-y)
      run_root apt-get "${apt_flags[@]}" remove "$PACKAGE_ID" || die 5 "APT removal failed."
    elif [[ $ASSUME_YES -eq 1 ]]; then
      run_root pacman -R --noconfirm "$PACKAGE_ID" || die 5 "pacman -R failed; see pacman's output above."
    else
      run_root pacman -R "$PACKAGE_ID" || die 5 "pacman -R failed; see pacman's output above."
    fi
    info "Package removed."
  fi
  if [[ -f "$STATE_BACKUP_TSV" ]] && ask "Restore your previous file associations (defaults that were active before AppInstall)?" n; then
    write_restore_script
    "$STATE_RESTORE_SCRIPT" || warn "Restore script had errors; backup remains at $STATE_BACKUP_TSV."
  else
    [[ -f "$STATE_BACKUP_TSV" ]] && info "Backup kept at $STATE_BACKUP_TSV — run this any time to restore defaults:"
    [[ -f "$STATE_BACKUP_TSV" ]] && info "  $STATE_RESTORE_SCRIPT"
  fi
  log_write "appinstall-uninstalled"
  info "Uninstall complete."
}

# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
usage() {
  cat <<HELP
AppInstall one-command installer (stable releases only; Arch/CachyOS, Debian/Ubuntu/Mint, Fedora 44).

  bash install.sh [flags]

Downloads the package for the detected distribution.

Flags:
  --yes, -y                answer yes to installer prompts (install, upgrade, optional backends; NOT defaults)
  --set-defaults           opt in (noninteractively) to making AppInstall the default for all supported formats
  --no-defaults            never change default file associations
  --with-optional          install optional backends without asking
  --no-optional            do not offer optional backends
  --remove-source-install  consent to removing a conflicting user-local AppInstall (records preserved)
  --allow-arch-like        enable other arch-like distros outside the tested list (use at your own risk)
  --uninstall              remove AppInstall; offers restoring previous associations
  --recover-trust          reconcile a locally interrupted signed update
  --reanchor-trust         re-verify the installed version's official signed release and re-anchor the trust floor (installs nothing)
  --dry-run                show the plan; change nothing
  --help                   show this help
  --version                print installer version

Notes:
  * Optional backend installation is offered on Arch and CachyOS.
  * On APT systems, only required dependencies are installed.
  * Stable GitHub releases only — drafts and prereleases are never used.
  * Per-user file association changes only; previous defaults are backed up.
HELP
}

parse_flags() {
  while (($#)); do
    case $1 in
      --desktop-check) DESKTOP_CHECK=1 ;;
      --desktop-update)
        [[ ${2:-} =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] || die 2 "Invalid update version."
        DESKTOP_UPDATE="$2"
        shift
        ;;
      --yes|-y) ASSUME_YES=1 ;;
      --set-defaults) SET_DEFAULTS=1 ;;
      --no-defaults) NO_DEFAULTS=1 ;;
      --with-optional) WITH_OPTIONAL=1 ;;
      --no-optional) NO_OPTIONAL=1 ;;
      --remove-source-install) REMOVE_SOURCE_INSTALL=1 ;;
      --allow-arch-like) ALLOW_ARCH_LIKE=1 ;;
      --uninstall) UNINSTALL=1 ;;
      --recover-trust) RECOVER_TRUST=1 ;;
      --reanchor-trust) REANCHOR_TRUST=1 ;;
      --dry-run) DRY_RUN=1 ;;
      --help|-h) usage; exit 0 ;;
      --version) printf 'appinstall-installer %s\n' "$INSTALLER_VERSION"; exit 0 ;;
      *) bad "Unknown flag: $1"; usage >&2; exit 2 ;;
    esac
    shift
  done
}

# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
main() {
  info "AppInstall one-command installer ${INSTALLER_VERSION}"
  info "Stable GitHub releases only."

  # --- 1. environment ------------------------------------------------
  local family distro_id arch de
  family="$(detect_family)"
  distro_id="$(detect_distro_id)"
  arch="$(detect_arch)"
  de="$(detect_de)"
  info "Detected: distro=${distro_id} family=${family} arch=${arch} desktop=${de}"
  log_write "start flags=$* family=${family} id=${distro_id} arch=${arch} de=${de}"

  # --- 2. support gate (STRICT: no untested installs by default) -------
  local install_command="pacman -U"
  local package_tools=(pacman)
  case "$distro_id" in
    debian|ubuntu|linuxmint)
      family=debian
      install_command="apt-get --no-install-recommends install"
      package_tools=(apt-get dpkg dpkg-query dpkg-deb)
      if [[ $WITH_OPTIONAL -eq 1 ]]; then
        die 2 "--with-optional is available on Arch and CachyOS. Install any optional backends through APT."
      fi
      ;;
    fedora)
      [[ "$(detect_distro_version)" == "44" ]] ||
        die 2 "Only Fedora 44 is verified for the candidate RPM. No changes made."
      family=fedora
      install_command="dnf install"
      package_tools=(dnf rpm)
      if [[ $WITH_OPTIONAL -eq 1 ]]; then
        die 2 "--with-optional is available only on Arch and CachyOS. Install Fedora optional backends through DNF."
      fi
      ;;
    *)
      if [[ "$family" != arch ]]; then
        die 2 "Unsupported distribution '$distro_id'. No package was downloaded and nothing was changed. Use the published portable archive (install-user.sh) instead; see INSTALL.md."
      fi
      ;;
  esac
  local is_supported=0
  [[ " $SUPPORTED_IDS " == *" $distro_id "* ]] && is_supported=1
  if [[ "$family" == arch ]] && ((is_supported == 0)); then
    if [[ $ALLOW_ARCH_LIKE -eq 1 ]]; then
      warn "Distro '${distro_id}' is arch-like but untested — continuing because --allow-arch-like was used. Install at your own risk."
    else
      bad "Arch-like distro '${distro_id}' is not in the tested list (${SUPPORTED_IDS})."
      bad "You can force installation with --allow-arch-like, but there is no compatibility claim. Otherwise use the portable archive (install-user.sh); see INSTALL.md."
      exit 2
    fi
  fi
  if ! supported_arch "$arch"; then
    bad "Architecture '${arch}' is not supported by the tested stable release (x86_64, aarch64)."
    bad "No untested builds will be installed."
    exit 2
  fi

  # --- 3. working tools (after the gate, so unsupported systems still get
  #        a helpful refusal even if a tool is missing) -------------------
  if ((EUID == 0)); then
    die 2 "Run as your regular desktop user; only package-manager commands use sudo."
  fi
  if ! need_cmds curl sha256sum "${package_tools[@]}"; then
    exit 2
  fi

  if [[ $DESKTOP_CHECK -eq 1 || -n "$DESKTOP_UPDATE" ]]; then
    [[ -z "$TEST_OS_RELEASE$TEST_RELEASES_JSON" ]] || die 2 "Desktop updates require the live release service."
    if [[ -n "$DESKTOP_UPDATE" ]]; then
      [[ -x /usr/bin/pkexec ]] || die 2 "Desktop authentication is unavailable. Update AppInstall in a terminal."
      have_cmd pkexec || die 2 "Install polkit and start a desktop authentication agent, or update in a terminal."
      ASSUME_YES=1
      NO_DEFAULTS=1
      NO_OPTIONAL=1
    fi
  fi
  prepare_tty
  if [[ $DESKTOP_CHECK -eq 0 && $TTY_OK -eq 0 && $ASSUME_YES -eq 0 && $DRY_RUN -eq 0 ]]; then
    die 2 "Noninteractive run without --yes: nothing was installed. Run from a terminal to answer prompts."
  fi
  if ! have_cmd python3; then
    if [[ "$family" == debian || "$family" == fedora || $DESKTOP_CHECK -eq 1 || -n "$DESKTOP_UPDATE" ]]; then
      die 2 "Install the distribution's python3 package, then retry."
    fi
    if [[ $DRY_RUN -eq 1 ]]; then
      info "[dry-run] Python is required to validate release metadata; would offer pacman -S --needed python."
      return 0
    fi
    ask "Install Python from the configured pacman repositories to validate release metadata?" n || die 2 "Python is required; nothing was installed."
    local python_flags=(--needed)
    [[ $ASSUME_YES -eq 1 ]] && python_flags+=(--noconfirm)
    run_root pacman -S "${python_flags[@]}" -- python || die 5 "Python dependency installation failed."
    have_cmd python3 || die 5 "Python is still unavailable after dependency installation."
  fi

  # --- 4. state cleanup (first-run hygiene) ----------------------------
  if [[ $DRY_RUN -eq 0 && $DESKTOP_CHECK -eq 0 && -z "$DESKTOP_UPDATE" ]]; then
    mkdir -p "$STATE_DIR"
    LOG_FILE="${STATE_DIR}/install-log.txt"
  fi
  log_write "start family=${family} id=${distro_id} arch=${arch} de=${de} dry_run=${DRY_RUN} assume_yes=${ASSUME_YES} set_defaults=${SET_DEFAULTS} no_defaults=${NO_DEFAULTS} with_optional=${WITH_OPTIONAL} no_optional=${NO_OPTIONAL} allow_arch_like=${ALLOW_ARCH_LIKE}"

  # --- 5. uninstall path ----------------------------------------------
  if [[ $UNINSTALL -eq 1 ]]; then
    prepare_tty
    uninstall_flow "$family"
    info "Done."
    return 0
  fi

  prepare_tty

  # --- 7. resolve the latest stable release ---------------------------
  if [[ $DESKTOP_CHECK -eq 0 && $DRY_RUN -eq 0 ]]; then
    local trust_dir="${XDG_STATE_HOME:-$HOME/.local/state}/appinstall" native_lock_fd
    have_cmd flock || die 2 "Install util-linux to lock the native update transaction."
    mkdir -p -- "$trust_dir"
    [[ ! -L "$trust_dir/.native-update.lock" &&
       ( ! -e "$trust_dir/.native-update.lock" || -f "$trust_dir/.native-update.lock" ) ]] ||
      die 6 "Invalid native update lock; recovery is required."
    (umask 077; : >> "$trust_dir/.native-update.lock")
    exec {native_lock_fd}>>"$trust_dir/.native-update.lock"
    flock -n "$native_lock_fd" || die 5 "Another AppInstall native update is active."
  fi
  local installed_rel="" installed="0"
  installed_rel="$(installed_version "$family")" || true
  if [[ -z "$installed_rel" ]] &&
     { package_slot_occupied "$family" || [[ -e "$APP_BIN" || -L "$APP_BIN" ]]; }; then
    die 2 "The $PACKAGE_ID package slot or launcher is occupied, but its ownership or origin does not match AppInstall."
  fi
  if [[ $DESKTOP_CHECK -eq 0 ]]; then
    check_shadow_conflicts
  fi
  [[ -n "$installed_rel" ]] && installed=1

  local pending_native="${XDG_STATE_HOME:-$HOME/.local/state}/appinstall/native-update-pending"
  if [[ -e "$pending_native" || -L "$pending_native" ]]; then
    if [[ $DESKTOP_CHECK -eq 1 ]]; then
      native_recovery_required "A signed native update is pending recovery."
    fi
    if [[ $RECOVER_TRUST -eq 1 || -n "$DESKTOP_UPDATE" ]]; then
      if ! recover_native_update "$pending_native" "$family" "$installed_rel"; then
        native_recovery_required "Local signed evidence could not verify the installed native package."
      fi
      if [[ -n "$DESKTOP_UPDATE" ]]; then
        printf 'APPINSTALL_UPDATED=%s\n' "$DESKTOP_UPDATE"
      else
        info "Trust state reconciled from local signed evidence."
      fi
      return 0
    fi
    native_recovery_required "A signed native update is pending recovery."
  fi
  if [[ $RECOVER_TRUST -eq 1 ]]; then
    if ! _trust_python native-status "" "" "" "" "$installed_rel"; then
      native_recovery_required "No local signed native recovery evidence is available."
    fi
    info "No native trust recovery is pending."
    return 0
  fi
  # Re-anchoring runs before the native-status gate: it is the escape hatch for
  # a trust-floor/installed-version mismatch that gate would otherwise reject.
  if [[ $REANCHOR_TRUST -eq 1 ]]; then
    [[ -z "$installed_rel" ]] &&
      die 2 "No installed native AppInstall package to re-anchor. Install AppInstall first."
    reanchor_native_trust "$family" "$installed_rel"
    return 0
  fi
  if ! _trust_python native-status "" "" "" "" "$installed_rel"; then
    native_recovery_required "Installed native version and trust floor differ without recovery evidence."
  fi

  info "Resolving the latest stable release from GitHub (drafts and prereleases are never used)…"
  local release tag pkg_url sums_url pkg_name
  release="$(resolve_release "$family")" ||
    die 4 "No $PACKAGE_ID asset for $family in the latest stable release, or the release could not be fetched. Legacy appinstall assets are not accepted."
  IFS='|' read -r tag pkg_url sums_url pkg_name manifest_url signature_url next_signature_url <<<"$release"
  local pkg_ver
  pkg_ver="$(package_version_from_asset "$pkg_name")"
  info "Latest stable: ${tag} — asset: ${pkg_name}"

  if [[ $DESKTOP_CHECK -eq 1 || -n "$DESKTOP_UPDATE" ]]; then
    [[ -n "$installed_rel" ]] || die 2 "A native AppInstall package is required for desktop updates."
    [[ "$pkg_ver" == "${tag#v}-"* ]] || die 4 "Package version does not match the selected release."
    local relation
    relation="$(version_relation "$installed_rel" "$pkg_ver" "$family")"
    if [[ $DESKTOP_CHECK -eq 1 ]]; then
      if [[ "$relation" == lt ]]; then printf 'APPINSTALL_UPDATE=%s\n' "$tag"; fi
      return 0
    fi
    [[ "$tag" == "$DESKTOP_UPDATE" ]] || die 4 "The latest release changed. Check for updates again."
    [[ "$relation" == lt || "$relation" == eq ]] || die 5 "The selected update cannot be installed over this version."
  fi


  # --- 8. dry-run: show the complete plan, change nothing ----------------
  if [[ $DRY_RUN -eq 1 ]]; then
    printf '[dry-run] would download:  %s\n' "$pkg_url"
    printf '[dry-run] would download:  %s\n' "$sums_url"
    printf '[dry-run] then: verify SHA256SUMS; %s\n' "install with $install_command $(pkg_installed_state_hint "$installed_rel" "$pkg_ver" "$family")"
    if [[ "$family" == arch ]]; then
      audit_optional_backends
      rootless_podman_report
    fi
    maybe_set_defaults
    printf '[dry-run] done — no changes were made.\n'
    return 0
  fi

  # --- 9. install decision -----------------------------------------------
  local already_current=0 native_evidence_staged=0
  if ((installed == 1)); then
    case "$(version_relation "$installed_rel" "$pkg_ver" "$family")" in
      eq)
        info "AppInstall ${pkg_ver} is already installed and is the latest stable. Nothing to install."
        already_current=1
        ;;
      gt)
        info "Installed AppInstall ${installed_rel} appears newer than stable ${pkg_ver}. Not downgrading."
        already_current=1
        ;;
      lt)
        if ask "Upgrade the installed AppInstall (${installed_rel} → ${pkg_ver})? Close any running AppInstall window first." y; then
          info "Upgrading: ${installed_rel} → ${pkg_ver}."
        else
          info "Keeping existing version ${installed_rel}; nothing was changed."
          return 0
        fi
        ;;
      unk)
        # U-F7: an unknown relation means the version-comparison tool is
        # unavailable or the versions are malformed. Refuse to guess an
        # upgrade direction rather than risk a downgrade or a mis-decision.
        die 5 "Cannot compare installed AppInstall ${installed_rel} with stable ${pkg_ver} (version-comparison tool unavailable or versions malformed). Refusing to guess; nothing was changed. Install the distribution's vercmp/dpkg/rpm comparison tooling, or use the portable archive (install-user.sh)."
        ;;
    esac
  else
    # First-time install consent (transparent, one clear confirmation).
    if ! ask "Download and install AppInstall ${pkg_ver} from the verified stable release now? Checksum is verified before anything is installed." y; then
      if [[ $TTY_OK -eq 0 && $ASSUME_YES -eq 0 ]]; then
        die 2 "Noninteractive run without --yes: nothing was installed. Re-run with --yes for unattended installation, or from a terminal to answer prompts."
      fi
      info "Not installing. Nothing was changed."
      return 0
    fi
  fi

  TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/appinstall-install-XXXXXX")"
  info "Downloading the signed release manifest to a private temp directory…"
  download_to "$manifest_url" "${TMP_DIR}/appinstall-release.json" ||
    die 4 "Signed release manifest download failed; nothing was installed."
  download_to "$signature_url" "${TMP_DIR}/appinstall-release.json.asc" ||
    die 4 "Release signature download failed; nothing was installed."
  download_to "$sums_url" "${TMP_DIR}/SHA256SUMS" ||
    die 4 "Checksum manifest download failed; nothing was installed."
  info "Verifying the signed release manifest…"
  local legacy_native=""
  if ((installed == 1 && already_current == 0)); then
    legacy_native="$installed_rel"
  fi
  local next_signature_file=""
  if [[ -n "$next_signature_url" ]]; then
    download_to "$next_signature_url" "${TMP_DIR}/appinstall-release.json.next.asc" ||
      die 4 "Rotation signature download failed; nothing was installed."
    next_signature_file="${TMP_DIR}/appinstall-release.json.next.asc"
  fi
  if ! verify_signed_release "$TMP_DIR" "$pkg_name" "$tag" "$family" "$legacy_native" "$next_signature_file"; then
    bad "Release signature verification FAILED."
    bad "Nothing was installed. Do not disable verification; check your network or proxy,"
    bad "or report this at $PROJECT_URL/issues."
    log_write "signature-failed tag=${tag}"
    exit 3
  fi
  info "Signed release manifest verified."

  if ((already_current == 0)); then
    info "Downloading package to the private temp directory…"
    download_to "$pkg_url"  "${TMP_DIR}/${pkg_name}"   || die 4 "Package download failed; nothing was installed."
    info "Verifying checksum against the signed manifest (sha256sum -c SHA256SUMS)…"
    if ! verify_checksums "$TMP_DIR" "$pkg_name"; then
      bad "Checksum verification FAILED (or manifest mismatch)."
      bad "The downloaded package has been deleted. Nothing was installed."
      bad "Re-run this installer, or investigate your network/proxy if this repeats."
      log_write "verify-failed pkg=${pkg_name}"
      exit 3
    fi
    info "Checksum verified."
    if [[ "$family" == debian ]]; then
      local pkg_path="${TMP_DIR}/${pkg_name}"
      [[ "$(dpkg-deb -f "$pkg_path" Package)" == "$PACKAGE_ID" &&
         "$(dpkg-deb -f "$pkg_path" Homepage)" == "$PROJECT_URL" &&
         "$(dpkg-deb -f "$pkg_path" Version)" == "$pkg_ver" &&
         "$(dpkg-deb -f "$pkg_path" Architecture)" == all ]] ||
        die 3 "Debian package metadata did not match the selected release."
    elif [[ "$family" == fedora ]]; then
      local rpm_metadata=""
      rpm_metadata="$(rpm -qp --qf '%{NAME}|%{VERSION}-%{RELEASE}|%{ARCH}|%{URL}' "${TMP_DIR}/${pkg_name}")" ||
        die 3 "Could not read RPM package metadata."
      [[ "$rpm_metadata" == "$PACKAGE_ID|$pkg_ver|noarch|$PROJECT_URL" ]] ||
        die 3 "RPM metadata does not match the selected release."
    else
      local metadata
      metadata="$(bsdtar -xOf "${TMP_DIR}/${pkg_name}" .PKGINFO)" ||
        die 3 "Could not read Arch package metadata."
      for entry in "pkgname = $PACKAGE_ID" "pkgver = $pkg_ver" "arch = any" "url = $PROJECT_URL"; do
        grep -Fxq -- "$entry" <<<"$metadata" || die 3 "Arch package metadata did not match the selected release."
      done
    fi
    [[ "$(installed_version "$family")" == "$installed_rel" ]] ||
      die 5 "The installed package changed during verification; check again."
    stage_native_evidence "$TMP_DIR" "$pkg_name" ||
      die 6 "Local signed native evidence could not be preserved; nothing was installed."
    native_evidence_staged=1
    if ! bootstrap_native_release "$TMP_DIR" "$legacy_native"; then
      retire_native_evidence "$TMP_DIR" || true
      die 6 "Legacy native trust recovery is required; nothing was installed."
    fi
    if ! install_package_file "${TMP_DIR}/${pkg_name}" "$family"; then
      if [[ "$(installed_version "$family")" == "$installed_rel" &&
            ! -e "${XDG_STATE_HOME:-$HOME/.local/state}/appinstall/.source-update" ]]; then
        retire_native_evidence "$TMP_DIR" || true
      fi
      die 5 "Native package installation failed; review the package manager output."
    fi
    [[ "$(installed_version "$family")" == "$pkg_ver" ]] ||
      die 5 "The installed package identity and version could not be verified."
  fi
  if ! advance_signed_release "$TMP_DIR"; then
    printf '%s\n' 'APPINSTALL_UPDATE_ERROR=recovery-required: The package is installed, but the trust-state floor could not be recorded.' >&2
    die 6 "The package is installed, but the trust-state floor could not be recorded. Re-run the installer to reconcile; the previous floor still blocks older releases."
  fi
  if ((native_evidence_staged == 1)); then
    retire_native_evidence "$TMP_DIR" ||
      native_recovery_required "The trust floor advanced, but local signed evidence could not be cleared."
  fi

  if [[ -n "$DESKTOP_UPDATE" ]]; then
    [[ "$(installed_version "$family")" == "$pkg_ver" ]] || die 5 "The installed package version could not be verified."
    printf 'APPINSTALL_UPDATED=%s\n' "$tag"
    return 0
  fi

  # --- 10. optional backends ------------------------------------------
  if [[ "$family" == arch ]]; then
    audit_optional_backends
    rootless_podman_report
  fi

  # --- 12. desktop integration / file associations ---------------------
  maybe_set_defaults

  # --- 13. summary -----------------------------------------------------
  local current="${installed_rel}"
  if ((already_current == 0)); then
    current="$pkg_ver"
  fi
  info "All done."
  info "AppInstall version active: ${current}"
  info "Launcher: application menu → 'AppInstall'."
  info "Open a supported file (.AppImage, .flatpak, .flatpakref, .flatpakrepo, .deb, .rpm) to preview it."
  info "Executable .AppImage files: some file managers may run them directly instead of opening the preview; right-click → 'Open With → AppInstall' when in doubt."
  info "To undo file-association changes at any time: $STATE_RESTORE_SCRIPT"
  info "To remove AppInstall entirely (records, containers and settings preserved): curl -fsSL https://raw.githubusercontent.com/aboodmohd/-AppInstall/main/install.sh | bash -s -- --uninstall"
  log_write "done"
  return 0
}

# When piped into `bash`, BASH_SOURCE[0] is unset under `set -u`.
# Treat stdin execution like direct file execution, but not like `source`.
if [[ "${BASH_SOURCE[0]:-$0}" == "$0" ]]; then
  parse_flags "$@"
  if [[ $DESKTOP_CHECK -eq 1 || -n "$DESKTOP_UPDATE" ]]; then
    [[ $# -eq 1 && $DESKTOP_CHECK -eq 1 || $# -eq 2 && -n "$DESKTOP_UPDATE" ]] ||
      die 2 "Desktop update modes must be used on their own."
    DRY_RUN=0 ASSUME_YES=0 SET_DEFAULTS=0 NO_DEFAULTS=0 WITH_OPTIONAL=0 NO_OPTIONAL=0
    ALLOW_ARCH_LIKE=0 REMOVE_SOURCE_INSTALL=0 UNINSTALL=0
  fi
  if [[ $SET_DEFAULTS -eq 1 && $NO_DEFAULTS -eq 1 ]]; then
    bad "--set-defaults and --no-defaults are mutually exclusive."
    exit 2
  fi
  if [[ $WITH_OPTIONAL -eq 1 && $NO_OPTIONAL -eq 1 ]]; then
    bad "--with-optional and --no-optional are mutually exclusive."
    exit 2
  fi
  main
fi
