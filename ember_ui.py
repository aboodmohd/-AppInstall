"""Native installer host. The scene can request actions, never authorize them."""
import itertools
import os
from pathlib import Path

from qt_compat import QtCore, QtGui, QtWidgets, Signal, quick_widgets

SCENE = Path(__file__).resolve().with_name("install_ui") / "EmberSplit.qml"

_PROVIDER_CLASS = None
_ARTWORK_KEY = itertools.count(1)


def _art_provider_class():
    """Pixmap provider for scene artwork, resolved once on first dialog.

    QtQuick is only imported when an Ember dialog actually exists, so
    non-Quick entry points never pay for it.
    """
    global _PROVIDER_CLASS
    if _PROVIDER_CLASS is None:
        pyside = QtCore.__name__.startswith("PySide6.")
        if pyside:
            from PySide6.QtQml import QQmlImageProviderBase
            from PySide6.QtQuick import QQuickImageProvider
        else:
            from PyQt6.QtQml import QQmlImageProviderBase
            from PyQt6.QtQuick import QQuickImageProvider

        class _Provider(QQuickImageProvider):
            def __init__(self, artwork):
                super().__init__(QQmlImageProviderBase.ImageType.Pixmap)
                self.artwork = artwork

            def requestPixmap(self, image_id, size, requested_size=None):
                # Read-only dict access keeps this reentrant for the
                # loader threads the engine may call it from.
                pixmap = self.artwork.get(image_id)
                if pixmap is None:
                    pixmap = QtGui.QPixmap()
                return pixmap if pyside else (pixmap, size)

        _PROVIDER_CLASS = _Provider
    return _PROVIDER_CLASS


class EmberDialog(QtWidgets.QDialog):
    requested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("AppInstall")
        icon = QtGui.QIcon.fromTheme("io.github.aboodmohd.AppInstall")
        if icon.isNull():
            icon = QtGui.QIcon(str(SCENE.parent.parent / "appinstall-256.png"))
        self.setWindowIcon(icon)
        platform = QtGui.QGuiApplication.platformName()
        if platform in ("offscreen", "minimal", "vnc"):
            os.environ.setdefault("QT_QUICK_BACKEND", "software")
        if not SCENE.is_file():
            raise RuntimeError("Missing AppInstall scene")
        Quick = quick_widgets().QQuickWidget
        self.view = Quick(self)
        self.view.setResizeMode(Quick.ResizeMode.SizeRootObjectToView)
        self._artwork = {}
        self._art_provider = _art_provider_class()(self._artwork)
        self.view.engine().addImageProvider("appinstall-art", self._art_provider)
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
        if platform == "offscreen":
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

    def artwork_url(self, pixmap):
        """Deliver a pixmap to the scene as a cached image, never a data URI.

        Keys are unique for the lifetime of the process: the scene graph
        caches image:// responses per URL, so a reused key would serve a
        previous, still-alive dialog's artwork to the next one (review ->
        result flows reject without draining deleteLater).
        """
        key = "art%d" % next(_ARTWORK_KEY)
        self._artwork[key] = pixmap
        return "image://appinstall-art/" + key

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
