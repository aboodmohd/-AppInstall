"""Regression tests for --container-info ID resolution and single failure dialogs.

Owner physical-test findings (v2.0.1):
- ``abood-appinstall --container-info ID`` failed for managed app IDs because
  the ID was passed to file inspection instead of being resolved through the
  container registry. The lookup must stay strictly read-only: no Engine
  construction (which would lock, resume pending exports and mark records
  needs-repair), no container start, no transaction resume.
- A single failed operation must present exactly one failure dialog with an
  operation-specific headline; the container workflow previously showed the
  Ember failure stage AND a second native FailureDialog window.

Pure-Python parts run in-process; Qt parts run in a subprocess (same isolation
pattern as tests/test_ember_container.py).
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import container_backend


class RegistryRecordLookupTests(unittest.TestCase):
    """container_backend.registry_record: strict read-only registry lookup."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.home = Path(self._tmp.name)
        self.registry_dir = self.home / '.local/share/appinstall/containers'
        self.registry = self.registry_dir / 'registry.json'
        self._env = patch.dict(os.environ, {'XDG_DATA_HOME': str(self.home / '.local/share')})
        self._env.start()
        self.addCleanup(self._env.stop)

    def _write_registry(self, data):
        self.registry_dir.mkdir(parents=True, exist_ok=True)
        self.registry.write_text(json.dumps(data))

    def test_returns_record_for_managed_id(self):
        record = {'name': 'example', 'kind': 'deb', 'version': '1.0', 'status': 'installed'}
        self._write_registry({'deb:example': record})
        self.assertEqual(container_backend.registry_record('deb:example'), record)

    def test_missing_key_returns_none(self):
        self._write_registry({'deb:example': {'name': 'example'}})
        self.assertIsNone(container_backend.registry_record('rpm:nope'))

    def test_absent_corrupt_and_malformed_registries_return_none(self):
        self.assertIsNone(container_backend.registry_record('deb:example'))
        self.registry_dir.mkdir(parents=True)
        self.registry.write_text('{not json')
        self.assertIsNone(container_backend.registry_record('deb:example'))
        self.registry.write_text('["not", "a", "dict"]')
        self.assertIsNone(container_backend.registry_record('deb:example'))
        self._write_registry({'deb:example': 'not-a-record'})
        self.assertIsNone(container_backend.registry_record('deb:example'))

    def test_lookup_never_creates_or_mutates_state(self):
        # Absent registry: nothing may be created (no Engine, no lock file,
        # no needs-repair marking, no pending-export resume).
        self.assertIsNone(container_backend.registry_record('deb:example'))
        self.assertFalse(self.registry_dir.exists())
        # Present registry: bytes and mtime must survive the lookup.
        self._write_registry({'deb:example': {'name': 'example', 'status': 'installed'}})
        before = self.registry.read_bytes()
        stat_before = self.registry.stat()
        container_backend.registry_record('deb:example')
        self.assertEqual(self.registry.read_bytes(), before)
        stat_after = self.registry.stat()
        self.assertEqual((stat_after.st_mtime_ns, stat_after.st_size),
                         (stat_before.st_mtime_ns, stat_before.st_size))
        self.assertFalse((self.registry_dir / 'operation.lock').exists())


