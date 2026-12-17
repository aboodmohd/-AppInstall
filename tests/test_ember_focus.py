"""Regression tests for the v2.0.1 Ember focus lifecycle.

Owner physical-test finding (v2.0.1): hiding a focused Action button during a
stage transition — or shrinking the scroll body's content until it no longer
overflows — left the item as the active focus item. The reactive
``activeFocusOnTab`` binding then dropped to false while the item was focused,
and Qt warned::

    QQuickItem: Cannot set activeFocusOnTab to false once item is the
    active focus item.

Action.qml and the EmberSplit scroll body now release the active focus as they
leave the tab chain, which is the focus-lifecycle fix (it does not suppress the
warning). These tests pin that lifecycle and guard the interactions that share
it: stage transitions, keyboard navigation, the technical-details toggle, and
the failure Retry/Close actions.

Qt behaviour runs in subprocesses (the PySide6 shutdown-crash isolation pattern
used by tests/test_ember_container.py). The message-handler preamble captures
the ``qt.qml.focus`` category so any activeFocusOnTab warning fails the test.
"""
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# Prepended to every scene script: install a message handler and make sure the
# qt.qml.focus logging category (source of the activeFocusOnTab warning) is on.
_CAPTURE = '''
import os
os.environ['QT_LOGGING_RULES'] = 'qt.qml.focus=true'
from PySide6 import QtCore, QtWidgets
_warnings = []
def _handler(mode, context, message):
    _warnings.append(message)
QtCore.qInstallMessageHandler(_handler)
def _focus_warnings():
    return [w for w in _warnings if 'activeFocusOnTab' in w]
'''


class EmberFocusLifecycleTests(unittest.TestCase):
    def _run(self, body):
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software')
        proc = subprocess.run([sys.executable, '-c', _CAPTURE + body], cwd=str(ROOT),
                              capture_output=True, text=True, timeout=60, env=env)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertNotIn('Traceback', proc.stderr)

    def test_stage_transitions_release_and_restore_focus(self):
        self._run('''
import ember_ui
app = QtWidgets.QApplication([])
d = ember_ui.EmberDialog()
d.show()
app.processEvents()
primary = d.scene.findChild(QtCore.QObject, 'primary')

d.present('review', dict(name='Example', primaryLabel='Install',
                         primaryAction='install', actions=['install', 'close']))
app.processEvents()
assert primary.isVisible() and primary.hasActiveFocus(), 'review focuses primary'

d.present('installing', dict(name='Example', stageText='Working',
                             actions=[], primaryLabel=''))
app.processEvents()
assert not primary.isVisible(), 'installing hides primary'
assert not primary.hasActiveFocus(), 'focus released when primary is hidden'

d.present('success', dict(name='Example', primaryLabel='Open',
                          primaryAction='open', actions=['open', 'done']))
app.processEvents()
assert primary.isVisible() and primary.hasActiveFocus(), 'success re-focuses primary'

d.present('failure', dict(name='Example', category='c', headline='h',
                          primaryLabel='', actions=['close']))
app.processEvents()
assert not primary.hasActiveFocus(), 'focus released on the failure stage'

assert not _focus_warnings(), _focus_warnings()
''')

    def test_keyboard_navigation_tab_and_activate(self):
        self._run('''
from PySide6 import QtTest
import ember_ui
app = QtWidgets.QApplication([])
d = ember_ui.EmberDialog()
d.show()
app.processEvents()
d.present('review', dict(name='Example', primaryLabel='Install',
                         primaryAction='install', actions=['install', 'close']))
app.processEvents()
primary = d.scene.findChild(QtCore.QObject, 'primary')
secondary = d.scene.findChild(QtCore.QObject, 'secondary')
assert primary.hasActiveFocus(), 'primary starts focused'
# Tab moves the focus ring to the secondary button and back (wrap).
QtTest.QTest.keyClick(d.view, QtCore.Qt.Key.Key_Tab)
app.processEvents()
assert secondary.hasActiveFocus(), 'Tab reaches the secondary button'
QtTest.QTest.keyClick(d.view, QtCore.Qt.Key.Key_Tab)
app.processEvents()
assert primary.hasActiveFocus(), 'Tab wraps back to the primary button'
# Enter activates the focused primary button.
events = []
d.requested.connect(events.append)
QtTest.QTest.keyClick(d.view, QtCore.Qt.Key.Key_Return)
app.processEvents()
assert events == ['install'], events
assert not _focus_warnings(), _focus_warnings()
''')

    def test_technical_details_toggle(self):
        self._run('''
import ember_ui
app = QtWidgets.QApplication([])
d = ember_ui.EmberDialog()
d.show()
app.processEvents()
d.present('review', dict(name='Example', technical='detail text',
                         primaryLabel='Install', actions=['install', 'close']))
app.processEvents()
toggle = d.scene.findChild(QtCore.QObject, 'detailToggle')
assert toggle is not None and toggle.isVisible(), 'detailToggle is visible'
assert toggle.property('activeFocusOnTab'), 'detailToggle stays tab-focusable'
assert not d.scene.property('expanded'), 'details start collapsed'
toggle.clicked.emit()
app.processEvents()
assert d.scene.property('expanded'), 'toggle expands the details'
toggle.clicked.emit()
app.processEvents()
assert not d.scene.property('expanded'), 'second toggle collapses them'
assert not _focus_warnings(), _focus_warnings()
''')

    def test_failure_retry_and_close(self):
        self._run('''
from unittest.mock import patch
import container_ui as ui
app = ui.QApplication([])
with patch.object(ui.Workflow, 'work'):
    d = ui.Workflow(['--info', 'deb:example'])
retried = []
d.retry_callback = lambda: retried.append(True)
d.failure('boom')
model = d.scene.property('modelData')
assert d.scene.property('stage') == 'failure'
assert 'retry' in model['actions'] and 'close' in model['actions'], model['actions']
assert model['primaryLabel'] == 'Retry', model['primaryLabel']
d.scene.requested.emit('retry')
assert retried == [True], 'retry re-ran the stored callback'
assert d.retry_callback is None
with patch.object(d, 'reject') as reject:
    d.scene.requested.emit('close')
    reject.assert_called_once()
assert not _focus_warnings(), _focus_warnings()
''')

    def test_scroll_body_releases_focus_when_content_fits(self):
        self._run('''
import ember_ui
app = QtWidgets.QApplication([])
d = ember_ui.EmberDialog()
d.show()
app.processEvents()
d.present('review', dict(name='Example', primaryLabel='Install',
                         primaryAction='install', actions=['install', 'close']))
app.processEvents()
flick = None
for obj in d.scene.findChildren(QtCore.QObject):
    if obj.metaObject().className() == 'QQuickFlickable':
        flick = obj
        break
assert flick is not None, 'scroll body found'
# Overflow -> the scroll body joins the tab chain and can hold focus.
flick.setProperty('contentHeight', 4000)
app.processEvents()
assert flick.property('activeFocusOnTab'), 'overflowing scroll body is tab-focusable'
flick.forceActiveFocus()
app.processEvents()
assert flick.hasActiveFocus(), 'scroll body can hold focus'
# Content stops overflowing -> it leaves the tab chain -> focus must be released
# without the activeFocusOnTab warning.
flick.setProperty('contentHeight', 10)
app.processEvents()
assert not flick.hasActiveFocus(), 'focus released once the content fits'
assert not _focus_warnings(), _focus_warnings()
''')


if __name__ == '__main__':
    unittest.main()