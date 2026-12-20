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
        'Icon=probe\nCategories=Utility;\nComment=Local application for testing package integration.\n')
    shutil.copyfile(ROOT/'appinstall-256.png', appdir/'probe.png')
    runner = appdir / 'AppRun'
    runner.write_text('#!/bin/sh\nexit 0\n')
    runner.chmod(0o755)
    squashfs = directory / 'probe.squashfs'
    subprocess.run(['mksquashfs', str(appdir), str(squashfs), '-no-progress',
                    '-all-time', '0', '-mkfs-time', '0'],
                   capture_output=True, check=True, timeout=120)
    image = directory / 'probe.AppImage'
    with image.open('wb') as out:
        machine = 183 if os.uname().machine == 'aarch64' else 62
        out.write(b'\x7fELF\x02\x01\x01\x00AI\x02' + bytes(7) + struct.pack('<H', machine) + bytes(492))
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
               b'Maintainer: Owner <owner@localhost>\nDescription: Local application for testing package integration.\n')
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
                ('./usr/share/icons/hicolor/256x256/apps/ownerprobe.png', (ROOT/'appinstall-256.png').read_bytes(), 0o644)):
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
                ('.PKGINFO', b'pkgname = ownerprobe\npkgver = 1.0-1\narch = any\n'),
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


def fixtures(directory):
    import gzip
    import zipfile
    import runpy
    rpm = directory/'example.rpm'
    lead = bytearray(runpy.run_path(str(ROOT/'tests/test_containers.py'))['rpm']())
    lead[4], lead[79] = 3, 5
    lead = lead.replace(b'x86_64', b'noarch')
    payload = subprocess.check_output(['bsdtar','--format=newc','-cf','-','README.md'], cwd=ROOT)
    rpm.write_bytes(lead + gzip.compress(payload))
    bundle = directory/'ownerprobe.flatpak'
    bundle.write_bytes(b'\x00\x01\x02\x03')
    rows = {'.AppImage':build_appimage(directory), '.deb':build_deb(directory), '.rpm':rpm,
            '.flatpakref':build_flatpakref(directory), '.flatpakrepo':build_flatpakrepo(directory),
            '.flatpak':bundle, '.pkg.tar.xz':build_arch(directory), '.tar.gz':build_portable(directory)}
    for ext, source in [('.pkg.tar.zst','.pkg.tar.xz'),('.tar.zst','.tar.gz'),
                        ('.tar.bz2','.tar.gz'),('.tar.xz','.tar.gz'),('.zip','.tar.gz')]:
        target = directory/('ownerprobe'+ext)
        with tarfile.open(rows[source]) as archive:
            if ext == '.zip':
                with zipfile.ZipFile(target,'w') as out:
                    for item in archive:
                        entry = zipfile.ZipInfo(item.name)
                        entry.external_attr = (0o100000 | item.mode) << 16
                        out.writestr(entry, archive.extractfile(item).read())
            else:
                data = io.BytesIO()
                with tarfile.open(fileobj=data, mode={'.tar.bz2':'w:bz2','.tar.xz':'w:xz'}.get(ext,'w')) as out:
                    for item in archive:
                        out.addfile(item, archive.extractfile(item))
                raw = data.getvalue()
                target.write_bytes(subprocess.check_output(['zstd','-qc'],input=raw) if ext.endswith('zst') else raw)
        rows[ext] = target
    return rows


def ember(outdir):
    from qt_compat import QtWidgets, QtCore
    import confirm, container_ui, install_engine, package_meta, result_ui, ui_style
    from unittest.mock import patch
    app = QtWidgets.QApplication([])
    outdir.mkdir(parents=True, exist_ok=True)
    index = {}
    def save(window, key):
        window.show()
        loop = QtCore.QEventLoop()
        QtCore.QTimer.singleShot(300, loop.quit)
        loop.exec()
        image = window.grab().toImage()
        colors = {image.pixel(x,y) for x in range(0,image.width(),7) for y in range(0,image.height(),7)}
        if len(colors) < 20 or not image.save(str(outdir/(key+'.png'))):
            raise RuntimeError(key)

    with tempfile.TemporaryDirectory() as tmp:
        rows = fixtures(Path(tmp))
        for theme in ('dark','light'):
            ui_style.apply_theme(app, theme)
            for ext, path in rows.items():
                plan = install_engine.plan(path)
                info = plan['inspection']
                kind = info['kind']
                key = ext[1:]+'-'+theme
                index[key] = dict(detected=kind,sha256=info['sha256'],filename=path.name)
                if kind in ('deb','rpm'):
                    with patch.object(container_ui.Workflow,'work'):
                        window = container_ui.Workflow([str(path)])
                    window.preview(container_ui.inspect_package(path))
                else:
                    ref = package_meta.display_metadata(path,kind,package_meta.metadata_roots())
                    ref.update(version=info.get('version'),architecture=info.get('architecture'),
                               warnings=plan['warnings'])
                    window = confirm.review_window(path,kind,ref,ref['name'],ref['description'],
                                                   ref['icon'],plan['explanation']+'\n'+info['sha256'])
                save(window,key)
                notice = window.scene.findChild(QtCore.QObject,'securityNotice')
                if not notice.isVisible() or 'trust' not in notice.property('text'):
                    raise RuntimeError(key)
                if ext == '.deb':
                    import threading
                    release = threading.Event()
                    window.work(lambda: release.wait(10), lambda _: None, 'Checking requirements')
                    try:
                        save(window,'progress-'+theme)
                        assert window.job.isRunning()
                    finally:
                        release.set()
                        window.job.wait()
                        app.processEvents()
                window.reject()
                window.deleteLater()
            outcome = install_engine.install_file(rows['.tar.gz'],confirmer=lambda _:True)
            assert Path(outcome['desktop']).is_file()
            success = result_ui.SuccessDialog('Owner Portable Probe','Installed and verified.')
            save(success,'success-'+theme)
            success.close()
            try:
                install_engine._verify({'kind':'flatpak'}, {})
            except install_engine.VerificationError as error:
                failure = result_ui.FailureDialog('ownerprobe','Verification',str(error),
                                                 technical='Bundle: ownerprobe.flatpak\n'+str(error))
                save(failure,'failure-'+theme)
                failure.scene.setProperty('expanded',True)
                save(failure,'details-'+theme)
                failure.close()
    (outdir/'index.json').write_text(json.dumps(index,indent=2)+'\n')


def main():
    outdir = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / 'evidence' / 'v201-before'
    if outdir.name == 'v201-ember':
        with tempfile.TemporaryDirectory() as home:
            os.environ.update(HOME=home, XDG_RUNTIME_DIR=home, QT_QPA_PLATFORM='offscreen',
                              QT_QUICK_BACKEND='software', APPINSTALL_APP_RUNTIME=home+'/runtime')
            for key in ('DATA','CONFIG','CACHE','STATE'):
                os.environ[f'XDG_{key}_HOME'] = home+'/'+key
            return ember(outdir)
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
