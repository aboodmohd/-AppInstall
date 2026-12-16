#!/usr/bin/env python3
"""Optional Qt confirmation, using local metadata without executing packages.

Exit codes: 0 = install requested, 1 = cancelled by the user,
2 = unexpected failure, 3 = PySide6 unavailable (caller falls back)."""
import json
import os
from pathlib import Path
import sys
import traceback
from urllib.parse import urlparse, quote

import package_meta as meta


def enriched_metadata(file, ref):
    """Fetch display metadata only for known Flathub references; local data remains usable."""
    appid = ref['appid']
    from urllib.request import urlopen
    cached = None
    try:
        cache = Path(os.environ.get('XDG_CACHE_HOME', Path.home()/'.cache'))/'appinstall'
        cache.mkdir(parents=True, exist_ok=True)
        record = cache/(appid+'.json')
        if record.exists():
            cached = json.loads(record.read_text())
        else:
            with urlopen('https://flathub.org/api/v2/appstream/'+quote(appid), timeout=3) as response:
                cached = json.loads(response.read(1024*1024))
            record.write_text(json.dumps(cached))
    except Exception:
        return ref
    if not isinstance(cached, dict):
        return ref
    ref = dict(ref)
    if cached.get('name'):
        ref['name'] = cached['name']
    if cached.get('summary'):
        ref['description'] = cached['summary']
    iconurl = cached.get('icon', '')
    if isinstance(iconurl, str) and iconurl.startswith('https://') and urlparse(iconurl).hostname == 'dl.flathub.org':
        cached_icon = Path(os.environ.get('XDG_CACHE_HOME', Path.home()/'.cache'))/'appinstall'/(appid+'.png')
        if not cached_icon.exists():
            try:
                with urlopen(iconurl, timeout=3) as response:
                    imagebytes = response.read(2*1024*1024)
                cached_icon.write_bytes(imagebytes)
            except Exception:
                return ref
        ref['icon'] = str(cached_icon)
    return ref


def appimage_strategy_text(file):
    """Plain-language execution strategy; detection never runs the image."""
    try:
        import fuse_probe
        result = fuse_probe.assess(file)
    except Exception:
        return 'Compatibility could not be determined.'
    if result['strategy'] == 'fuse':
        return 'Direct FUSE launch (prerequisites detected).'
    if result['strategy'] == 'extract':
        return 'Extracted launch copy: ' + result['reason']
    return 'Not available: ' + result['reason']


def main():
    if sys.argv[1] in ('--question', '--error'):
        from qt_compat import QtCore, QtWidgets

        app = QtWidgets.QApplication(sys.argv[:1])
        message = QtWidgets.QMessageBox()
        message.setWindowTitle('AppInstall')
        message.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        message.setText(sys.argv[2])
        if sys.argv[1] == '--error':
            message.setIcon(message.Icon.Critical)
            message.exec()
            return
        message.setIcon(message.Icon.Question)
        message.setStandardButtons(message.StandardButton.Yes | message.StandardButton.No)
        message.setDefaultButton(message.StandardButton.No)
        sys.exit(0 if message.exec() == message.StandardButton.Yes else 1)

    file = Path(sys.argv[1])
    kind, details = sys.argv[2:4]
    if '--review-record' in sys.argv[4:]:
        import install_engine as engine
        with engine._staged_package_copy(file, expected_bytes=file.stat().st_size) as snapshot:
            planned = engine.plan(snapshot)
            info = planned['inspection']
            if info['kind'] != kind or not planned['mutating_supported']:
                raise ValueError('Review does not match a supported installation plan')
            return _review(snapshot, kind, details, planned, file)
    return _review(file, kind, details)


