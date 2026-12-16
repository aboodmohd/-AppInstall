import os
import subprocess
import sys
import unittest
from pathlib import Path


class EmberTest(unittest.TestCase):
    def test_native_scene(self):
        subprocess.run([sys.executable, "-c", """
from qt_compat import QtWidgets, QtCore
import ember_ui
app = QtWidgets.QApplication([])
d = ember_ui.EmberDialog()
events = []
d.requested.connect(events.append)
for stage in ('review','installing','success','failure'):
    d.present(stage, dict(name='Example', actions=['done'], primaryLabel='Done', fraction=1))
    d.show()
    app.processEvents()
    assert not d.grab().isNull()
    assert d.scene.property('stage') == stage
assert d.size() == QtCore.QSize(940,620)
d.present('installing', dict(name='Example'))
assert d.scene.property('indeterminate')
d.scene.requested.emit('install')
assert not events
d.present('review', dict(name='Example',source='/long/'*20+'Example.AppImage',primaryLabel='Install',actions=['install']))
from PySide6.QtTest import QTest
QTest.keyClick(d.view,QtCore.Qt.Key.Key_Return)
assert events == ['install'], events
source = d.scene.findChild(QtCore.QObject,'packageSource')
assert source.property('truncated') and source.property('lineCount') == 1
d.scene.setProperty('reduceMotion', True)
assert not d.scene.property('motion')
d.hide()
assert not d.scene.property('active')
assert not d.windowIcon().isNull()
d.close()
ember_ui.SCENE = ember_ui.SCENE.with_name('absent.qml')
try: ember_ui.EmberDialog()
except RuntimeError: pass
else: raise AssertionError('missing scene accepted')
"""], cwd=Path(__file__).resolve().parents[1], check=True, timeout=15,
                       env=dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software'))
