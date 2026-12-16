"""M5 redesign robustness: long names, missing icons, small screens,
scaling, light/dark rendering of the redesigned dialogs (offscreen)."""
import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(ROOT))

from qt_compat import QtCore, QtWidgets
import confirm as confirm_module
import result_ui
import ui_style


def _app():
    existing = QtWidgets.QApplication.instance()
    if existing is None:
        existing = QtWidgets.QApplication(sys.argv[:1])
        ui_style.apply_theme(existing, 'auto')
    return existing


class RedesignRobustnessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = _app()

    def _review(self, name='Probe', icon='', kind='appimage'):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'probe.bin'
            target.write_bytes(b'x' * 2048)
            window = confirm_module.review_window(
                target, kind, {'appid': ''}, name,
                'A description that keeps going and going to exercise wrapping '
                'in narrow windows and at large scale factors.',
                icon, 'details for tests')
            window.show()
            self.app.processEvents()
            try:
                return window.objectName(), window.minimumWidth(), \
                    window.size().width()
            finally:
                window.close()
                window.deleteLater()

    def test_long_name_and_missing_icon_render(self):
        long_name = 'A Very Long Application Name That Keeps Going On And On'
        obj, min_w, shown_w = self._review(name=long_name)
        self.assertEqual(obj, 'packageReviewDialog')
        self.assertLessEqual(min_w, shown_w)

    def test_missing_icon_uses_letter_tile(self):
        window_icon = None
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'probe.bin'
            target.write_bytes(b'x')
            window = confirm_module.review_window(
                target, 'flatpakref', {'appid': 'io.example.NoSuchApp'},
                'No Icon App', 'desc', '', '')
            labels = window.findChildren(QtWidgets.QLabel)
            icons = [w for w in labels if w.objectName() == 'appIcon']
            self.assertEqual(len(icons), 1)
            pixmap = icons[0].pixmap()
            self.assertFalse(pixmap.isNull())
            self.assertGreater(pixmap.width(), 32)
            window.close(); window.deleteLater()

    def test_small_screen_minimum_width_is_sane(self):
        obj, min_w, _shown = self._review(name='Small Screen App')
        self.assertLessEqual(min_w, 560)

    def test_buttons_and_accessibility(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'probe.bin'
            target.write_bytes(b'x')
            window = confirm_module.review_window(
                target, 'deb', {'appid': ''}, 'Deb App', 'desc', '', '{}')
            texts = {b.text() for b in window.findChildren(QtWidgets.QPushButton)}
            self.assertTrue(any('Install' in t for t in texts))
            self.assertTrue(any('Cancel' in t for t in texts))
            install = window.findChild(QtWidgets.QPushButton, '')
            toggles = window.findChildren(QtWidgets.QToolButton)
            self.assertTrue(any(t.objectName() == 'detailToggle' for t in toggles))
            window.close(); window.deleteLater()

    def test_result_dialogs_render(self):
        success = result_ui.SuccessDialog('Probe App', 'done', open_action=lambda: None)
        self.assertEqual(success.windowTitle(), 'AppInstall — Installation Complete')
        failure = result_ui.FailureDialog('Probe App', 'network',
                                          'Could not download.', 'HTTP 503',
                                          logs='log line')
        titles = {w.objectName() for w in failure.findChildren(QtWidgets.QLabel)}
        self.assertIn('failure-headline', titles)
        toggles = [t for t in failure.findChildren(QtWidgets.QToolButton)
                   if t.objectName() == 'detailToggle']
        self.assertEqual(len(toggles), 1)
        self.assertFalse(toggles[0].isChecked())
        success.close(); success.deleteLater()
        failure.close(); failure.deleteLater()

    def test_progress_panel_honest_modes(self):
        panel = result_ui.ProgressPanel()
        panel.start('Downloading', fraction=0.25)
        self.assertEqual(panel.bar.value(), 25)
        self.assertFalse(panel.bar.isHidden())
        panel.set_fraction(None)
        self.assertEqual(panel.bar.maximum(), 0)  # indeterminate busy bar
        panel.stop()
        self.assertTrue(panel.bar.isHidden())
        self.assertEqual(panel.stage_label.text(), '')
        panel.deleteLater()

    def test_dark_and_light_stylesheets_apply(self):
        from qt_compat import QtGui
        for theme in ('light', 'dark'):
            app = QtWidgets.QApplication.instance()
            ui_style.apply_theme(app, theme)
            with tempfile.TemporaryDirectory() as tmp:
                target = Path(tmp) / 'probe.bin'
                target.write_bytes(b'x')
                window = confirm_module.review_window(
                    target, 'appimage', {'appid': ''}, 'Themed App', 'd', '', '')
                self.assertTrue(window.styleSheet())
                self.assertIn('warningBanner', window.styleSheet())
                window.close(); window.deleteLater()
        ui_style.apply_theme(app, 'auto')


if __name__ == '__main__':
    unittest.main()
