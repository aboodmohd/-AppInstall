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
    icon = ref['icon']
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
            window.grab().save(capture_path)
            QApplication.quit()
        QTimer.singleShot(350, capture)
        window.show()
        app.exec()
        return

    sys.exit(0 if window.exec() == QDialog.DialogCode.Accepted else 1)


FORMAT_LABELS = {'flatpakref': 'Flatpak application', 'flatpak': 'Flatpak bundle',
                 'appimage': 'AppImage application', 'flatpakrepo': 'Software repository',
                 'deb': 'Debian package', 'rpm': 'RPM package',
                 'arch-package': 'Arch package', 'portable-archive': 'Portable archive'}
SHORT_FORMATS = {'flatpakref': 'Flatpak ref', 'flatpak': 'Flatpak bundle',
                 'appimage': 'AppImage', 'flatpakrepo': 'Repository',
                 'deb': 'DEB', 'rpm': 'RPM',
                 'arch-package': 'Arch', 'portable-archive': 'Portable'}


def _letter_tile(name, size=96):
    """Deterministic fallback icon tile when no real icon is available."""
    from qt_compat import QtGui
    from qt_compat import QtCore
    pixmap = QtGui.QPixmap(size, size)
    pixmap.fill(QtCore.Qt.GlobalColor.transparent)
    painter = QtGui.QPainter(pixmap)
    painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    color = QtGui.QColor('#3d7ea6')
    painter.setPen(QtCore.Qt.PenStyle.NoPen)
    painter.setBrush(color)
    painter.drawRoundedRect(0, 0, size, size, size * 0.22, size * 0.22)
    painter.setPen(QtGui.QColor('#ffffff'))
    font = painter.font()
    font.setPixelSize(int(size * 0.5))
    font.setBold(True)
    painter.setFont(font)
    painter.drawText(pixmap.rect(), QtCore.Qt.AlignmentFlag.AlignCenter,
                     (name or '?')[:1].upper())
    painter.end()
    return pixmap


