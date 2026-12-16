"""Shared installation result windows: success, failure and progress.

v2.0.1 redesign (M4): the same design system as the confirmation dialogs —
large icon and name, grouped cards, clearly visible status banners,
collapsible technical details, one primary action. Success is only ever
shown by callers after installation verification, and progress is either
real (measurable fractions) or honestly indeterminate.
"""
from pathlib import Path
import sys

from qt_compat import QtCore
Qt = QtCore.Qt
QTimer = QtCore.QTimer
from qt_compat import QtGui
QColor = QtGui.QColor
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
QProgressBar = QtWidgets.QProgressBar
QWidget = QtWidgets.QWidget
import ui_style


def icon_pixmap_for(name='', icon='', size=80):
    """Real icon file/themed icon when available, else a letter tile."""
    if icon and Path(icon).is_file() and not Path(icon).is_symlink():
        image = QIcon(icon)
        if not image.isNull():
            return image.pixmap(size, size)
    elif icon:
        image = QIcon.fromTheme(icon)
        if not image.isNull():
            return image.pixmap(size, size)
    themed = QIcon.fromTheme(name.casefold().replace(' ', '-')) if name else QIcon()
    if not themed.isNull():
        return themed.pixmap(size, size)
    return ui_style.letter_tile_pixmap(name or '?', size)


def icon_for(_name='', icon_name=''):
    image = QIcon.fromTheme(icon_name)
    if image.isNull():
        image = QIcon.fromTheme('package-x-generic')
    return image


def _status_banner(parent, text, kind):
    """Green/red/amber status banner following the warning-banner pattern."""
    frame = QFrame(parent)
    frame.setObjectName('statusBanner')
    frame.setFrameShape(QFrame.Shape.NoFrame)
    palette = parent.palette()
    light = palette.color(ui_style.QPalette.ColorRole.Window).lightness() > 128
    if kind == 'success':
        background = '#e3f2e4' if light else '#22382a'
        accent = '#2e7d32' if light else '#5cb85c'
        symbol = '✓'
    elif kind == 'failure':
        background = '#fbe4e0' if light else '#3d2622'
        accent = '#b3402e' if light else '#e07a63'
        symbol = '✕'
    else:
        background = '#fdf3d7' if light else '#3a3220'
        accent = '#8a6d1a' if light else '#e8c56a'
        symbol = '⚠'
    frame.setStyleSheet(f"""
        QFrame#statusBanner {{
            background-color: {background};
            border: 1px solid {accent};
            border-left: 4px solid {accent};
            border-radius: 10px;
        }}
        QFrame#statusBanner QLabel {{
            background: transparent; border: none;
            color: palette(window-text);
        }}
        """)
    layout = QHBoxLayout(frame)
    layout.setContentsMargins(14, 12, 14, 12)
    layout.setSpacing(10)
    mark = QLabel(symbol)
    mark.setAccessibleName(text)
    font = mark.font(); font.setPointSizeF(font.pointSizeF() * 1.35); font.setBold(True)
    mark.setFont(font)
    layout.addWidget(mark, 0, Qt.AlignmentFlag.AlignTop)
    label = QLabel(text)
    label.setObjectName('statusText')
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setStyleSheet('color: palette(window-text);')
    layout.addWidget(label, 1, Qt.AlignmentFlag.AlignTop)
    return frame


def _collapsible_details(parent, text, title='Technical details'):
    """A QToolButton + read-only text block, hidden until expanded."""
    toggle = QToolButton(parent)
    toggle.setObjectName('detailToggle')
    toggle.setText(f'▸ {title}')
    toggle.setCheckable(True)
    toggle.setCursor(Qt.CursorShape.PointingHandCursor)
    toggle.setAccessibleName(title)
    extra = QPlainTextEdit(parent)
    extra.setObjectName('technicalDetails')
    extra.setReadOnly(True)
    extra.setPlainText(text)
    extra.setMaximumHeight(180)
    extra.hide()

    def expand(checked):
        extra.setVisible(checked)
        toggle.setText(f'{"▾" if checked else "▸"} {title}')
    toggle.toggled.connect(expand)
    return toggle, extra


