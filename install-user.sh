#!/usr/bin/env bash
set -eu
here=$(cd -- "$(dirname -- "$0")" && pwd)

# Signed fresh-install trust. The production public key is installed by the
# owner after approval; empty means "not configured" and verification refuses.
# There is no environment or configuration bypass.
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

manifest='' signature='' archive='' next_signature=''
while [ $# -gt 0 ]; do
  case $1 in
    --release-manifest) manifest=${2:-}; shift ;;
    --release-signature) signature=${2:-}; shift ;;
    --release-archive) archive=${2:-}; shift ;;
    --release-next-signature) next_signature=${2:-}; shift ;;
    *) printf 'Unknown argument: %s\n' "$1" >&2; exit 2 ;;
  esac
  shift
done
if [ -n "$manifest" ] || [ -n "$signature" ] || [ -n "$archive" ]; then
  if [ -z "$manifest" ] || [ -z "$signature" ] || [ -z "$archive" ]; then
    printf '%s\n' '--release-manifest, --release-signature and --release-archive must be used together.' >&2
    exit 2
  fi
fi

if ! command -v python3 >/dev/null; then
  echo 'Python 3 is required for desktop registration.' >&2
  exit 1
fi
if ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' >/dev/null 2>&1; then
  echo 'Python 3.9 or newer is required for portable registration. Install a supported Python package (for example python311 on openSUSE Leap) and expose it as python3.' >&2
  exit 2
fi
if ! command -v kdialog >/dev/null && ! command -v zenity >/dev/null; then
  echo 'Install zenity (GNOME/Xfce) or kdialog (KDE) using your package manager for graphical dialogs.' >&2
fi
# Portable source installation is intentionally distro-neutral. Never silently
# shadow a system copy installed by pacman, APT/dpkg or DNF/RPM.
installed_by=""
if command -v pacman >/dev/null 2>&1 && pacman -Qq abood-appinstall >/dev/null 2>&1; then
  installed_by="pacman"
elif command -v dpkg-query >/dev/null 2>&1 && \
     dpkg-query -W -f='${Status}' abood-appinstall 2>/dev/null | grep -qx 'install ok installed'; then
  installed_by="dpkg"
elif command -v rpm >/dev/null 2>&1 && rpm -q abood-appinstall >/dev/null 2>&1; then
  installed_by="rpm"
fi

if [ -n "$installed_by" ]; then
  printf 'AppInstall is already installed through %s.\n' "$installed_by" >&2
  printf '%s\n' 'A source installation in ~/.local/bin may shadow /usr/bin/abood-appinstall.' >&2
  printf '%s\n' 'Check with: type -a abood-appinstall. No existing installation will be deleted.' >&2
  if [ ! -t 0 ]; then
    printf '%s\n' 'Refusing an additional user installation without interactive confirmation.' >&2
    exit 2
  fi
  printf 'Continue with an additional user installation? [y/N] ' >&2
  read -r answer || exit 2
  case "$answer" in
    y|Y|yes|YES) ;;
    *) printf '%s\n' 'Installation cancelled.' >&2; exit 2 ;;
  esac
fi

# PySide6 is needed for Discover Apps, but CLI use and the existing KDialog/
# Zenity fallback remain usable without it. Don't silently install dependencies
# or invoke an unfamiliar host package manager.
if ! python3 -c 'import PySide6.QtQml, PySide6.QtQuick' >/dev/null 2>&1; then
  echo 'Discover Apps requires Python PySide6 and Qt Quick from your distribution.' >&2
  echo 'Install those dependencies if you want the full v1.7.0 manager UI.' >&2
fi

if [ -n "$manifest" ]; then
  state_root="${XDG_STATE_HOME:-$HOME/.local/state}/appinstall"
  launcher="$HOME/.local/bin/abood-appinstall"
  existing="" incoming=""
  incoming=$(sed -n 's/^VERSION="\([0-9][0-9.]*\)"$/\1/p' "$here/appinstall" | head -n1) || incoming=""
  if [ -e "$launcher" ] || [ -L "$launcher" ]; then
    existing=$(sed -n 's/^VERSION="\([0-9][0-9.]*\)"$/\1/p' "$launcher" 2>/dev/null | head -n1) || existing=""
  fi
  if [ -n "$existing" ] && [ -e "$state_root/trust-state.json" ]; then
    printf '%s\n' "AppInstall $existing is already installed; use its signed updater to change it." >&2
    exit 2
  fi
  if [ -n "$existing" ] && [ "$existing" != "$incoming" ]; then
    printf '%s\n' "AppInstall $existing exists without a trust floor; automatic bootstrap is refused. Use its signed updater or seek support." >&2
    exit 2
  fi
  if [ -n "$existing" ] && [ ! -e "$state_root/authenticated-install.json" ]; then
    printf '%s\n' "AppInstall $existing exists without a trust floor; automatic bootstrap is refused. Use its signed updater or seek support." >&2
    exit 2
  fi
  # -I keeps the extracted tree off sys.path on every supported Python.
  python3 -I - "$manifest" "$signature" "$archive" "$here" "$state_root" "$RELEASE_FINGERPRINT" "$RELEASE_PUBLIC_KEY" "$next_signature" <<'TRUST'
