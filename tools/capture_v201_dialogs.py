#!/usr/bin/env python3
"""Capture before/after evidence for every existing AppInstall install dialog.

Renders offscreen (QT_QPA_PLATFORM=offscreen) in an isolated HOME/XDG tree:
light and dark variants of the package review (confirm.py), the container
workflow preview (container_ui.py), the URL installer (url_dialog.py) and
the success/failure result windows (result_ui.py). Nothing touches the
host installation; fixtures are built inside the evidence directory.

Usage: tools/capture_v201_dialogs.py [output-dir]   (default: evidence/v201-before)
"""
import base64
import io
import json
import os
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

VALID_PNG = base64.b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAIAAACQkWg2AAAAFklEQVR42mPQnXmGJMQwqmFUw/DVAAAYGZIQKxM24wAAAABJRU5ErkJggg==')


def run(cmd, env=None, timeout=180):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                          env=env)


def build_appimage(directory):
    appdir = directory / 'Probe.AppDir'
    appdir.mkdir(parents=True, exist_ok=True)
    (appdir / 'probe.desktop').write_text(
        '[Desktop Entry]\nType=Application\nName=Owner Probe App\nExec=AppRun\n'
        'Icon=probe\nCategories=Utility;\nComment=Before-redesign capture fixture\n')
    (appdir / 'probe.png').write_bytes(VALID_PNG)
    runner = appdir / 'AppRun'
    runner.write_text('#!/bin/sh\nexit 0\n')
    runner.chmod(0o755)
    squashfs = directory / 'probe.squashfs'
    subprocess.run(['mksquashfs', str(appdir), str(squashfs), '-no-progress',
                    '-all-time', '0', '-mkfs-time', '0'],
                   capture_output=True, check=True, timeout=120)
    image = directory / 'probe.AppImage'
    with image.open('wb') as out:
        out.write(b'\x7fELF\x02\x01\x01\x00AI\x02' + b'\x00' * 504)
        out.write(squashfs.read_bytes())
    image.chmod(0o755)
    return image


def _ar_member(name, data):
    # ar header: name(16) mtime(12) uid(6) gid(6) mode(8 octal) size(10) magic(2)
    header = ((name + '/').ljust(16) + '0'.ljust(12) + '0'.ljust(6)
              + '0'.ljust(6) + '100644'.ljust(8) + str(len(data)).rjust(10) + '`\n')
    return header.encode() + data + (b'\n' if len(data) % 2 else b'')


def build_deb(directory):
    control = (b'Package: owner-probe\nVersion: 1.0\nArchitecture: all\n'
               b'Maintainer: Owner <owner@localhost>\nDescription: Before-redesign capture fixture\n')
    control_tar = io.BytesIO()
    with tarfile.open(fileobj=control_tar, mode='w:gz') as bundle:
        info = tarfile.TarInfo('./control')
        info.size = len(control)
        bundle.addfile(info, io.BytesIO(control))
    control_bytes = control_tar.getvalue()
    data_tar = io.BytesIO()
    desktop = (b'[Desktop Entry]\nType=Application\nName=Owner Probe App\n'
               b'Exec=ownerprobe\nIcon=ownerprobe\n')
    with tarfile.open(fileobj=data_tar, mode='w:gz') as bundle:
        for name, payload, mode in (
                ('./usr/bin/ownerprobe', b'#!/bin/sh\necho probe\n', 0o755),
                ('./usr/share/applications/ownerprobe.desktop', desktop, 0o644),
                ('./usr/share/icons/hicolor/256x256/apps/ownerprobe.png', VALID_PNG, 0o644)):
            info = tarfile.TarInfo(name)
            info.size = len(payload)
            info.mode = mode
            bundle.addfile(info, io.BytesIO(payload))
    ar = b'!<arch>\n' + _ar_member('debian-binary', b'2.0\n')
    ar += _ar_member('control.tar.gz', control_bytes)
    ar += _ar_member('data.tar.gz', data_tar.getvalue())
    deb = directory / 'owner-probe_1.0_all.deb'
    deb.write_bytes(ar)
    return deb


def build_arch(directory):
    archive = directory / 'ownerprobe-1.0-1-x86_64.pkg.tar.xz'
    with tarfile.open(archive, 'w:xz') as bundle:
        for name, payload in (
                ('.PKGINFO', b'pkgname = ownerprobe\npkgver = 1.0-1\narch = x86_64\n'),
                ('usr/bin/ownerprobe', b'#!/bin/sh\necho probe\n')):
            info = tarfile.TarInfo(name)
            info.size = len(payload)
            info.mode = 0o755
            bundle.addfile(info, io.BytesIO(payload))
    return archive


def build_portable(directory):
    archive = directory / 'ownerprobe-portable.tar.gz'
    with tarfile.open(archive, 'w:gz') as bundle:
        for name, payload, mode in (
                ('ownerprobe/run.sh', b'#!/bin/sh\necho probe\n', 0o755),
                ('ownerprobe/share/applications/ownerprobe.desktop',
                 b'[Desktop Entry]\nType=Application\nName=Owner Portable Probe\nExec=run.sh\nIcon=ownerprobe\n', 0o644)):
            info = tarfile.TarInfo(name)
            info.size = len(payload)
            info.mode = mode
            bundle.addfile(info, io.BytesIO(payload))
    return archive


def build_flatpakref(directory):
    ref = directory / 'ownerprobe.flatpakref'
    ref.write_text('[Flatpak Ref]\nName=io.owner.Probe\nBranch=stable\n'
                   'Url=https://example.invalid/repo\n')
    return ref


def build_flatpakrepo(directory):
    repo = directory / 'ownerprobe.flatpakrepo'
    repo.write_text('[Flatpak Repo]\nName=Owner Probe\nUrl=https://example.invalid/repo\n'
                    'Title=Owner Probe\n')
    return repo


