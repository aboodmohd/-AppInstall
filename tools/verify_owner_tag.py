#!/usr/bin/env python3
"""Verify that a signed Git tag was made by the authorized AppInstall key.

A valid signature from any key is not enough: the signing key's primary
fingerprint must equal the authorized replacement key recorded in trust
state, or the pinned release fingerprint when no replacement exists.
The expected public key is imported into a temporary keyring, so a fresh
machine does not need the owner key in its own GPG home.
"""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

# Directly executable from the repo root (no PYTHONPATH required): the
# release-verification modules live at the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import release_manifest


def tag_signer(tag, repository='.', keyring=None):
    """Return (signing key fingerprint, primary key fingerprint) for a tag."""
    environment = dict(os.environ)
    if keyring is not None:
        environment['GNUPGHOME'] = str(keyring)
    result = subprocess.run(['git', '-C', str(repository), 'verify-tag', '--raw', tag],
                            capture_output=True, text=True, env=environment)
    if result.returncode:
        raise ValueError('Git tag ' + tag + ' does not have a valid signature: ' +
                         (result.stderr or result.stdout).strip()[-800:])
    for line in result.stderr.splitlines():
        parts = line.split()
        if 'VALIDSIG' in parts:
            fields = parts[parts.index('VALIDSIG') + 1:]
            if len(fields) >= 10:
                return fields[0], fields[9]
    raise ValueError('Git tag signature has no VALIDSIG status.')


def expected_keys(explicit_fingerprint=None, explicit_public_key=None):
    """Return (fingerprint, public key), failing closed if trust state is unreadable."""
    fingerprint = explicit_fingerprint or ''
    public_key = explicit_public_key or ''
    state_path = release_manifest.trust_state_path()
    era_path = release_manifest.security_era_path()
    try:
        state = release_manifest.read_trust_state()
    except (OSError, release_manifest.TrustStateError) as error:
        if state_path.exists() or state_path.is_symlink() or era_path.exists() or era_path.is_symlink():
            raise ValueError(
                'Trust state exists but is unreadable; refusing to fall back to a '
                'possibly retired key: ' + str(error)) from error
        state = {}
    fingerprint = fingerprint or state.get('authorized_fingerprint') or release_manifest.KEY_FINGERPRINT
    public_key = public_key or state.get('authorized_public_key') or release_manifest.PUBLIC_KEY
    return fingerprint, public_key


def verify_owner_tag(tag, repository='.', fingerprint=None, public_key=None):
    expected, key = expected_keys(fingerprint, public_key)
    if not expected:
        raise ValueError('No owner release fingerprint is configured; refusing any signer.')
    if not key:
        raise ValueError('No owner public key is configured; cannot verify the tag signer.')
    with tempfile.TemporaryDirectory(prefix='appinstall-tag-') as folder:
        home = Path(folder)
        home.chmod(0o700)
        imported = subprocess.run(['gpg', '--batch', '--quiet', '--import'],
                                  input=key.encode(), capture_output=True,
                                  env=dict(os.environ, GNUPGHOME=str(home)))
        if imported.returncode:
            raise ValueError('The owner public key could not be imported for tag verification.')
        _, primary = tag_signer(tag, repository, keyring=home)
    if primary != expected:
        raise ValueError('Tag ' + tag + ' was signed by ' + primary +
                         ', not the authorized owner key ' + expected + '.')
    return primary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--tag', required=True)
    parser.add_argument('--repository', default='.')
    parser.add_argument('--fingerprint')
    parser.add_argument('--public-key-file')
    options = parser.parse_args(argv)
    public_key = (Path(options.public_key_file).read_text()
                  if options.public_key_file else None)
    try:
        primary = verify_owner_tag(options.tag, options.repository,
                                   options.fingerprint, public_key)
    except (ValueError, OSError) as error:
        print('Owner tag verification failed: ' + str(error), file=sys.stderr)
        return 1
    print('Owner tag verified: ' + options.tag + ' by ' + primary)
    return 0


if __name__ == '__main__':
    sys.exit(main())