class SuccessDialog(QDialog):
    def __init__(self, name, description='', open_action=None, parent=None, icon=''):
        super().__init__(parent)
        self.setWindowTitle('AppInstall — Installation Complete')
        self.setWindowIcon(QIcon.fromTheme('io.github.aboodmohd.AppInstall'))
        self.setMinimumWidth(440)
        self.setModal(True)
        self._open_action = open_action
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 26, 28, 22)
        layout.setSpacing(16)

        header = QHBoxLayout()
        header.setSpacing(18)
        picture = QLabel()
        picture.setObjectName('appIcon')
        picture.setPixmap(icon_pixmap_for(name, icon or '', 88))
        picture.setFixedSize(92, 92)
        picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        picture.setAccessibleName('Application icon')
        header.addWidget(picture, 0, Qt.AlignmentFlag.AlignTop)
        text = QVBoxLayout()
        text.setSpacing(4)
        banner = QLabel('Installation Complete')
        banner.setObjectName('successHeadline')
        banner.setTextFormat(Qt.TextFormat.PlainText)
        banner.setStyleSheet('font-size: 20px; font-weight: 700; color: palette(window-text);')
        text.addWidget(banner)
        who = QLabel(name)
        who.setObjectName('appName')
        who.setTextFormat(Qt.TextFormat.PlainText)
        who.setWordWrap(True)
        who.setAccessibleName('Installed application')
        font = who.font(); font.setPointSizeF(font.pointSizeF() * 1.15); who.setFont(font)
        text.addWidget(who)
        header.addLayout(text, 1)
        layout.addLayout(header)

        layout.addWidget(_status_banner(self, 'Installed and verified. You can open it '
                                               'from here or from your application menu.',
                                        'success'))
        if description:
            note = QLabel(description)
            note.setObjectName('resultDescription')
            note.setTextFormat(Qt.TextFormat.PlainText)
            note.setWordWrap(True)
            note.setStyleSheet('color: palette(window-text);')
            layout.addWidget(note)

        buttons = QHBoxLayout(); buttons.setSpacing(10)
        buttons.addStretch(1)
        done = QPushButton('&Done')
        done.setObjectName('ghost')
        done.setAccessibleName('Close')
        if open_action:
            open_button = QPushButton('&Open Application')
            open_button.setObjectName('primary')
            open_button.setDefault(True)
            open_button.setAccessibleName('Open application')
            open_button.clicked.connect(self._open_selected)
            buttons.addWidget(open_button)
        done.clicked.connect(self._done_selected)
        buttons.addWidget(done)
        layout.addLayout(buttons)
        self.setStyleSheet(self.styleSheet()
                           + ui_style.design_stylesheet(self)
                           + ui_style.primary_button_stylesheet(self)
                           + ui_style.ghost_button_stylesheet(self))

    def _done_selected(self):
        # Release an unused application launch callback before Qt teardown.
        self._open_action = None
        self.accept()

    def _open_selected(self):
        # Do not connect a Python lambda capturing other UI objects to the
        # QPushButton: Qt may retain it until interpreter shutdown.
        action = self._open_action
        self._open_action = None
        self.accept()
        if action:
            action()


