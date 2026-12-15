#!/usr/bin/env python3
"""Genuine Arch package lifecycle in a disposable Arch container (M6).

Builds real .pkg.tar.zst fixtures with bsdtar, installs v1 through the
unified engine (pacman -U), runs the installed binary, updates to v2
through the engine again, then removes with pacman -R and verifies absence.
Runs only in disposable CI containers as root; never on the owner device.
"""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import install_engine as engine


def build_package(directory, version):
    stage = directory / f'pkg-{version}'
    (stage / 'usr/bin').mkdir(parents=True)
    binary = stage / 'usr/bin/demoapp'
    binary.write_text(f'#!/bin/sh\necho demoapp-{version}\n')
    binary.chmod(0o755)
    # Current makepkg .PKGINFO dialect: full version in pkgver, `size`
    # (not installsize), epoch/builddate/packager lines pacman accepts.
    (stage / '.PKGINFO').write_text(
        'pkgname = demoapp\n'
        'pkgbase = demoapp\n'
        f'pkgver = {version}-1\n'
        'pkgdesc = Demo Arch package\n'
        'url = https://example.invalid/demoapp\n'
        'builddate = 0\n'
        'packager = AppInstall CI\n'
        'size = 1024\n'
        f'arch = {os.uname().machine}\n')
    archive = directory / f'demoapp-{version}-1-{os.uname().machine}.pkg.tar.zst'
    # bsdtar creates the zstd-compressed package exactly like makepkg does.
    # Explicit member names (no leading ./): pacman requires .PKGINFO at the
    # archive root under its exact name, like a makepkg-produced package.
    result = subprocess.run(['bsdtar', '-a', '-cf', str(archive), '-C', str(stage),
                             '.PKGINFO', 'usr/bin', 'usr/bin/demoapp'],
                            capture_output=True, text=True)
    if result.returncode:
        raise SystemExit(f'bsdtar failed: {result.stderr}')
    return archive


def run(argv):
    result = subprocess.run(argv, capture_output=True, text=True)
    if result.returncode:
        raise SystemExit(f'{" ".join(argv)} failed:\n{result.stdout}\n{result.stderr}')
    return result.stdout.strip()


def main():
    if os.geteuid() != 0:
        raise SystemExit('ci_arch_package.py must run as root inside a disposable container')
    for tool in ('pacman', 'bsdtar'):
        if not shutil.which(tool):
            raise SystemExit(f'{tool} is required (disposable Arch container only)')
    with tempfile.TemporaryDirectory(prefix='arch-ci-') as tmp:
        work = Path(tmp)
        first = build_package(work, '1.0')
        outcome = engine.install_file(first, confirmer=lambda planned: True)
        assert outcome['version'] == '1.0-1', outcome
        output = run(['/usr/bin/demoapp'])
        assert output == 'demoapp-1.0', output
        print('PASS install v1: demoapp-1.0 runs')

        second = build_package(work, '1.1')
        outcome = engine.install_file(second, confirmer=lambda planned: True)
        assert outcome['version'] == '1.1-1', outcome
        output = run(['/usr/bin/demoapp'])
        assert output == 'demoapp-1.1', output
        print('PASS update v1.1: demoapp-1.1 runs')

        run(['pacman', '-R', '--noconfirm', 'demoapp'])
        probe = subprocess.run(['pacman', '-Q', 'demoapp'], capture_output=True)
        assert probe.returncode != 0
        assert not Path('/usr/bin/demoapp').exists()
        print('PASS remove: demoapp gone from pacman database and filesystem')
    print('PASS: Arch package lifecycle (install/update/remove) genuine in disposable container')


if __name__ == '__main__':
    main()
