#!/usr/bin/env python3
"""Pin the owner release public key consistently in every verifier.

The owner supplies only the armored public key and its verified 40-hex
fingerprint. This tool validates that the key contains exactly that primary
fingerprint and writes the same values to release_manifest.py, install.sh and
install-user.sh. --check verifies consistency without writing.
"""
import argparse
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

TARGETS = (
    ('release_manifest.py', "KEY_FINGERPRINT = ''", "PUBLIC_KEY = ''"),
    ('install.sh', "RELEASE_FINGERPRINT=''", "RELEASE_PUBLIC_KEY=''"),
    ('install-user.sh', "RELEASE_FINGERPRINT=''", "RELEASE_PUBLIC_KEY=''"),
)
FINGERPRINT = re.compile(r'[0-9A-F]{40}')


def primary_fingerprint(public_key):
    if (not isinstance(public_key, str) or not public_key
            or 'BEGIN PGP PUBLIC KEY BLOCK' not in public_key or 'PRIVATE KEY' in public_key):
        raise ValueError('The supplied file is not an armored public key.')
    with tempfile.TemporaryDirectory(prefix='appinstall-pin-') as folder:
        home = Path(folder)
        home.chmod(0o700)
        env = dict(os.environ, GNUPGHOME=str(home), LC_ALL='C')
        imported = subprocess.run(['gpg', '--batch', '--quiet', '--import'],
                                  input=public_key.encode(), env=env, capture_output=True)
        if imported.returncode:
            raise ValueError('The public key could not be imported.')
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
    if len(primary) != 1:
        raise ValueError('The public key must contain exactly one primary key.')
    return primary[0]


def expected_values(public_key, fingerprint):
    shell_key = "'" + public_key.replace("'", "'\\''") + "'"
    return {
        'release_manifest.py': (
            f"KEY_FINGERPRINT = '{fingerprint}'",
            'PUBLIC_KEY = """' + public_key.replace('\\', '\\\\') + '"""'),
        'install.sh': (f"RELEASE_FINGERPRINT='{fingerprint}'",
                       'RELEASE_PUBLIC_KEY=' + shell_key),
        'install-user.sh': (f"RELEASE_FINGERPRINT='{fingerprint}'",
                            'RELEASE_PUBLIC_KEY=' + shell_key),
    }


def pin(root, public_key, fingerprint):
    actual = primary_fingerprint(public_key)
    if actual != fingerprint:
        raise ValueError(f'The public key primary fingerprint is {actual}, not {fingerprint}.')
    values = expected_values(public_key, fingerprint)
    root = Path(root)
    originals = {}
    for name, fingerprint_line, key_line in TARGETS:
        path = root / name
        text = path.read_text(encoding='utf-8')
        if fingerprint_line not in text or key_line not in text:
            raise ValueError('Refusing a partial pin: ' + name + ' has no empty trust anchor.')
        originals[path] = text
    for name, _, _ in TARGETS:
        path = root / name
        new_fingerprint, new_key = values[name]
        old_fingerprint, old_key = next((a, b) for n, a, b in TARGETS if n == name)
        path.write_text(originals[path].replace(old_fingerprint, new_fingerprint, 1)
                        .replace(old_key, new_key, 1), encoding='utf-8')
    return originals


def check(root, public_key, fingerprint):
    if primary_fingerprint(public_key) != fingerprint:
        raise ValueError('The supplied fingerprint does not match the public key.')
    values = expected_values(public_key, fingerprint)
    root = Path(root)
    for name, _, _ in TARGETS:
        text = (root / name).read_text(encoding='utf-8')
        if values[name][0] not in text or values[name][1] not in text:
            raise ValueError('Pinned value mismatch in ' + name + '.')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--public-key', required=True)
    parser.add_argument('--fingerprint', required=True)
    parser.add_argument('--root', default=str(Path(__file__).resolve().parents[1]))
    parser.add_argument('--check', action='store_true')
    options = parser.parse_args(argv)
    public_key = Path(options.public_key).read_text(encoding='utf-8')
    try:
        if not FINGERPRINT.fullmatch(options.fingerprint):
            raise ValueError('The fingerprint must be 40 uppercase hexadecimal characters.')
        if options.check:
            check(options.root, public_key, options.fingerprint)
            print('Release key pins are consistent.')
        else:
            pin(options.root, public_key, options.fingerprint)
            print('Release key pinned in all three verifiers.')
    except (ValueError, OSError) as error:
        print('Release key pinning failed: ' + str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