class FailureDialog(QDialog):
    """Install/repair failure review. Retry is only enabled when the caller proved it safe."""
    def __init__(self, name, category, explanation='', technical='', logs='', retry=None, parent=None, headline=None, icon=''):
        super().__init__(parent)
        self.setWindowTitle('AppInstall — Could not finish')
        self.setWindowIcon(QIcon.fromTheme('io.github.aboodmohd.AppInstall'))
        self.setMinimumSize(560, 340)
        self.setModal(True)
        self.details = (name + '\n' + category + '\n' + explanation + '\n' + technical).strip()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 26, 28, 22)
        layout.setSpacing(14)

        header = QHBoxLayout()
        header.setSpacing(16)
        picture = QLabel()
        picture.setObjectName('appIcon')
        picture.setPixmap(icon_pixmap_for(name, icon or '', 72))
        picture.setFixedSize(76, 76)
        picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        picture.setAccessibleName('Application icon')
        header.addWidget(picture, 0, Qt.AlignmentFlag.AlignTop)
        text = QVBoxLayout()
        text.setSpacing(4)
        title = QLabel(headline if headline is not None else name + ' could not be installed')
        title.setObjectName('failure-headline')
        title.setTextFormat(Qt.TextFormat.PlainText)
        title.setWordWrap(True)
        title.setStyleSheet('font-size: 20px; font-weight: 700; color: palette(window-text);')
        text.addWidget(title)
        kind = QLabel('Problem type: ' + category)
        kind.setObjectName('chip')
        kind.setTextFormat(Qt.TextFormat.PlainText)
        kind.setStyleSheet('color: palette(window-text);')
        kind.setAccessibleName('Problem type')
        kind.setSizePolicy(QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed)
        text.addWidget(kind, 0, Qt.AlignmentFlag.AlignLeft)
        header.addLayout(text, 1)
        layout.addLayout(header)

        layout.addWidget(_status_banner(self, explanation or
                                        'Something went wrong. Nothing was changed on your system '
                                        'unless the details below say otherwise.', 'failure'))

        toggle, extra = _collapsible_details(self, (technical + ('\n\n' + logs if logs else '')).strip())
        layout.addWidget(toggle, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(extra)

        buttons = QHBoxLayout(); buttons.setSpacing(10)
        if logs:
            view = QPushButton('View &Logs')
            view.setObjectName('ghost')

            def show_logs():
                window = QDialog(self)
                window.setWindowTitle('AppInstall — Logs')
                window.resize(700, 480)
                text_box = QPlainTextEdit(); text_box.setReadOnly(True); text_box.setPlainText(logs)
                rows = QVBoxLayout(window)
                rows.addWidget(text_box)
                close = QPushButton('Close'); close.clicked.connect(window.accept); rows.addWidget(close)
                window.show()
            view.clicked.connect(show_logs)
            buttons.addWidget(view)
        copy = QPushButton('&Copy Details')
        copy.setObjectName('ghost')
        copy.clicked.connect(lambda: QApplication.clipboard().setText(self.details))
        buttons.addWidget(copy)
        buttons.addStretch(1)
        if retry is not None:
            again = QPushButton('&Retry')
            again.setObjectName('primary')
            again.setDefault(True)
            again.clicked.connect(lambda: (self.accept(), retry()))
            buttons.addWidget(again)
        close = QPushButton('&Close')
        close.setObjectName('ghost')
        if retry is None:
            close.setDefault(True)
        close.clicked.connect(self.reject)
        buttons.addWidget(close)
        layout.addLayout(buttons)
        self.setStyleSheet(self.styleSheet()
                           + ui_style.design_stylesheet(self)
                           + ui_style.primary_button_stylesheet(self)
                           + ui_style.ghost_button_stylesheet(self))
        self.adjustSize()


class ProgressPanel(QWidget):
    """Stage label + honest progress bar for long-running installs.

    `set_fraction(None)` shows a busy (indeterminate) bar — percentages
    are never faked. The cancel button only appears when a real cancel
    callback is provided.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cancel_callback = None
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        self.stage_label = QLabel('')
        self.stage_label.setObjectName('progressStage')
        self.stage_label.setTextFormat(Qt.TextFormat.PlainText)
        self.stage_label.setStyleSheet(
            'color: palette(window-text); font-weight: 600;')
        self.stage_label.setAccessibleName('Installation stage')
        layout.addWidget(self.stage_label, 1)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 0)
        self.bar.setFixedWidth(220)
        self.bar.hide()
        layout.addWidget(self.bar, 0)
        self.cancel_button = QPushButton('&Cancel')
        self.cancel_button.setObjectName('ghost')
        self.cancel_button.setAccessibleName('Cancel installation')
        self.cancel_button.hide()
        self.cancel_button.clicked.connect(self._cancel_clicked)
        layout.addWidget(self.cancel_button, 0)

    def set_cancel_callback(self, callback):
        self._cancel_callback = callback
        self.cancel_button.setVisible(callback is not None)

    def _cancel_clicked(self):
        if self._cancel_callback is not None:
            self._cancel_callback()

    def start(self, stage, fraction=None):
        self.stage_label.setText(stage or '')
        if fraction is None:
            self.bar.setRange(0, 0)
        else:
            self.bar.setRange(0, 100)
            self.bar.setValue(max(0, min(100, round(float(fraction) * 100))))
        self.bar.show()

    def set_fraction(self, fraction):
        if not self.bar.isVisible():
            self.bar.show()
        if fraction is None:
            self.bar.setRange(0, 0)
        else:
            if self.bar.maximum() == 0:
                self.bar.setRange(0, 100)
            self.bar.setValue(max(0, min(100, round(float(fraction) * 100))))

    def set_stage(self, stage):
        self.stage_label.setText(stage or '')

    def stop(self):
        self.bar.hide()
        self.stage_label.setText('')


def show_success_blocking(name, description='', open_action=None, icon=''):
    window = SuccessDialog(name, description, open_action, icon=icon)
    window.exec()
