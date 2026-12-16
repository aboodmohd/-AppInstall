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
with patch.object(flow,'FailureDialog') as failure:
    assert flow.Installation().run(data,fail,False) == 1
    failure.assert_called_once()
"""], cwd=Path(__file__).resolve().parents[1], check=True, timeout=20)