def _review(file, kind, details, planned=None, original=None):
    probe = '--probe' in sys.argv[4:]

    local = meta.display_metadata(file, kind, meta.metadata_roots())
    ref = local
    if kind == 'flatpakref' and local['appid']:
        ref = enriched_metadata(file, local)
    if kind in ('deb', 'rpm'):
        native_info = json.loads(details)
        ref = dict(ref,
                   name=native_info['name']+' '+native_info.get('version', ''),
                   description=native_info.get('description', ''))
    if probe:
        size = ''
        try: size = file.stat().st_size
        except OSError: pass
        print(json.dumps(dict(ref, file=str(file), kind=kind, size=size)))
        return

    from qt_compat import QtCore
    Qt = QtCore.Qt
    from qt_compat import QtGui
    QIcon = QtGui.QIcon
    from qt_compat import QtWidgets
    QApplication = QtWidgets.QApplication
    QDialog = QtWidgets.QDialog
    import ui_style

    name = ref['name']
    description = ref['description'] or {
        'appimage': 'Add this application to your application menu.',
        'flatpakref': 'Install this application and its required runtime.',
        'flatpak': 'Install this application from a local Flatpak bundle.',
        'flatpakrepo': 'Add this software repository for your account.',
        'deb': 'Install this native Debian package on this distribution.',
        'rpm': 'Install this native RPM package on this distribution.'}.get(kind, '')
    icon = ref['icon'] or ref.get('icon_name', '')
    if planned:
        info = planned['inspection']
        ref = dict(ref, source=str(original), version=info.get('version'),
                   architecture=info.get('architecture'), warnings=planned['warnings'])
        details += '\n' + planned['explanation'] + '\nSHA-256: ' + info['sha256']
    roots = meta.metadata_roots()

    app = QApplication(sys.argv[:1])
    app.setWindowIcon(QIcon.fromTheme('io.github.aboodmohd.AppInstall'))
    QIcon.setThemeSearchPaths(QIcon.themeSearchPaths() + [str(r/'icons') for r in roots])
    ui_style.maybe_dark(app)
    window = review_window(file, kind, ref, name, description, icon, details)

    rest = sys.argv[4:]
    if '--screenshot' in rest and rest.index('--screenshot')+1 < len(rest):
        # Offscreen/evidence capture hook: render the dialog, save, quit.
        capture_path = rest[rest.index('--screenshot')+1]
        from qt_compat import QtCore
        QTimer = QtCore.QTimer
        def capture():
            QApplication.exit(0 if window.grab().save(capture_path) else 2)
        QTimer.singleShot(350, capture)
        window.show()
        sys.exit(app.exec())

    if window.exec() != QDialog.DialogCode.Accepted:
        sys.exit(1)
    if planned:
        if engine_digest(file) != info['sha256'] or engine_digest(original) != info['sha256']:
            raise ValueError('Package changed during review.')
        print(json.dumps(dict(kind=kind, backend=planned['backend'], sha256=info['sha256'])))
    sys.exit(0)


def engine_digest(path):
    import install_engine
    return install_engine._size_and_hash(path)[1]


FORMAT_LABELS = {'flatpakref': 'Flatpak application', 'flatpak': 'Flatpak bundle',
                 'appimage': 'AppImage application', 'flatpakrepo': 'Software repository',
                 'deb': 'Debian package', 'rpm': 'RPM package',
                 'arch-package': 'Arch package', 'portable-archive': 'Portable archive'}
SHORT_FORMATS = {'flatpakref': 'Flatpak ref', 'flatpak': 'Flatpak bundle',
                 'appimage': 'AppImage', 'flatpakrepo': 'Repository',
                 'deb': 'DEB', 'rpm': 'RPM',
                 'arch-package': 'Arch', 'portable-archive': 'Portable'}


def review_data(file, kind, ref, name, description, icon, details):
    try:
        size = meta.human_size(file.stat().st_size)
    except OSError:
        size = 'Unknown size'
    warning = 'Only install applications from sources you trust.'
    destination = 'This account'
    if kind in ('deb', 'rpm'):
        warning += (' DEB/RPM packages run their package scripts inside their matching '
                    'container; containers are not security sandboxes.')
        destination = 'Matching container'
    elif kind == 'arch-package':
        destination = 'System-wide'
        warning += ' Administrator authorization required.'
    facts = [('Format', SHORT_FORMATS.get(kind, kind)), ('Size', size),
             ('Destination', destination)]
    if kind == 'appimage':
        facts.append(('Execution', appimage_strategy_text(file)))
    if ref.get('architecture'):
        facts.append(('Architecture', ref['architecture']))
    repo = kind == 'flatpakrepo'
    source = ref.get('source', str(file))
    warning = '\n'.join([warning, *ref.get('warnings', [])])
    return dict(name=name, description=description, source=source,
                version=ref.get('version') or '', warning=warning,
                headline=f'Add {name}?' if repo else f'Install {name}?',
                facts=[dict(label=k, value=str(v)) for k, v in facts],
                technical='\n'.join((name, source, str(details), description)),
                primaryLabel='Add repository' if repo else 'Install',
                actions=['diagnostics', 'cancel', 'install'])


def review_window(file, kind, ref, name, description, icon, details):
    import subprocess
    from ember_ui import EmberDialog
    from result_ui import icon_pixmap_for
    window = EmberDialog()
    window.setObjectName('packageReviewDialog')
    data = review_data(file, kind, ref, name, description, icon, details)
    data['iconSource'] = window.artwork_url(icon_pixmap_for(name, icon or ref.get('appid', ''), 344))
    window.present('review', data)

    def handle(action):
        if action == 'install':
            window.accept()
        elif action == 'cancel':
            window.reject()
        elif action == 'diagnostics':
            subprocess.Popen([sys.executable, str(Path(__file__).with_name('diagnostics_ui.py'))])
    window.requested.connect(handle)
    return window


def entry():
    try:
        main()
    except ImportError as error:
        print('PySide6 or PyQt6 is required for the package details window: '+str(error), file=sys.stderr)
        sys.exit(3)
    except SystemExit:
        raise
    except BaseException:
        traceback.print_exc()
        sys.exit(2)


if __name__ == '__main__':
    entry()