import hashlib, json, os, re, shutil, stat, subprocess, sys, tarfile, tempfile
from pathlib import Path, PurePosixPath

manifest_path, signature_path, archive_path = (Path(value) for value in sys.argv[1:4])
source, state_root = Path(sys.argv[4]), Path(sys.argv[5])
fingerprint, public_key, next_signature_path = sys.argv[6], sys.argv[7], sys.argv[8]
MAX_MANIFEST, MAX_ARCHIVE = 64 * 1024, 100 * 1024 * 1024
FAMILIES = {'arch', 'debian', 'fedora', 'portable'}

def fail(message):
    print('Fresh install verification failed: ' + message, file=sys.stderr)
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

check(fingerprint and re.fullmatch(r'[0-9A-F]{40}', fingerprint), 'no pinned release key is configured')
check(public_key and 'BEGIN PGP PUBLIC KEY BLOCK' in public_key and 'PRIVATE KEY' not in public_key,
      'no pinned release public key is configured')
for path in (manifest_path, signature_path, archive_path):
    check(path.is_file() and not path.is_symlink(), 'signed install input is missing: ' + path.name)
check(manifest_path.stat().st_size <= MAX_MANIFEST, 'manifest exceeds the size limit')
check(0 < archive_path.stat().st_size <= MAX_ARCHIVE, 'archive size is invalid')
for tool in ('gpg', 'gpgv'):
    check(shutil.which(tool), tool + ' is required to verify releases')
with tempfile.TemporaryDirectory() as folder:
    home = Path(folder)
    home.chmod(0o700)
    env = dict(os.environ, GNUPGHOME=str(home), LC_ALL='C')
    imported = subprocess.run(['gpg', '--batch', '--quiet', '--import'],
                              input=public_key.encode(), env=env, capture_output=True)
    check(imported.returncode == 0, 'the pinned public key could not be loaded')
    listing = subprocess.run(['gpg', '--batch', '--with-colons', '--fingerprint'],
                             env=env, capture_output=True, text=True).stdout
    check(fingerprint in listing, 'the pinned key fingerprint does not match')
    result = subprocess.run(['gpgv', '--status-fd', '1', '--keyring', str(home / 'pubring.kbx'),
                             str(signature_path), str(manifest_path)],
                            env=env, capture_output=True, text=True)
    status = result.stdout
    valid = [line.split()[11] for line in status.splitlines()
             if line.startswith('[GNUPG:] VALIDSIG') and len(line.split()) > 11]
    signers = [line.split()[2] for line in status.splitlines()
               if line.startswith('[GNUPG:] VALIDSIG') and len(line.split()) > 2]
    unusable = [line.split()[2] for line in status.splitlines()
                if line.startswith(('[GNUPG:] EXPKEYSIG', '[GNUPG:] REVKEYSIG'))
                and len(line.split()) > 2]
    check(result.returncode == 0 and valid == [fingerprint]
          and not any(fingerprint.endswith(item) for item in unusable for fingerprint in signers)
          and 'KEYEXPIRED' not in status and 'KEYREVOKED' not in status,
          'signature is missing, invalid, expired, revoked or from another key')
raw = manifest_path.read_bytes()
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
      and re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', manifest['release']), 'invalid release version')
check(manifest['tag'] == 'v' + manifest['release'], 'manifest tag does not match its release')
check(type(manifest['sequence']) is int and 1 <= manifest['sequence'] <= 10**9,
      'invalid release sequence')
check(isinstance(manifest['published_at'], str)
      and re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z',
                       manifest['published_at']), 'invalid publication time')
check(isinstance(manifest['source_commit'], str)
      and re.fullmatch(r'[0-9a-f]{40}', manifest['source_commit']), 'invalid source commit')
check(manifest['next_key'] is None or (isinstance(manifest['next_key'], str)
      and len(manifest['next_key']) <= 32768 and 'PRIVATE KEY' not in manifest['next_key']),
      'invalid next key')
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
portable = next(item for item in artifacts if item['family'] == 'portable')
check(portable['name'] == archive_path.name, 'archive name does not match the signed manifest')
check(portable['size'] == archive_path.stat().st_size, 'archive size does not match the signed manifest')
digest = hashlib.sha256()
with archive_path.open('rb') as stream:
    for chunk in iter(lambda: stream.read(1024 * 1024), b''):
        digest.update(chunk)
check(digest.hexdigest() == portable['sha256'], 'archive SHA-256 does not match the signed manifest')
match = re.search(rb'(?m)^VERSION="([0-9]+\.[0-9]+\.[0-9]+)"$', (source / 'appinstall').read_bytes())
check(match and match[1].decode() == manifest['release'],
      'release identity does not match this AppInstall version')
