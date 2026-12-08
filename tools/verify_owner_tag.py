#!/usr/bin/env python3
"""Verify that a signed Git tag was made by the authorized AppInstall key.

A valid signature from any key is not enough: the signing key's primary
fingerprint must equal the authorized replacement key recorded in trust
state, or the pinned release fingerprint when no replacement exists.
"""
import argparse
import os
from pathlib import Path
import subprocess
import sys

import release_manifest


def tag_signer(tag, repository='.'):
    """Return (signing key fingerprint, primary key fingerprint) for a tag."""
    result = subprocess.run(['git', '-C', str(repository), 'verify-tag', '--raw', tag],
                            capture_output=True, text=True)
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


def expected_fingerprint(explicit=None):
    if explicit:
        return explicit
    try:
        state = release_manifest.read_trust_state()
    except (OSError, release_manifest.TrustStateError):
        state = {}
    if state.get('authorized_fingerprint'):
        return state['authorized_fingerprint']
    return release_manifest.KEY_FINGERPRINT


def verify_owner_tag(tag, repository='.', fingerprint=None):
    expected = expected_fingerprint(fingerprint)
    if not expected:
        raise ValueError('No owner release fingerprint is configured; refusing any signer.')
    _, primary = tag_signer(tag, repository)
    if primary != expected:
        raise ValueError('Tag ' + tag + ' was signed by ' + primary +
                         ', not the authorized owner key ' + expected + '.')
    return primary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--tag', required=True)
    parser.add_argument('--repository', default='.')
    parser.add_argument('--fingerprint')
    options = parser.parse_args(argv)
    try:
        primary = verify_owner_tag(options.tag, options.repository, options.fingerprint)
    except (ValueError, OSError) as error:
        print('Owner tag verification failed: ' + str(error), file=sys.stderr)
        return 1
    print('Owner tag verified: ' + options.tag + ' by ' + primary)
    return 0


if __name__ == '__main__':
    sys.exit(main())
