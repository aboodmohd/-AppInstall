#!/usr/bin/env python3
"""Generate disposable signed release fixtures for CI and tests.

Creates an isolated GPG home, a throwaway signing key, a genuine detached
signature over a release manifest and a matching SHA256SUMS. Nothing is ever
written to the user's keyring, and a test-only trust anchor can only be
substituted into an explicit temporary copy of an installer.

Example:
  tools/signed_release_fixture.py --output /tmp/fx --version 1.10.4 \
      --artifact arch=/tmp/fx/pkg.tar.zst --substitute-installer /tmp/fx/install.sh
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

MARKER = 'TEST-ONLY signed release fixture: never a production trust anchor\n'
PRODUCT = 'abood-appinstall'
REPOSITORY = 'https://github.com/aboodmohd/-AppInstall'
NAMES = {
    'arch': 'abood-appinstall-{v}-1-any.pkg.tar.zst',
    'debian': 'abood-appinstall_{v}-1_all.deb',
    'fedora': 'abood-appinstall-{v}-1.noarch.rpm',
    'portable': 'appinstall-{v}-portable.tar.gz',
}


def _gpg(home, *args, check=True, data=None, extra_env=None):
    env = dict(os.environ, GNUPGHOME=str(home), LC_ALL='C')
    env.update(extra_env or {})
    result = subprocess.run(['gpg', '--batch', '--yes', *args], env=env,
                            input=data, capture_output=True, timeout=120)
    if check and result.returncode:
        raise RuntimeError('gpg failed: ' + result.stderr.decode(errors='replace')[-800:])
    return result


def generate_key(home, identity='AppInstall CI Fixture <ci@example.invalid>'):
    """Create a disposable Ed25519 signing key; return (fingerprint, public key)."""
    home = Path(home)
    home.mkdir(parents=True, exist_ok=True)
    home.chmod(0o700)
    _gpg(home, '--passphrase', '', '--quick-generate-key', identity, 'ed25519', 'sign', '0')
    listing = _gpg(home, '--with-colons', '--list-secret-keys', identity).stdout.decode()
    fingerprints = [line.split(':')[9] for line in listing.splitlines() if line.startswith('fpr')]
    if not fingerprints:
        raise RuntimeError('Generated key has no fingerprint.')
    fingerprint = fingerprints[0]
    public = _gpg(home, '--armor', '--export', fingerprint).stdout.decode()
    if 'PRIVATE KEY BLOCK' in public or 'BEGIN PGP PUBLIC KEY BLOCK' not in public:
        raise RuntimeError('Exported key is not a public key block.')
    return fingerprint, public


def manifest_for(version, artifacts, sequence=100):
    """Build a valid manifest from family -> artifact path."""
    if set(artifacts) != set(NAMES):
        raise ValueError('Exactly four artifact families are required.')
    entries = []
    for family in NAMES:
        path = Path(artifacts[family])
        if not path.is_file():
            raise ValueError('Missing artifact: ' + str(path))
        if path.name != NAMES[family].format(v=version):
            raise ValueError(f'{family} artifact name does not match version {version}: {path.name}')
        entries.append({'family': family, 'name': path.name, 'size': path.stat().st_size,
                        'sha256': hashlib.sha256(path.read_bytes()).hexdigest()})
    return {
        'schema': 1, 'product': PRODUCT, 'repository': REPOSITORY,
        'release': version, 'tag': 'v' + version, 'channel': 'stable',
        'sequence': sequence, 'published_at': '2026-12-08T00:00:00Z',
        'source_commit': '0' * 40, 'next_key': None, 'artifacts': entries,
    }


def sha256sums(manifest):
    return ''.join(f"{item['sha256']}  {item['name']}\n" for item in manifest['artifacts'])


def substitute_installer(source, destination, fingerprint, public_key):
    """Write a temp copy with a test anchor. The original is never modified."""
    source, destination = Path(source), Path(destination)
    if source.resolve() == destination.resolve():
        raise ValueError('Refusing to substitute the trust anchor in place.')
    text = source.read_text()
    if 'PRIVATE KEY BLOCK' in public_key:
        raise ValueError('Refusing to embed a private key.')
    anchor = re.compile(
        r"(RELEASE_FINGERPRINT|KEY_FINGERPRINT)\s*=\s*[^\n]*"
        r"|(RELEASE_PUBLIC_KEY)\s*=\s*'[^']*'"
        r"|(PUBLIC_KEY)\s*=\s*\"\"\".*?\"\"\"", re.DOTALL)
    matches = anchor.findall(text)
    if len(matches) != 2:
        raise ValueError('Installer has no replaceable trust anchor pair.')
    text, fingerprint_count = re.subn(
        r"(RELEASE_FINGERPRINT|KEY_FINGERPRINT)\s*=\s*[^\n]*",
        lambda match: match.group(1) + "='" + fingerprint + "'", text, count=1)
    if fingerprint_count != 1:
        raise ValueError('Could not substitute the fingerprint anchor.')
    if "RELEASE_PUBLIC_KEY" in text:
        text = re.sub(r"RELEASE_PUBLIC_KEY\s*=\s*'[^']*'",
                      lambda _: "RELEASE_PUBLIC_KEY='" + public_key + "'", text, count=1)
    else:
        text = re.sub(r'PUBLIC_KEY\s*=\s*\"\"\".*?\"\"\"',
                      lambda _: 'PUBLIC_KEY = """' + public_key + '"""', text, count=1,
                      flags=re.DOTALL)
    if fingerprint not in text or public_key not in text:
        raise ValueError('Trust anchor substitution did not apply.')
    destination.write_text(text)
    return destination


def create_fixture(directory, version, artifacts, sequence=100, installer=None):
    """Create key, manifest, signature and SHA256SUMS in ``directory``."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    if any(directory.iterdir()) and not (directory / 'TEST-ONLY').is_file():
        raise ValueError('Refusing to write a fixture into a non-fixture directory: ' + str(directory))
    (directory / 'TEST-ONLY').write_text(MARKER)
    home = directory / 'gnupg'
    fingerprint, public = generate_key(home)
    manifest = manifest_for(version, artifacts, sequence)
    manifest_path = directory / 'appinstall-release.json'
    manifest_path.write_text(json.dumps(manifest, sort_keys=True))
    signature = directory / 'appinstall-release.json.asc'
    _gpg(home, '--armor', '--local-user', fingerprint, '--detach-sign',
         '--output', str(signature), str(manifest_path))
    sums = directory / 'SHA256SUMS'
    sums.write_text(sha256sums(manifest))
    result = {'directory': str(directory), 'fingerprint': fingerprint,
              'public_key': public, 'manifest': str(manifest_path),
              'signature': str(signature), 'sums': str(sums), 'gnupg': str(home)}
    if installer:
        result['installer'] = str(substitute_installer(
            installer, directory / 'install-trust-test.sh', fingerprint, public))
    for path in directory.rglob('*'):
        if path.is_file() and 'PRIVATE KEY BLOCK' in path.read_bytes().decode(errors='ignore'):
            raise RuntimeError('A private key reached the fixture output: ' + str(path))
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--output', required=True)
    parser.add_argument('--version', required=True)
    parser.add_argument('--artifact', action='append', default=[], metavar='FAMILY=PATH')
    parser.add_argument('--sequence', type=int, default=100)
    parser.add_argument('--substitute-installer')
    parser.add_argument('--json', action='store_true')
    options = parser.parse_args(argv)
    artifacts = {}
    for item in options.artifact:
        family, _, path = item.partition('=')
        if family not in NAMES or not path:
            parser.error('--artifact must be FAMILY=PATH for ' + ', '.join(NAMES))
        artifacts[family] = path
    result = create_fixture(options.output, options.version, artifacts,
                            options.sequence, options.substitute_installer)
    if options.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        print('Signed test fixture: ' + result['directory'])
        print('Fingerprint: ' + result['fingerprint'])


if __name__ == '__main__':
    main()
