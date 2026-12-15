"""Deterministic checks for the KDE Plasma acceptance tooling.

These tests never open a real window and never mutate the live session. Two
tests call the probe's read-only ``collect()``, which queries the host; the
rest exercise parsing and safety behavior in disposable directories.
Owner-confirmed visual checks are deliberately not simulated as passes.
"""
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

spec = importlib.util.spec_from_file_location('desktop_probe', ROOT / 'tools/desktop_probe.py')
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)

ACCEPTANCE = ROOT / 'tools/ci_desktop_acceptance_kde.sh'


class ScaleParsingTests(unittest.TestCase):
    def test_reads_scale_and_output_name_through_ansi_colors(self):
        text = ('\x1b[01;32mOutput: \x1b[0;0m1 eDP-1 uuid\n'
                '\t\x1b[01;32menabled\x1b[0;0m\n'
                '\t\x1b[01;33mGeometry: \x1b[0;0m0,0 1440x900\n'
                '\t\x1b[01;33mScale: \x1b[0;0m1\n')
        self.assertEqual(probe.parse_scale(text), [('eDP-1', 1.0)])

    def test_fractional_scaling_is_preserved(self):
        text = 'Output: 1 DP-2 x\n\tScale: 1.5\nOutput: 2 HDMI-A-1 y\n\tScale: 2\n'
        self.assertEqual(probe.parse_scale(text), [('DP-2', 1.5), ('HDMI-A-1', 2.0)])

    def test_empty_or_malformed_output_is_not_a_scale(self):
        self.assertEqual(probe.parse_scale(''), [])
        self.assertEqual(probe.parse_scale('Scale: 2\n'), [])
        # A malformed token must not abort evidence collection.
        self.assertEqual(probe.parse_scale('Output: 1 eDP-1 x\n\tScale: 1.2.3\n'), [])