class ContainerInfoWorkflowTests(unittest.TestCase):
    """Workflow.read() --info resolution and single-failure-dialog behavior."""

    def _run(self, script):
        proc = subprocess.run([sys.executable, '-c', script], cwd=str(ROOT),
                              capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn('Traceback', proc.stderr)

    def test_info_resolves_managed_id_through_registry_without_engine(self):
        self._run("""
import json, os, tempfile
from pathlib import Path
from unittest.mock import patch
tmp = tempfile.mkdtemp()
os.environ['XDG_DATA_HOME'] = str(Path(tmp)/'xdgdata')
registry_dir = Path(os.environ['XDG_DATA_HOME'])/'appinstall/containers'
registry_dir.mkdir(parents=True)
record = dict(name='example', application_name='Example', kind='deb', version='1.0',
              architecture='amd64', description='d', dependencies='', maintainer='',
              container='debian-apps', image='i', sha256='s', status='installed')
(registry_dir/'registry.json').write_text(json.dumps({'deb:example': record}))
before = (registry_dir/'registry.json').read_bytes()

import container_ui as ui
app = ui.QApplication([])

def no_engine(*a, **k):
    raise AssertionError('Engine must not be constructed for a read-only lookup')
def no_inspect(*a, **k):
    raise AssertionError('file inspection must not run for a registered ID')

with patch.object(ui.Workflow, 'work'):
    d = ui.Workflow(['--info', 'deb:example'])
with patch.object(ui, 'Engine', no_engine), patch.object(ui, 'inspect_package', no_inspect):
    got = d.read()
assert got == record, got
# Strictly read-only: registry bytes untouched, no lock created.
assert (registry_dir/'registry.json').read_bytes() == before
assert not (registry_dir/'operation.lock').exists()
print('PASS')
""")

    def test_info_falls_back_to_package_file_inspection(self):
        self._run("""
import os, tempfile
from pathlib import Path
from unittest.mock import patch
os.environ['XDG_DATA_HOME'] = tempfile.mkdtemp()  # empty registry
package = Path(tempfile.mkdtemp())/'some-package.deb'
package.write_bytes(b'!=<ar!>')  # inspection is mocked; only existence matters

import container_ui as ui
app = ui.QApplication([])
sentinel = {'name': 'fromfile', 'kind': 'deb', 'version': '2'}

def no_engine(*a, **k):
    raise AssertionError('Engine must not be constructed for an info lookup')
with patch.object(ui.Workflow, 'work'):
    d = ui.Workflow(['--info', str(package)])
with patch.object(ui, 'Engine', no_engine), \\
     patch.object(ui, 'inspect_package', return_value=sentinel) as inspect:
    got = d.read()
assert got is sentinel
inspect.assert_called_once_with(str(package))
print('PASS')
""")

    def test_info_unknown_id_gives_operation_specific_error(self):
        self._run("""
import os, tempfile
from unittest.mock import patch
os.environ['XDG_DATA_HOME'] = tempfile.mkdtemp()
import container_ui as ui
app = ui.QApplication([])
with patch.object(ui.Workflow, 'work'):
    d = ui.Workflow(['--info', 'deb:missing'])
try:
    d.read()
except ValueError as error:
    text = str(error)
    assert 'deb:missing' in text, text
    assert 'record' in text.lower() and 'file' in text.lower(), text
else:
    raise AssertionError('expected an error for an unknown ID')
print('PASS')
""")

    def test_container_failure_presents_exactly_one_dialog(self):
        self._run("""
from unittest.mock import patch
import container_ui as ui
app = ui.QApplication([])
with patch.object(ui.Workflow, 'work'):
    d = ui.Workflow(['--info', 'deb:example'])
with patch.object(ui.result_ui, 'FailureDialog') as second_dialog:
    d.failure('boom')
    # Exactly one failure presentation: the workflow's own Ember stage.
    second_dialog.assert_not_called()
    assert d.scene.property('stage') == 'failure'
    model = d.scene.property('modelData')
    assert model['headline'] == 'Could not show package details', model['headline']
    assert model['category'], model
    assert model['iconSource'], 'Ember artwork/fallback icon must be preserved'
    assert 'close' in model['actions']
    assert 'copy' in model['actions']
print('PASS')
""")

    def test_installation_failure_presents_exactly_one_dialog(self):
        self._run("""
from unittest.mock import Mock, patch
import install_ui_flow as flow
app = flow.QtWidgets.QApplication([])
d = flow.Installation()
d.busy = True
d.data = dict(name='X', source='/tmp/x.deb', icon='',
              iconSource=d.artwork_url(flow.icon_pixmap_for('X', '', 80)))
job = Mock()
job.error = ValueError('boom')
d.job = job
with patch.object(flow, 'FailureDialog') as second_dialog:
    d.completed()
    second_dialog.assert_not_called()
    assert d.scene.property('stage') == 'failure'
    model = d.scene.property('modelData')
    assert model['name'] == 'X'
    assert model['category']
    assert 'boom' in model['technical']
    assert model['iconSource'], 'Ember artwork/fallback icon must be preserved'
    # Copy keeps the dialog open; close dismisses it.
    with patch.object(d, 'accept') as accept:
        d.finish('copy')
        accept.assert_not_called()
        d.finish('close')
        accept.assert_called_once()
print('PASS')
""")


class FailureClassificationTests(unittest.TestCase):
    """Owner physical-test finding (v2.0.1): a lookup for a record that simply
    does not exist must not be reported as a 'Package or compatibility problem'.
    """

    def test_missing_record_is_not_a_package_problem(self):
        import container_ui
        message = 'No AppInstall record or package file named "deb:missing".'
        self.assertEqual(container_ui.classify(message), 'Record not found')
        self.assertNotEqual(container_ui.classify(message),
                            'Package or compatibility problem')

    def test_missing_record_beats_path_keywords(self):
        # A looked-up path containing e.g. "container"/"disk" must still be a
        # missing record, not a container/storage problem.
        import container_ui
        message = ('No AppInstall record or package file named '
                   '"/home/u/containers/disk-app.deb".')
        self.assertEqual(container_ui.classify(message), 'Record not found')

    def test_existing_classifications_unchanged(self):
        import container_ui
        cases = {
            'missing required host tools: podman': 'Missing backend tools',
            'permission denied': 'Permission problem',
            'network timeout while downloading': 'Network or repository problem',
            'no space left on disk': 'Not enough storage',
            'container distrobox failed': 'Container setup problem',
            'something else entirely': 'Package or compatibility problem',
        }
        for message, expected in cases.items():
            self.assertEqual(container_ui.classify(message), expected, message)


if __name__ == '__main__':
    unittest.main()