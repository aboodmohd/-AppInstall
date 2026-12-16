import subprocess
import sys
import unittest
from pathlib import Path


class ContainerScene(unittest.TestCase):
    def test_close_during_job_and_unverified_record(self):
        subprocess.run([sys.executable, '-c', """
from unittest.mock import patch, Mock
import container_ui as ui
app = ui.QApplication([])
with patch.object(ui.Workflow, 'work'):
    d = ui.Workflow(['x.deb'])
assert d.batch_result == 75
d.engine = Mock()
d.jobs = [Mock()]
d.reject()
d.engine.close.assert_not_called()
d.jobs.clear()
with patch.object(ui.result_ui, 'SuccessDialog') as success, patch.object(ui.result_ui,'FailureDialog'):
    d.installed(dict(name='x',kind='deb',version='1', status='needs-repair'))
    success.assert_not_called()
    assert d.batch_result == 1
    d.installed(dict(name='x',kind='deb',version='1', status='installed'))
    assert d.batch_result == 0
    d.failure('export failed')
    assert d.batch_result == 0
f=ui.result_ui.FailureDialog('x','network',technical='offline')
assert f.scene.property('stage')=='failure'
assert 'offline' in f.details
"""], cwd=Path(__file__).resolve().parents[1], check=True, timeout=12)
