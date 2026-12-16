"""Shared installation result windows: success, failure and progress.

v2.0.1 redesign (M4): the same design system as the confirmation dialogs —
large icon and name, grouped cards, clearly visible status banners,
collapsible technical details, one primary action. Success is only ever
shown by callers after installation verification, and progress is either
real (measurable fractions) or honestly indeterminate.
"""
from functools import lru_cache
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
from ember_ui import EmberDialog


@lru_cache(maxsize=8)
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


class SuccessDialog(EmberDialog):
    def __init__(self, name, description='', open_action=None, parent=None, icon=''):
        super().__init__(parent)
        self.setWindowTitle('AppInstall — Installation Complete')
        self._open_action = open_action
        self.present('success', dict(name=name, description=description,
            headline=name + ' is ready.', iconSource=self.artwork_url(icon_pixmap_for(name, icon, 344)),
            actions=['done', 'open'] if open_action else ['done'],
            primaryLabel='Open Application' if open_action else '', primaryAction='open'))
        self.requested.connect(self._select)

    def _select(self, action):
        callback = self._open_action
        self._open_action = None
        self.accept()
        if action == 'open' and callback:
            callback()


class FailureDialog(EmberDialog):
    def __init__(self, name, category, explanation='', technical='', logs='', retry=None,
                 parent=None, headline=None, icon=''):
        super().__init__(parent)
        self.setWindowTitle('AppInstall — Could not finish')
        self.details = '\n'.join((name, category, explanation, technical)).strip()
        self._retry = retry
        self._logs = logs
        self.present('failure', dict(name=name, category=category,
            headline=headline or name + ' could not be installed',
            description=explanation or 'Review the technical details before trying again.',
            technical=technical or logs, iconSource=self.artwork_url(icon_pixmap_for(name, icon, 344)),
            actions=['copy', 'close'] + (['logs'] if logs else []) + (['retry'] if retry else []),
            primaryLabel='Retry' if retry else '', primaryAction='retry'))
        self.requested.connect(self._select)

    def _select(self, action):
        if action == 'copy':
            QApplication.clipboard().setText(self.details)
        elif action == 'logs':
            self.scene.setProperty('modelData', dict(name='Logs', technical=self._logs,
                transaction=True, actions=['copy', 'close']))
        elif action == 'retry' and self._retry:
            retry = self._retry
            self._retry = None
            self.accept()
            retry()
        elif action == 'close':
            self.reject()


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
