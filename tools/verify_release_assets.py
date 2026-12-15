#!/usr/bin/env python3
"""Verify downloaded release assets against the authenticated manifest.

The manifest signature is checked first; only then are artifact names, sizes
and SHA-256 hashes compared with the files actually present.
"""
import argparse
import hashlib
from pathlib import Path
import sys

# Directly executable from the repo root (no PYTHONPATH required): the
# release-verification modules live at the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import release_manifest


def sha256(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def authorized_keys():
    """Trust-state replacement key, if one has been recorded."""
    try:
        state = release_manifest.read_trust_state()
    except (OSError, release_manifest.TrustStateError) as error:
        path = release_manifest.trust_state_path()
        if path.exists() or path.is_symlink() or release_manifest.security_era_path().exists():
            raise release_manifest.ManifestError(
                'Trust state is unreadable; refusing to fall back to a retired key: ' + str(error))
        return None, None
    return state.get('authorized_public_key'), state.get('authorized_fingerprint')


def verify_assets(directory, manifest_path, signature_path, tag=None, source_commit=None):
    directory = Path(directory)
    authorized_public_key, authorized_fingerprint = authorized_keys()
    authenticated = release_manifest.verify_manifest(
        manifest_path, signature_path,
        sums_path=directory / 'SHA256SUMS', tag=tag,
        authorized_public_key=authorized_public_key,
        authorized_fingerprint=authorized_fingerprint)
    if source_commit is not None and authenticated['source_commit'] != source_commit:
        raise release_manifest.ManifestError(
            'Manifest is not bound to the approved source commit.')
    checked = []
    for item in authenticated['artifacts']:
        path = directory / item['name']
        if path.is_symlink() or not path.is_file():
            raise release_manifest.ManifestError('Release asset is missing: ' + item['name'])
        if path.stat().st_size != item['size']:
            raise release_manifest.ManifestError('Release asset size mismatch: ' + item['name'])
        if sha256(path) != item['sha256']:
            raise release_manifest.ManifestError('Release asset hash mismatch: ' + item['name'])
        checked.append(item['name'])
    allowed = set(checked) | {'SHA256SUMS', Path(manifest_path).name,
                              Path(signature_path).name,
                              'appinstall-release.json.next.asc'}
    unexpected = sorted(path.name for path in directory.iterdir() if path.name not in allowed)
    if unexpected:
        raise release_manifest.ManifestError(
            'Unexpected files in the release directory: ' + ', '.join(unexpected))
    return checked


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--directory', required=True)
    parser.add_argument('--manifest', required=True)
    parser.add_argument('--signature', required=True)
    parser.add_argument('--tag')
    parser.add_argument('--source-commit')
    options = parser.parse_args(argv)
    try:
        checked = verify_assets(options.directory, options.manifest,
                                options.signature, options.tag,
                                source_commit=options.source_commit)
    except (release_manifest.ManifestError, OSError) as error:
        print('Release asset verification failed: ' + str(error), file=sys.stderr)
        return 1
    print('Release assets verified: ' + ', '.join(checked))
    return 0


if __name__ == '__main__':
    sys.exit(main())