def capture(outdir, label, variant_env, cmd):
    env = {**os.environ, 'QT_QPA_PLATFORM': 'offscreen', **variant_env}
    result = run(cmd, env=env)
    target = outdir / f'{label}.png'
    if target.exists():
        print(f'PASS {label}')
        return True
    print(f'SKIP {label}: {result.stderr.strip().splitlines()[-1] if result.stderr.strip() else "no output"}')
    return False


def main():
    outdir = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / 'evidence' / 'v201-before'
    outdir.mkdir(parents=True, exist_ok=True)
    fixtures = outdir / 'fixtures'
    fixtures.mkdir(exist_ok=True)
    home = outdir / 'home'
    home.mkdir(exist_ok=True)
    for sub in ('.local/share', '.local/state', '.config', '.cache'):
        (home / sub).mkdir(parents=True, exist_ok=True)

    appimage = build_appimage(fixtures)
    deb = build_deb(fixtures)
    arch = build_arch(fixtures)
    portable = build_portable(fixtures)
    flatpakref = build_flatpakref(fixtures)
    flatpakrepo = build_flatpakrepo(fixtures)
    bundle = fixtures / 'ownerprobe.flatpak'
    bundle.write_bytes(b'\x00\x01\x02\x03')  # extension-hint bundle fixture

    base_env = {'HOME': str(home),
                'XDG_DATA_HOME': str(home / '.local/share'),
                'XDG_STATE_HOME': str(home / '.local/state'),
                'XDG_CONFIG_HOME': str(home / '.config'),
                'XDG_CACHE_HOME': str(home / '.cache')}
    variants = {'light': {**base_env, 'APPINSTALL_THEME': 'light'},
                'dark': {**base_env, 'APPINSTALL_UI_DARK': '1'}}
    # Force light explicitly via the settings file for deterministic output.
    settings = home / '.local/share/appinstall/settings.json'
    settings.parent.mkdir(parents=True, exist_ok=True)

    deb_details = json.dumps({'name': 'owner-probe 1.0', 'version': '1.0',
                              'description': 'Before-redesign capture fixture'})
    captures = [
        ('confirm-appimage', ['python3', 'confirm.py', str(appimage), 'appimage', '{}']),
        ('confirm-flatpakref', ['python3', 'confirm.py', str(flatpakref), 'flatpakref', '{}']),
        ('confirm-flatpak-bundle', ['python3', 'confirm.py', str(bundle), 'flatpak', '{}']),
        ('confirm-flatpakrepo', ['python3', 'confirm.py', str(flatpakrepo), 'flatpakrepo', '{}']),
        ('confirm-deb', ['python3', 'confirm.py', str(deb), 'deb', deb_details]),
        ('confirm-arch', ['python3', 'confirm.py', str(arch), 'arch-package', '{}']),
        ('confirm-portable', ['python3', 'confirm.py', str(portable), 'portable-archive', '{}']),
        ('container-preview', ['python3', 'container_ui.py', '--info', str(deb)]),
        ('url-installer', ['python3', 'url_dialog.py']),
    ]
    for label, cmd in captures:
        for variant, env in variants.items():
            # Light variant: write theme=light into the isolated settings.
            if variant == 'light':
                settings.write_text(json.dumps({'theme': 'light'}))
            else:
                settings.unlink(missing_ok=True)
            target = outdir / f'{label}-{variant}.png'
            if target.exists():
                target.unlink()
            shot_cmd = cmd + (['--screenshot', str(target)] if label != 'url-installer'
                              else ['--screenshot', str(target)])
            capture(outdir, f'{label}-{variant}', env, shot_cmd)

    # result_ui success/failure windows (in-process, offscreen)
    for variant in ('light', 'dark'):
        if variant == 'light':
            settings.write_text(json.dumps({'theme': 'light'}))
        else:
            settings.unlink(missing_ok=True)
        for name, code in (
            ('success', '''
import sys
sys.path.insert(0, sys.argv[1])
from qt_compat import QtWidgets, QtCore
from PySide6.QtCore import QTimer
import result_ui, ui_style
app = QtWidgets.QApplication(sys.argv[:1])
ui_style.maybe_dark(app)
w = result_ui.SuccessDialog("Owner Probe App", "Installed and verified.", open_action=lambda: None)
w.show()
QTimer.singleShot(300, lambda: (w.grab().save(sys.argv[2]), app.quit()))
app.exec()
'''),
            ('failure', '''
import sys
sys.path.insert(0, sys.argv[1])
from qt_compat import QtWidgets, QtCore
from PySide6.QtCore import QTimer
import result_ui, ui_style
app = QtWidgets.QApplication(sys.argv[:1])
ui_style.maybe_dark(app)
w = result_ui.FailureDialog("Owner Probe App", "network", "The download could not be completed.",
                            "HTTP 503 from example.invalid", logs="", retry=None)
w.show()
QTimer.singleShot(300, lambda: (w.grab().save(sys.argv[2]), app.quit()))
app.exec()
''')):
            script = outdir / f'capture-{variant}-{name}.py'
            script.write_text(code)
            target = outdir / f'result-{name}-{variant}.png'
            target.unlink(missing_ok=True)
            result = run(['python3', str(script), str(ROOT), str(target)],
                         env={**os.environ, 'QT_QPA_PLATFORM': 'offscreen',
                              **variants[variant]})
            if target.exists():
                print(f'PASS result-{name}-{variant}')
            else:
                print(f'SKIP result-{name}-{variant}: {result.stderr.strip().splitlines()[-1] if result.stderr.strip() else "no output"}')

    print(f'\nEvidence written to {outdir}')


if __name__ == '__main__':
    main()
