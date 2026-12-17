import subprocess
import sys
import unittest
from pathlib import Path


class Results(unittest.TestCase):
    def test_worker_results(self):
        subprocess.run([sys.executable, '-c', """
from unittest.mock import patch
import install_ui_flow as flow
app = flow.QtWidgets.QApplication([])
app.setQuitOnLastWindowClosed(False)
data = dict(name='Example',icon='')
for outcome, title, stage in [
    (dict(kind='flatpakrepo',remote='example'), 'Repository added.', 'success'),
    (dict(kind='flatpakref',already_installed=True), 'Already installed.', 'success'),
    (dict(kind='flatpak',warnings=['No export']), 'Installed, but launcher integration failed.', 'failure')]:
    window = flow.Installation()
    timer = flow.QtCore.QTimer()
    seen = []
    def check():
        if window.busy:
            window.reject()
            assert not window.close()
        else:
            seen.append((window.scene.findChild(flow.QtCore.QObject,'headline').property('text'),
                         window.scene.property('stage')))
            window.scene.requested.emit('open')
            window.scene.requested.emit('done')
    timer.timeout.connect(check)
    timer.start(10)
    with patch.object(flow.subprocess, 'Popen') as launch:
        assert window.run(data, lambda:outcome, True) == 0
        launch.assert_not_called()
    timer.stop()
    assert seen == [(title,stage)], seen
def fail():
    raise flow.engine.VerificationError('Could not verify.')
# Owner physical-test regression (v2.0.1 finding 3): exactly one failure
# dialog per failed operation. The installation window itself becomes the
# Ember failure stage; no second FailureDialog window may be constructed.
window = flow.Installation()
timer = flow.QtCore.QTimer()
seen = []
def check():
    if window.busy or seen:
        return
    seen.append((window.scene.property('stage'),
                 window.scene.findChild(flow.QtCore.QObject,'headline').property('text')))
    window.scene.requested.emit('close')
timer.timeout.connect(check)
timer.start(10)
with patch.object(flow,'FailureDialog') as failure:
    assert window.run(data, fail, False) == 1
    failure.assert_not_called()
    model = window.scene.property('modelData')
    assert model['name'] == 'Example'
    assert model['category']
    assert 'Could not verify' in model['technical']
    assert 'close' in model['actions']
timer.stop()
assert seen == [('failure', 'Example could not be installed')], seen
"""], cwd=Path(__file__).resolve().parents[1], check=True, timeout=20)
