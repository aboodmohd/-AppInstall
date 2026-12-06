#!/usr/bin/env python3
"""CI gate: release documentation must not describe a published release as unpublished."""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(name):
    return (ROOT / name).read_text(encoding='utf-8')


def main():
    appinstall = read('appinstall')
    pkgbuild = read('PKGBUILD')
    installer = read('install.sh')
    notes = read('RELEASE_NOTES.md')

    version = re.search(r'^VERSION="([^"]+)"', appinstall, re.MULTILINE)
    pkgver = re.search(r'^pkgver=([^\s]+)', pkgbuild, re.MULTILINE)
    installer_version = re.search(r'^INSTALLER_VERSION="([^"]+)"', installer, re.MULTILINE)
    heading = re.search(r'^# AppInstall (v[0-9]+\.[0-9]+\.[0-9]+) —', notes, re.MULTILINE)

    if not all((version, pkgver, installer_version, heading)):
        print('Release metadata is incomplete: VERSION, pkgver, INSTALLER_VERSION and RELEASE_NOTES.md are all required.', file=sys.stderr)
        return 2

    current = version.group(1)
    note_version = heading.group(1).lstrip('v')
    values = {
        'PKGBUILD pkgver': pkgver.group(1),
        'install.sh INSTALLER_VERSION': installer_version.group(1),
        'RELEASE_NOTES heading': note_version,
    }
    failures = [f'{name}={value}' for name, value in values.items() if value != current]
    if failures:
        print('Version mismatch for ' + ', '.join(failures) + f'; appinstall VERSION={current}.', file=sys.stderr)
        return 2

    section = notes.split('## Previous release notes', 1)[0]
    lowered = section.lower()
    if 'unpublished development candidate' in lowered:
        print('Release notes call the current release an unpublished candidate.', file=sys.stderr)
        return 2
    if 'release candidate)' in lowered:
        print('Release notes call the current release a candidate.', file=sys.stderr)
        return 2
    if '(published stable release)' not in section:
        print('Release notes must mark the current release as a published stable release.', file=sys.stderr)
        return 2

    print(f'Release metadata consistent: {current} published.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
