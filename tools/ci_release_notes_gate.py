#!/usr/bin/env python3
"""CI gate: release documentation must match the candidate and stable versions."""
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

    section, _, history = notes.partition('## Previous release notes')
    stable = re.search(
        r'^Unreleased development candidate\. The current published stable release is v(\d+\.\d+\.\d+)\.$',
        section, re.MULTILINE)
    published = re.search(
        r'^# AppInstall v(\d+\.\d+\.\d+) — .* \(published stable release\)$',
        history, re.MULTILINE)
    if (not stable or not published or stable.group(1) != published.group(1)
            or tuple(map(int, stable.group(1).split('.'))) >= tuple(map(int, current.split('.')))):
        print('Current candidate and latest published stable release are inconsistent.', file=sys.stderr)
        return 2

    print(f'Release metadata consistent: {current} candidate, {stable.group(1)} stable.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
