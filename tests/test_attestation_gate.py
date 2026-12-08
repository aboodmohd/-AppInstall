"""Offline tests for the exact GitHub attestation verification command."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import tools.verify_attestation as gate


class AttestationGateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.artifact = Path(self.temp.name) / 'candidate.deb'
        self.artifact.write_bytes(b'candidate')

    def test_uses_the_exact_trusted_identity(self):
        seen = []

        def runner(command, **kwargs):
            seen.append(command)
            return type('Result', (), {'returncode': 0, 'stdout': '', 'stderr': ''})()

        with patch.object(gate.shutil, 'which', return_value='/usr/bin/gh'):
            gate.verify_artifact(self.artifact, 'a' * 40, runner=runner)
        command = seen[0]
        self.assertEqual(command[1:4], ['attestation', 'verify', str(self.artifact.resolve())])
        self.assertIn('--repo', command)
        self.assertIn(gate.REPOSITORY, command)
        self.assertIn(gate.WORKFLOW, command)
        self.assertIn('a' * 40, command)
        self.assertIn(gate.SOURCE_REF, command)

    def test_release_paths_pin_every_action_to_a_commit(self):
        import re
        for name in ('release-candidate.yml', 'publication-gate-v1.10.4.yml'):
            text = (ROOT / '.github/workflows' / name).read_text()
            used = re.findall(r'uses:\s*(\S+)', text)
            self.assertTrue(used, name)
            for action in used:
                with self.subTest(workflow=name, action=action):
                    self.assertRegex(action, r'^[^@]+@[0-9a-f]{40}$')

    def test_refuses_bad_digest_missing_file_and_failed_verification(self):
        with self.assertRaisesRegex(ValueError, '40-character'):
            gate.verify_artifact(self.artifact, 'short')
        with self.assertRaisesRegex(ValueError, 'regular file'):
            gate.verify_artifact(self.temp.name, 'a' * 40)
        with patch.object(gate.shutil, 'which', return_value='/usr/bin/gh'):
            with self.assertRaisesRegex(ValueError, 'Attestation refused'):
                gate.verify_artifact(self.artifact, 'a' * 40,
                                     runner=lambda *a, **k: type('R', (), {
                                         'returncode': 1, 'stdout': '', 'stderr': 'wrong workflow'})())


if __name__ == '__main__':
    unittest.main()