def review_window(file, kind, ref, name, description, icon, details):
    """Build the package review dialog; returns it without showing it.

    v2.0.1 redesign (M3): large icon, prominent name, metadata chips, a
    grouped details card, a clearly visible security warning, collapsible
    advanced details and a single primary Install action. All confirmation,
    security, architecture and backend-selection safeguards are unchanged.
    """
    from qt_compat import QtCore
    Qt = QtCore.Qt
    from qt_compat import QtGui
    QIcon = QtGui.QIcon
    from qt_compat import QtWidgets
    QApplication = QtWidgets.QApplication
    QDialog = QtWidgets.QDialog
    QVBoxLayout = QtWidgets.QVBoxLayout
    QHBoxLayout = QtWidgets.QHBoxLayout
    QLabel = QtWidgets.QLabel
    QPushButton = QtWidgets.QPushButton
    QToolButton = QtWidgets.QToolButton
    QPlainTextEdit = QtWidgets.QPlainTextEdit
    QFrame = QtWidgets.QFrame
    QGridLayout = QtWidgets.QGridLayout
    import ui_style

    window = QDialog()
    window.setObjectName('packageReviewDialog')
    window.setWindowTitle('AppInstall')
    window.setWindowIcon(QIcon.fromTheme('io.github.aboodmohd.AppInstall'))
    window.setMinimumWidth(540)
    window.setMaximumWidth(760)
    window.setSizeGripEnabled(True)

    layout = QVBoxLayout(window)
    layout.setContentsMargins(28, 26, 28, 22)
    layout.setSpacing(16)

    # ── header: large icon + prominent name + format subtitle ────────────
    header = QHBoxLayout()
    header.setSpacing(18)
    picture = QLabel()
    picture.setObjectName('appIcon')
    image = QIcon(icon) if icon and Path(icon).is_file() else QIcon.fromTheme(icon or ref.get('appid', ''))
    if not image.isNull():
        picture.setPixmap(image.pixmap(96, 96))
    else:
        # Deterministic letter tile keeps the header strong when no icon exists.
        picture.setPixmap(_letter_tile(name))
    picture.setFixedSize(100, 100)
    picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
    picture.setAccessibleName('Application icon')
    header.addWidget(picture, 0, Qt.AlignmentFlag.AlignTop)

    text = QVBoxLayout()
    text.setSpacing(6)
    title = QLabel(name)
    title.setObjectName('appName')
    title.setTextFormat(Qt.TextFormat.PlainText)
    title.setWordWrap(True)
    title.setAccessibleName('Application name')
    font = title.font(); font.setPointSizeF(font.pointSizeF() * 1.35); title.setFont(font)
    text.addWidget(title)
    subtitle = QLabel(FORMAT_LABELS.get(kind, kind))
    subtitle.setObjectName('formatSubtitle')
    subtitle.setTextFormat(Qt.TextFormat.PlainText)
    subtitle.setStyleSheet('color: palette(window-text);')
    text.addWidget(subtitle)

    # Metadata chips: format + size.
    try:
        size_text = meta.human_size(file.stat().st_size)
    except OSError:
        size_text = ''
    chips = QHBoxLayout()
    chips.setSpacing(8)
    for label_text in (SHORT_FORMATS.get(kind, FORMAT_LABELS.get(kind, kind)),
                       size_text or 'Unknown size'):
        chip = QLabel(label_text)
        chip.setObjectName('chip')
        chip.setTextFormat(Qt.TextFormat.PlainText)
        chips.addWidget(chip)
    chips.addStretch(1)
    text.addLayout(chips)
    header.addLayout(text, 1)
    layout.addLayout(header)

    # ── grouped installation details card ────────────────────────────────
    card = QFrame()
    card.setObjectName('detailCard')
    card.setFrameShape(QFrame.Shape.NoFrame)
    card_layout = QVBoxLayout(card)
    card_layout.setContentsMargins(16, 14, 16, 14)
    card_layout.setSpacing(8)
    section = QLabel('INSTALLATION DETAILS')
    section.setObjectName('sectionLabel')
    card_layout.addWidget(section)
    facts = QGridLayout()
    facts.setHorizontalSpacing(18)
    facts.setVerticalSpacing(6)
    facts.setColumnStretch(1, 1)
    rows = [('Destination',
             'System-wide — administrator required' if kind in ('deb', 'rpm')
             else 'Install for your account')]
    if kind == 'appimage':
        rows.append(('Execution', appimage_strategy_text(file)))
    if kind in ('deb', 'rpm'):
        rows.append(('Environment', 'Matching container (not a security sandbox)'))
    for row, (label_text, value) in enumerate(rows):
        key = QLabel(label_text)
        key.setObjectName('factKey')
        key.setStyleSheet('color: palette(window-text);')
        entry = QLabel(value)
        entry.setObjectName('factValue')
        entry.setTextFormat(Qt.TextFormat.PlainText)
        entry.setWordWrap(True)
        facts.addWidget(key, row, 0)
        facts.addWidget(entry, row, 1)
    card_layout.addLayout(facts)
    layout.addWidget(card)

    # ── clearly visible security warning ─────────────────────────────────
    banner = QFrame()
    banner.setObjectName('warningBanner')
    banner.setFrameShape(QFrame.Shape.NoFrame)
    banner_layout = QHBoxLayout(banner)
    banner_layout.setContentsMargins(14, 12, 14, 12)
    banner_layout.setSpacing(10)
    warning_icon = QLabel('⚠')
    warning_icon.setAccessibleName('Warning')
    font = warning_icon.font(); font.setPointSizeF(font.pointSizeF() * 1.3); warning_icon.setFont(font)
    banner_layout.addWidget(warning_icon, 0, Qt.AlignmentFlag.AlignTop)
    notice = QLabel('Only install applications from sources you trust. DEB/RPM packages run '
                    'their package scripts inside their matching container; containers are '
                    'not security sandboxes.' if kind in ('deb', 'rpm') else
                    'Only install applications from sources you trust.')
    notice.setObjectName('securityNotice')
    notice.setTextFormat(Qt.TextFormat.PlainText)
    notice.setWordWrap(True)
    notice.setAccessibleName('Security warning')
    notice.setStyleSheet('color: palette(window-text);')
    banner_layout.addWidget(notice, 1)
    layout.addWidget(banner)

    # ── description ──────────────────────────────────────────────────────
    if description.strip():
        body = QLabel(description.strip())
        body.setObjectName('appDescription')
        body.setTextFormat(Qt.TextFormat.PlainText)
        body.setWordWrap(True)
        layout.addWidget(body)

    # ── collapsible advanced technical details ───────────────────────────
    toggle = QToolButton()
    toggle.setObjectName('detailToggle')
    toggle.setText('▸ Advanced details')
    toggle.setCheckable(True)
    toggle.setCursor(Qt.CursorShape.PointingHandCursor)
    toggle.setAccessibleName('Advanced technical details')
    extra = QPlainTextEdit()
    extra.setObjectName('technicalDetails')
    extra.setReadOnly(True)
    extra.setPlainText(str(file) + '\n' + str(details))
    extra.setFont(QApplication.font('QPlainTextEdit'))
    extra.setMaximumHeight(160)
    extra.hide()

    def expand(checked):
        extra.setVisible(checked)
        toggle.setText('▾ Advanced details' if checked else '▸ Advanced details')
        window.adjustSize()
    toggle.toggled.connect(expand)
    layout.addWidget(toggle, 0, Qt.AlignmentFlag.AlignLeft)
    layout.addWidget(extra)

    # ── footer: diagnostics (subtle) + Cancel + single primary Install ───
    buttons = QHBoxLayout()
    buttons.setSpacing(10)
    diagnostics = QPushButton('Application Diagnostics')
    diagnostics.setObjectName('ghost')
    diagnostics.setFlat(True)
    diagnostics.setCursor(Qt.CursorShape.PointingHandCursor)
    diagnostics.setAccessibleName('Open application diagnostics')

    def show_diagnostics():
        import subprocess
        subprocess.Popen([sys.executable, str(Path(__file__).with_name('diagnostics_ui.py'))],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    diagnostics.clicked.connect(show_diagnostics)
    buttons.addWidget(diagnostics)
    buttons.addStretch(1)
    cancel = QPushButton('&Cancel')
    cancel.setObjectName('ghost')
    cancel.setAccessibleName('Cancel installation')
    cancel.clicked.connect(window.reject)
    buttons.addWidget(cancel)
    install = QPushButton('Add repo&sitory' if kind == 'flatpakrepo' else '&Install')
    install.setObjectName('primary')
    install.setDefault(True)
    install.setAccessibleName('Install application')
    install.clicked.connect(window.accept)
    buttons.addWidget(install)
    layout.addLayout(buttons)

    window.setStyleSheet(window.styleSheet()
                         + ui_style.design_stylesheet(window)
                         + ui_style.primary_button_stylesheet(window)
                         + ui_style.ghost_button_stylesheet(window))

    # Give the primary Install action keyboard focus when the dialog opens.
    class _FocusFilter(QtCore.QObject):
        def eventFilter(self, obj, event):
            if event.type() == QtCore.QEvent.Type.Show:
                install.setFocus()
            return False

    focus_filter = _FocusFilter(window)
    window._focus_filter = focus_filter  # keep the filter alive with the window
    window.installEventFilter(focus_filter)
    window.adjustSize()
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
