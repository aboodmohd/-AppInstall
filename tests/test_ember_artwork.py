"""Ember artwork is delivered as a cached image, never a base64 data URI.

The scene must render the exact supplied pixels through a QML image provider
(no PNG encode, no base64 round-trip), and repeated icon lookups for the same
application must not redo the metadata inspection.
"""
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENV = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software')


class EmberArtworkTests(unittest.TestCase):
    def test_artwork_renders_through_a_cached_image(self):
        subprocess.run([sys.executable, "-c", """
from qt_compat import QtGui, QtWidgets
import ember_ui
app = QtWidgets.QApplication([])
d = ember_ui.EmberDialog()
tile = QtGui.QPixmap(344, 344)
tile.fill(QtGui.QColor('red'))
url = d.artwork_url(tile)
assert url.startswith('image://'), url
assert 'base64' not in url and 'data:' not in url, url
d.present('review', dict(name='Probe', iconSource=url,
                         actions=['done'], primaryLabel='Done'))
d.show()
for _ in range(100):
    app.processEvents()
img = d.view.grabFramebuffer()
reds = sum(1 for y in range(0, img.height(), 8) for x in range(0, img.width(), 8)
           if img.pixelColor(x, y).red() > 200 and img.pixelColor(x, y).blue() < 60)
assert reds > 0, 'artwork did not render through the image provider'
d.close()
"""], cwd=ROOT, check=True, timeout=30, env=ENV)

    def test_icon_lookup_is_cached_across_dialogs(self):
        subprocess.run([sys.executable, "-c", """
from qt_compat import QtWidgets
app = QtWidgets.QApplication([])
from result_ui import icon_pixmap_for
first = icon_pixmap_for('Probe', '', 80)
assert first is icon_pixmap_for('Probe', '', 80), 'icon lookup was repeated'
"""], cwd=ROOT, check=True, timeout=30, env=ENV)


if __name__ == '__main__':
    unittest.main()