# The installed tree must be exactly the signed archive, not merely
# accompanied by one.
total = 0
members = set()
with tarfile.open(archive_path, mode='r:gz') as bundle:
    for item in bundle:
        relative = PurePosixPath(item.name)
        check(relative.parts and not relative.is_absolute()
              and '..' not in relative.parts
              and relative.parts[0] == 'appinstall-' + manifest['release'],
              'archive contains an unsafe path')
        if item.isdir():
            continue
        check(item.isfile() and item.size >= 0, 'archive contains a non-regular entry')
        total += item.size
        check(total <= MAX_ARCHIVE, 'archive expands beyond the size limit')
        target = source.joinpath(*relative.parts[1:])
        check(target.is_file() and not target.is_symlink(),
              'installed tree is missing a signed file: ' + str(target))
        member = bundle.extractfile(item)
        check(member is not None
              and hashlib.sha256(member.read()).hexdigest()
              == hashlib.sha256(target.read_bytes()).hexdigest(),
              'installed tree differs from the signed archive: ' + str(target))
        members.add(PurePosixPath(*relative.parts[1:]).as_posix())
supplied = {Path(value).resolve() for value in
            (manifest_path, signature_path, next_signature_path) if value}
for path in source.rglob('*'):
    if path.is_dir() or '__pycache__' in path.parts or path.resolve() in supplied:
        continue
    check(not path.is_symlink()
          and path.relative_to(source).as_posix() in members,
          'installed tree contains an unsigned file: ' + str(path))
authorized_fingerprint = authorized_public_key = None
if manifest['next_key'] is not None:
    check(next_signature_path, 'key rotation requires a second signature')
    next_signature = Path(next_signature_path)
    check(next_signature.is_file() and not next_signature.is_symlink(),
          'rotation signature is missing')
    with tempfile.TemporaryDirectory() as folder:
        home = Path(folder)
        home.chmod(0o700)
        env = dict(os.environ, GNUPGHOME=str(home), LC_ALL='C')
        imported = subprocess.run(['gpg', '--batch', '--quiet', '--import'],
                                  input=manifest['next_key'].encode(), env=env,
                                  capture_output=True)
        check(imported.returncode == 0, 'rotation key could not be loaded')
        listing = subprocess.run(['gpg', '--batch', '--with-colons', '--fingerprint'],
                                 env=env, capture_output=True, text=True).stdout
        primary, current_is_primary = [], False
        for line in listing.splitlines():
            if line.startswith('pub:'):
                current_is_primary = True
            elif line.startswith('sub:'):
                current_is_primary = False
            elif line.startswith('fpr:') and current_is_primary:
                primary.append(line.split(':')[9])
        check(len(primary) == 1 and re.fullmatch(r'[0-9A-F]{40}', primary[0]),
              'rotation key must contain exactly one primary fingerprint')
        next_result = subprocess.run(
            ['gpgv', '--status-fd', '1', '--keyring', str(home / 'pubring.kbx'),
             str(next_signature), str(manifest_path)],
            env=env, capture_output=True, text=True)
    authorized_fingerprint, authorized_public_key = primary[0], manifest['next_key']
    next_status = next_result.stdout
    next_valid = [line.split()[11] for line in next_status.splitlines()
                  if line.startswith('[GNUPG:] VALIDSIG') and len(line.split()) > 11]
    check(next_result.returncode == 0 and next_valid == [authorized_fingerprint]
          and 'EXPKEYSIG' not in next_status and 'REVKEYSIG' not in next_status
          and 'KEYEXPIRED' not in next_status and 'KEYREVOKED' not in next_status,
          'rotation signature is invalid or from another key')
elif next_signature_path:
    fail('a rotation signature was supplied for a manifest without next_key')
canonical = json.dumps(manifest, sort_keys=True, separators=(',', ':')).encode()
evidence = {
    'schema': 1, 'authenticated': True,
    'sequence': manifest['sequence'],
    'manifest_sha256': hashlib.sha256(canonical).hexdigest(),
    'release': manifest['release'], 'tag': manifest['tag'],
    'source_commit': manifest['source_commit'],
    'archive': {'name': portable['name'], 'size': portable['size'], 'sha256': portable['sha256']},
    'authorized_fingerprint': authorized_fingerprint,
    'authorized_public_key': authorized_public_key,
}
state_root.mkdir(parents=True, exist_ok=True, mode=0o700)
target = state_root / 'authenticated-install.json'
if os.path.lexists(target):
    current = json.loads(target.read_text(encoding='utf-8'))
    check(current == evidence, 'different authenticated install evidence already exists')
else:
    fd, temporary = tempfile.mkstemp(prefix='.authenticated-install-', dir=state_root)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(evidence, stream, sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    directory = os.open(state_root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)
print('Authenticated install evidence recorded: v' + evidence['release'] +
      ' sequence ' + str(evidence['sequence']))
TRUST
fi

exec python3 "$here/integration.py"
