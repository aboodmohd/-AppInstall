"""Native installer host. The scene can request actions, never authorize them."""
import os
from pathlib import Path

from qt_compat import QtCore, QtGui, QtWidgets, Signal, quick_widgets

SCENE = Path(__file__).resolve().with_name("install_ui") / "EmberSplit.qml"


def artwork(pixmap):
    buffer = QtCore.QBuffer()
    buffer.open(QtCore.QIODevice.OpenModeFlag.WriteOnly)
    if not pixmap.save(buffer, "PNG"):
        return ""
    return "data:image/png;base64," + bytes(buffer.data().toBase64()).decode()


class EmberDialog(QtWidgets.QDialog):
    requested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("AppInstall")
        icon = QtGui.QIcon.fromTheme("io.github.aboodmohd.AppInstall")
        if icon.isNull():
            icon = QtGui.QIcon(str(SCENE.parent.parent / "appinstall-256.png"))
        self.setWindowIcon(icon)
        if QtGui.QGuiApplication.platformName() in ("offscreen", "minimal", "vnc"):
            os.environ.setdefault("QT_QUICK_BACKEND", "software")
        if not SCENE.is_file():
            raise RuntimeError("Missing AppInstall scene")
        Quick = quick_widgets().QQuickWidget
        self.view = Quick(self)
        self.view.setResizeMode(Quick.ResizeMode.SizeRootObjectToView)
        self.view.setSource(QtCore.QUrl.fromLocalFile(str(SCENE)))
        self.scene = self.view.rootObject()
        if self.scene is None:
            raise RuntimeError("; ".join(e.toString() for e in self.view.errors()))
        self._actions = ()
        self.scene.requested.connect(self._request)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.view)
        self.view.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
        self.view.setFocus()
        bounds = self.screen().availableGeometry().size()
        # Virtual screens have no decorations or physical size limit.
        if QtGui.QGuiApplication.platformName() == "offscreen":
            bounds = QtCore.QSize(940, 620)
        self.resize(QtCore.QSize(940, 620).boundedTo(bounds))
        self.setMinimumSize(QtCore.QSize(560, 420).boundedTo(bounds))
        self._theme()

    def _theme(self):
        self.scene.setProperty("dark", self.palette().window().color().lightness() < 128)
        hints = QtGui.QGuiApplication.styleHints()
        reduced = getattr(hints, "accessibility", lambda: None)()
        motion = getattr(reduced, "reduceMotion", lambda: False)()
        self.scene.setProperty("reduceMotion", motion or os.getenv("APPINSTALL_REDUCED_MOTION") == "1")
        self.scene.setProperty("active", self.isVisible() and self.isActiveWindow()
                               and not self.isMinimized())

    def changeEvent(self, event):
        super().changeEvent(event)
        if hasattr(self, "scene") and not QtCore.QCoreApplication.closingDown():
            self._theme()

    def hideEvent(self, event):
        if not QtCore.QCoreApplication.closingDown():
            self.scene.setProperty("active", False)
        super().hideEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        self.view.setFocus()
        QtCore.QTimer.singleShot(0, self._focus_action)

    def _focus_action(self):
        for key in ('primary', 'secondary'):
            button = self.scene.findChild(QtCore.QObject, key)
            if button.isVisible():
                button.forceActiveFocus()
                break

    def _request(self, action):
        if action in self._actions:
            self.requested.emit(action)

    def present(self, stage, data):
        if stage not in ("review", "installing", "success", "failure"):
            raise ValueError(stage)
        self._actions = tuple(data.get("actions", ()))
        self.scene.setProperty("modelData", data)
        self.scene.setProperty("stage", stage)


if __name__ == "__main__":
    app = QtWidgets.QApplication([])
    dialog = EmberDialog()
    for stage in ("review", "installing", "success", "failure"):
        dialog.present(stage, {"name": app.applicationDisplayName()})
        dialog.show()
        app.processEvents()
        if dialog.view.grabFramebuffer().isNull():
            raise SystemExit(1)
    dialog.close()
