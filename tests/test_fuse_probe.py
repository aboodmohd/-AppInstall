"""Passive FUSE compatibility detection: classification, safety and strategy."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import fuse_probe


def device(**overrides):
    values = {
        'device_path': '/dev/fuse', 'device_exists': True, 'device_state': 'ok',
        'kernel_fuse': True, 'fusermount': '/usr/bin/fusermount',
        'fusermount3': '', 'helper_setuid': True, 'libfuse2': True,
        'libfuse3': False, 'unprivileged_userns': '15000',
    }
    values.update(overrides)
    return values


class RuntimeTypeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def image(self, header):
        path = self.root / 'probe.AppImage'
        path.write_bytes(header + b'\0' * 64)
        return path

    def test_type2_is_supported(self):
        self.assertEqual(fuse_probe.runtime_type(
            self.image(b'\x7fELF\x02\x01\x01\x00' + b'AI\x02')), 'type2')

    def test_type1_and_unknown_are_not_supported_strategies(self):
        self.assertEqual(fuse_probe.runtime_type(
            self.image(b'\x7fELF\x02\x01\x01\x00' + b'AI\x01')), 'type1')
        self.assertEqual(fuse_probe.runtime_type(
            self.image(b'\x7fELF\x02\x01\x01\x00' + b'AI\x09')), 'unknown')

    def test_non_elf_and_not_appimage(self):
        self.assertEqual(fuse_probe.runtime_type(self.image(b'#!/bin/sh\n')), 'not-elf')
        self.assertEqual(fuse_probe.runtime_type(
            self.image(b'\x7fELF\x02\x01\x01\x00' + b'XX\x02')), 'not-appimage')

    def test_unreadable_is_reported_not_raised(self):
        self.assertEqual(fuse_probe.runtime_type(self.root / 'missing'), 'unreadable')


class VerdictTests(unittest.TestCase):
    def verdict(self, path=None, **overrides):
        with patch.object(fuse_probe, 'facts', return_value=device(**overrides)):
            return fuse_probe.assess(path)

    def test_compatible_requires_every_prerequisite(self):
        result = self.verdict()
        self.assertEqual(result['verdict'], 'fuse2-compatible')
        self.assertEqual(result['strategy'], 'fuse')
        self.assertTrue(result['passive'])
        self.assertFalse(result['verified_by_execution'])
        self.assertIn('passive', result['reason'])

    def test_missing_device(self):
        self.assertEqual(self.verdict(device_exists=False, device_state='missing')['verdict'],
                         'fuse-device-missing')

    def test_inaccessible_device(self):
        result = self.verdict(device_state='inaccessible', helper_setuid=False)
        self.assertEqual(result['verdict'], 'fuse-device-inaccessible')
        self.assertIn('read/write', result['reason'])

    def test_kernel_without_fuse(self):
        self.assertEqual(self.verdict(kernel_fuse=False)['verdict'], 'fuse-kernel-unsupported')

    def test_missing_libfuse2_without_fuse3(self):
        self.assertEqual(self.verdict(libfuse2=False)['verdict'], 'fuse2-library-missing')

    def test_fuse3_only_environment(self):
        result = self.verdict(libfuse2=False, libfuse3=True, fusermount3='/usr/bin/fusermount3')
        self.assertEqual(result['verdict'], 'fuse3-only')
        self.assertIn('FUSE 2', result['reason'])

    def test_missing_fusermount(self):
        self.assertEqual(self.verdict(fusermount='', fusermount3='')['verdict'],
                         'fusermount-missing')

    def test_inaccessible_device_without_setuid_helper_blocks(self):
        self.assertEqual(self.verdict(device_state='inaccessible',
                                      helper_setuid=False)['verdict'],
                         'fuse-device-inaccessible')

    def test_setuid_helper_can_open_an_inaccessible_device(self):
        result = self.verdict(device_state='inaccessible', helper_setuid=True)
        self.assertEqual(result['verdict'], 'fuse2-compatible')

    def test_device_presence_alone_is_not_compatible(self):
        result = self.verdict(libfuse2=False)
        self.assertFalse(result['compatible'])
        self.assertNotEqual(result['verdict'], 'fuse2-compatible')

    def test_assessment_never_executes_the_appimage(self):
        with tempfile.TemporaryDirectory() as folder:
            image = Path(folder) / 'app.AppImage'
            image.write_bytes(b'\x7fELF\x02\x01\x01\x00' + b'AI\x02' + b'\0' * 64)
            with patch.object(fuse_probe, 'facts', return_value=device()), \
                    patch.object(fuse_probe, '_can_extract', return_value=True), \
                    patch('subprocess.run') as run:
                fuse_probe.assess(image)
                fuse_probe.assess(image)
        called = [str(call) for call in run.call_args_list]
        self.assertFalse(any(str(image) in call for call in called), called)


class LibraryLookupTests(unittest.TestCase):
    def test_real_fuse_sonames_are_matched(self):
        output = ('\tlibfuse.so.2 (libc6,x86-64) => /usr/lib/libfuse.so.2\n'
                  '\tlibfuse3.so.4 (libc6,x86-64) => /usr/lib/libfuse3.so.4\n')
        completed = subprocess.CompletedProcess([], 0, output, '')
        with patch('subprocess.run', return_value=completed), \
                patch.object(fuse_probe.shutil, 'which', return_value='/usr/bin/ldconfig'), \
                patch.object(Path, 'glob', return_value=iter(())):
            self.assertTrue(fuse_probe._library_found('libfuse.so.2'))
            self.assertTrue(fuse_probe._library_found('libfuse3.so'))
            self.assertFalse(fuse_probe._library_found('libfuse.so.3'))


class StrategyTests(unittest.TestCase):
    def strategy(self, path, can_extract, **overrides):
        with patch.object(fuse_probe, 'facts', return_value=device(**overrides)), \
                patch.object(fuse_probe, '_can_extract', return_value=can_extract):
            return fuse_probe.assess(path)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.image = Path(self.temp.name) / 'app.AppImage'
        self.image.write_bytes(b'\x7fELF\x02\x01\x01\x00' + b'AI\x02' + b'\0' * 64)

    def test_incompatible_with_extractable_payload_recommends_extract(self):
        result = self.strategy(self.image, True, device_exists=False, device_state='missing')
        self.assertEqual(result['strategy'], 'extract')
        self.assertEqual(result['verdict'], 'fuse-device-missing')

    def test_incompatible_without_extraction_refuses(self):
        result = self.strategy(self.image, False, libfuse2=False)
        self.assertEqual(result['strategy'], 'refuse')

    def test_unsupported_runtime_refuses_even_when_extractable(self):
        self.image.write_bytes(b'\x7fELF\x02\x01\x01\x00' + b'AI\x01' + b'\0' * 64)
        result = self.strategy(self.image, True)
        self.assertEqual(result['verdict'], 'unsupported-runtime')
        self.assertEqual(result['strategy'], 'refuse')


class CliTests(unittest.TestCase):
    def test_strategy_and_json_exit_codes(self):
        with patch.object(fuse_probe, 'facts', return_value=device()):
            self.assertEqual(fuse_probe.main(['--strategy']), 0)
            self.assertEqual(fuse_probe.main(['--json']), 0)

    def test_incompatible_exit_code_is_two_when_extractable(self):
        with tempfile.TemporaryDirectory() as folder:
            image = Path(folder) / 'app.AppImage'
            image.write_bytes(b'\x7fELF\x02\x01\x01\x00' + b'AI\x02' + b'\0' * 64)
            with patch.object(fuse_probe, 'facts', return_value=device(libfuse2=False)), \
                    patch.object(fuse_probe, '_can_extract', return_value=True):
                self.assertEqual(fuse_probe.main([str(image), '--strategy']), 2)

    def test_symlink_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / 'real.AppImage'
            target.write_bytes(b'\x7fELF')
            link = Path(folder) / 'link.AppImage'
            link.symlink_to(target)
            self.assertEqual(fuse_probe.main([str(link)]), 3)

    def test_cli_fuse_status_dispatch_is_read_only(self):
        result = subprocess.run(['bash', str(ROOT / 'appinstall'), '--fuse-status'],
                                capture_output=True, text=True, timeout=30)
        # 0 = FUSE prerequisites found, 3 = refused (e.g. no /dev/fuse on CI).
        self.assertIn(result.returncode, (0, 3), result.stderr)
        self.assertIn('FUSE verdict:', result.stdout)
        self.assertIn('passive', result.stdout)
        if result.returncode == 0:
            self.assertIn('fuse2-compatible', result.stdout)
        else:
            self.assertNotIn('fuse2-compatible', result.stdout)
        help_text = subprocess.run(['bash', str(ROOT / 'appinstall'), '--help'],
                                   capture_output=True, text=True, timeout=30).stdout
        self.assertIn('--fuse-status', help_text)

    def test_report_is_human_readable(self):
        with patch.object(fuse_probe, 'facts', return_value=device()):
            with patch('builtins.print') as printed:
                fuse_probe.main(['--report'])
        text = '\n'.join(str(call.args[0]) for call in printed.call_args_list if call.args)
        self.assertIn('FUSE verdict: fuse2-compatible', text)
        self.assertIn('Recommended strategy: fuse', text)


class DeviceStateTests(unittest.TestCase):
    def test_permission_error_is_inaccessible(self):
        with patch.object(fuse_probe.os, 'open', side_effect=PermissionError):
            self.assertEqual(fuse_probe._device_state('/dev/fuse'), 'inaccessible')

    def test_other_oserror_is_unusable(self):
        with patch.object(fuse_probe.os, 'open', side_effect=OSError(5, 'input/output error')):
            self.assertEqual(fuse_probe._device_state('/dev/fuse'), 'unusable')

    def test_successful_open_is_closed(self):
        with patch.object(fuse_probe.os, 'open', return_value=9) as opened, \
                patch.object(fuse_probe.os, 'close') as closed:
            self.assertEqual(fuse_probe._device_state('/dev/fuse'), 'ok')
        closed.assert_called_once_with(9)


class JsonContractTests(unittest.TestCase):
    def test_json_is_stable_and_has_no_execution_claim(self):
        with patch.object(fuse_probe, 'facts', return_value=device()):
            result = fuse_probe.assess()
        encoded = json.loads(json.dumps(result, sort_keys=True))
        self.assertEqual(encoded['schema'], 1)
        self.assertFalse(encoded['verified_by_execution'])
        self.assertEqual(set(encoded['facts']), {
            'device_path', 'device_exists', 'device_state', 'kernel_fuse',
            'fusermount', 'fusermount3', 'helper_setuid', 'libfuse2', 'libfuse3',
            'unprivileged_userns'})


if __name__ == '__main__':
    unittest.main()
