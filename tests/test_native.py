import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
spec = importlib.util.spec_from_file_location('native',Path(__file__).resolve().parents[1]/'native_backend.py')
native = importlib.util.module_from_spec(spec)
spec.loader.exec_module(native)
class NativeTests(unittest.TestCase):
    def test_distribution_routing(self):
        for release,kind,expected in [('ID=ubuntu','deb','apt-get'),('ID=fedora','rpm','dnf'),('ID=opensuse-tumbleweed','rpm','zypper')]:
            with patch.object(Path,'read_text',return_value=release):
                self.assertEqual(native.backend(kind),expected)
    def test_cachyos_rejected(self):
        with patch.object(Path,'read_text',return_value='ID=cachyos\nID_LIKE=arch'),patch.object(native.subprocess,'run') as run:
            for kind in ('deb','rpm'):
                with self.assertRaises(RuntimeError): native.backend(kind)
            run.assert_not_called()
    def _inspect(self, output_values, kind='deb'):
        with tempfile.TemporaryDirectory() as tmp:
            package = Path(tmp) / ('example.deb' if kind == 'deb' else 'example.rpm')
            package.write_bytes(b'fixture')
            with patch.object(Path, 'read_text', return_value='ID=ubuntu' if kind == 'deb' else 'ID=fedora'), \
                 patch.object(native.shutil, 'which', return_value='/usr/bin/manager'), \
                 patch.object(native, 'output', side_effect=output_values):
                return native.inspect(str(package))

    def test_native_deb_architectures(self):
        # E-F17 queries name/version/arch/host/description/installed as
        # separate dpkg-deb reads, so the mocked output sequence follows that
        # order (the old combined field blob read is gone).
        for host, package in (('amd64', 'amd64'), ('arm64', 'arm64'), ('arm64', 'all')):
            with self.subTest(host=host, package=package):
                info = self._inspect(['example', '1', package, host, 'desc', ''])
                self.assertEqual(info['name'], 'example')
                self.assertEqual(info['version'], '1')

    def test_wrong_deb_architecture_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, 'architecture'):
            self._inspect(['example', '1', 'amd64', 'arm64', 'desc', ''])

    def test_native_rpm_architectures(self):
        for host, package in (('x86_64', 'x86_64'), ('aarch64', 'aarch64'),
                              ('aarch64', 'noarch')):
            with self.subTest(host=host, package=package):
                info = self._inspect([f'example\n1-2\n{package}\nDescription',
                                      host, ''], kind='rpm')
                self.assertEqual(info['name'], 'example')
                self.assertEqual(info['version'], '1-2')

    def test_wrong_rpm_architecture_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, 'architecture'):
            self._inspect(['example\n1-2\nx86_64\nDescription', 'aarch64', ''],
                          kind='rpm')

    def test_install_arguments(self):
        # E-F9 captures the helper's output, so a successful run must report
        # returncode 0 (the old check=True path ignored the mock's return).
        with patch.object(native.shutil,'which',return_value='/usr/bin/apt-get'),patch.object(native.subprocess,'run') as run:
            run.return_value = type('Result', (), {'returncode': 0, 'stdout': '', 'stderr': ''})()
            native.install(dict(manager='apt-get',installed='',version='1',name='example',file='/tmp/space ; file.deb'))
            self.assertEqual(run.call_args.args[0],['pkexec','/usr/bin/apt-get','install','--assume-yes','--no-remove','/tmp/space ; file.deb'])

    def test_install_failure_surfaces_detail(self):
        # E-F9: a failing package manager surfaces an actionable detail instead
        # of a bare exit status.
        with patch.object(native.shutil,'which',return_value='/usr/bin/apt-get'),\
             patch.object(native.subprocess,'run') as run:
            run.return_value = type('Result', (), {
                'returncode': 100, 'stdout': '',
                'stderr': 'E: Unable to locate package example'})()
            with self.assertRaises(RuntimeError) as caught:
                native.install(dict(manager='apt-get',installed='',version='1',
                                    name='example',file='/tmp/example.deb'))
        self.assertIn('Unable to locate package', str(caught.exception))

    def test_deb_description_is_short_not_blob(self):
        # E-F17: the description is the short description, not a raw field blob.
        info = self._inspect(['example', '1', 'amd64', 'amd64',
                              '  A short description\n   continuation line', ''])
        self.assertEqual(info['description'], 'A short description')

    def test_rpm_description_is_summary_not_blob(self):
        # E-F17: the RPM description is the summary line, not the whole
        # name/version/arch/summary blob.
        info = self._inspect(['example\n1-2\nx86_64\nA handy tool\n', 'x86_64', ''],
                             kind='rpm')
        self.assertEqual(info['description'], 'A handy tool')