class EvidenceSafetyTests(unittest.TestCase):
    def test_owner_checks_are_never_reported_as_automated(self):
        evidence = probe.collect()
        self.assertEqual(evidence['requires_owner_confirmation'], list(probe.OWNER_CHECKS))
        self.assertTrue(evidence['requires_owner_confirmation'])
        self.assertIn('not equivalent to a real Plasma desktop',
                      ' '.join(evidence['limitations']))

    def test_fuse_detection_never_claims_execution(self):
        with patch.object(Path, 'exists', return_value=False):
            state = probe.fuse_state()
        self.assertFalse(state['genuine_execution_tested'])
        self.assertIn('kernel_fuse_registered', state)

    def test_environment_secrets_do_not_reach_the_evidence(self):
        with patch.dict(os.environ, {'GH_TOKEN': 'secret-token-value',
                                    'XDG_CURRENT_DESKTOP': 'KDE'}):
            evidence = probe.collect()
        self.assertNotIn('secret-token-value', json.dumps(evidence))
        self.assertEqual(evidence['session']['desktop'], 'KDE')

    def test_corrupt_launcher_registry_is_reported_not_raised(self):
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder) / 'data'
            (data / 'appinstall').mkdir(parents=True)
            (data / 'applications').mkdir()
            (data / 'appinstall/launchers.json').write_text('{not json')
            with patch.dict(os.environ, {'XDG_DATA_HOME': str(data)}):
                state = probe.launcher_state()
        self.assertEqual(state['registry_entries'], 0)
        self.assertEqual(state['managed_desktop_entries'], 0)

    def test_symlinked_registry_is_not_followed(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            data = root / 'data'
            (data / 'appinstall').mkdir(parents=True)
            (data / 'applications').mkdir()
            outside = root / 'outside.json'
            outside.write_text('{"k": {"format": "appimage"}}')
            (data / 'appinstall/launchers.json').symlink_to(outside)
            with patch.dict(os.environ, {'XDG_DATA_HOME': str(data)}):
                state = probe.launcher_state()
        self.assertEqual(state['registry_entries'], 0)

    def test_missing_system_files_degrade_to_partial_evidence(self):
        original = Path.read_text
        missing = {'/etc/os-release', 'index.theme'}

        def read_text(self, *args, **kwargs):
            if self.name in missing:
                raise OSError('simulated missing file')
            return original(self, *args, **kwargs)

        with patch.object(Path, 'read_text', read_text):
            evidence = probe.collect()
            theme = probe.theme_state()
        self.assertIn('os_release', evidence)
        self.assertEqual(theme['icon_inherits'], [])

    def test_kreadconfig5_is_used_when_plasma5_is_installed(self):
        with patch.object(probe.shutil, 'which', side_effect=lambda name: '/usr/bin/' + name if name == 'kreadconfig5' else None):
            with patch.object(probe, 'command', return_value='value') as command:
                self.assertEqual(probe.kde_config('kdeglobals', 'Icons', 'Theme'), 'value')
        command.assert_called_once_with(['kreadconfig5', '--file', 'kdeglobals',
                                        '--group', 'Icons', '--key', 'Theme'])

    def test_missing_notification_service_is_not_a_false_pass(self):
        with patch.object(probe.shutil, 'which', return_value=None):
            state = probe.service_state()
        self.assertFalse(state['notifications_available'])

    def test_probe_imports_when_gi_lacks_atspi_support(self):
        # Some environments expose a partial ``gi`` module without
        # require_version; the probe must degrade to Atspi = None instead.
        spec_without_atspi = importlib.util.spec_from_file_location(
            'desktop_probe_without_atspi', ROOT / 'tools/desktop_probe.py')
        module = importlib.util.module_from_spec(spec_without_atspi)
        with patch.dict(sys.modules, {'gi': types.ModuleType('gi')}):
            spec_without_atspi.loader.exec_module(module)
        self.assertIsNone(module.Atspi)
        self.assertTrue(callable(module.walk))

    def test_evidence_mode_writes_valid_json(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / 'evidence.json'
            subprocess.run([sys.executable, str(ROOT / 'tools/desktop_probe.py'),
                            '--evidence', '--output', str(output)],
                           check=True, capture_output=True, text=True,
                           env=dict(os.environ,
                                    XDG_DATA_HOME=str(Path(folder) / 'data'),
                                    XDG_CONFIG_HOME=str(Path(folder) / 'config'),
                                    HOME=str(Path(folder) / 'home')))
            evidence = json.loads(output.read_text())
        self.assertEqual(evidence['schema'], 1)
        self.assertIn('timestamp', evidence)
        self.assertIn('mime', evidence)


class AcceptanceScriptSafetyTests(unittest.TestCase):
    def test_refuses_a_non_kde_session(self):
        result = subprocess.run(['bash', str(ACCEPTANCE), '--no-screenshot'],
                                capture_output=True, text=True,
                                env=dict(os.environ, XDG_CURRENT_DESKTOP='GNOME'))
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn('only in a KDE Plasma session', result.stderr)

    def test_acceptance_tools_are_non_destructive(self):
        probe_text = (ROOT / 'tools/desktop_probe.py').read_text()
        for text in (ACCEPTANCE.read_text(), probe_text):
            for forbidden in (r'\bpacman\s+-S\b', r'\bapt(-get)?\s+install\b',
                              r'\bdnf\s+install\b', r'\bsystemctl\s+(reboot|poweroff|suspend)\b',
                              r'\bloginctl\s+(terminate|kill|suspend|hibernate|lock)\b',
                              r'kscreen-doctor[^\n\']*\.(?:scale|mode|enable|disable)',
                              r'\bkwriteconfig', r'\bqdbus[^\n]*\b(activateWindow|toggleDisplay)\b'):
                self.assertIsNone(re.search(forbidden, text), forbidden)
        self.assertIn('--no-screenshot', ACCEPTANCE.read_text())
        # Subprocesses stay bounded.
        self.assertIn('def command(args, timeout=10)', probe_text)

    def test_evidence_option_requires_a_value(self):
        for args in (['--evidence'], ['--evidence', '--no-screenshot']):
            with self.subTest(args=args):
                try:
                    result = subprocess.run(['bash', str(ACCEPTANCE), *args],
                                            capture_output=True, text=True, timeout=10,
                                            env=dict(os.environ, XDG_CURRENT_DESKTOP='KDE'))
                except subprocess.TimeoutExpired:
                    self.fail('argument parsing looped forever')
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn('--evidence needs a directory', result.stderr)

    def test_nine_mime_types_are_consistent_across_sources(self):
        expected = set(probe.MIME_TYPES)
        self.assertEqual(len(probe.MIME_TYPES), 14)
        integration = (ROOT / 'integration.py').read_text()
        self.assertIn("mimes = [", integration)
        for mime in expected:
            self.assertIn(mime, integration)
        installer = (ROOT / 'install.sh').read_text()
        mime_block = installer.split('MIME_TYPES=(', 1)[1].split(')', 1)[0]
        self.assertEqual(set(re.findall(r'application/[\w.+-]+', mime_block)), expected)
        desktop = (ROOT / 'io.github.aboodmohd.AppInstall.desktop').read_text()
        line = next(l for l in desktop.splitlines() if l.startswith('MimeType='))
        self.assertEqual({m for m in line.split('=', 1)[1].split(';') if m}, expected)

    def test_atspi_helpers_stay_importable_for_existing_tools(self):
        self.assertTrue(callable(probe.walk))
        for tool in ('kde_search.py', 'monitor_ui_drive.py', 'drive_test_workflow.py'):
            text = (ROOT / 'tools' / tool).read_text()
            self.assertIn('from desktop_probe import', text)


if __name__ == '__main__':
    unittest.main()
