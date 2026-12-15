"""Staging selection: RAM-backed tmpfs detection and free-space reserve."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import staging


class StagingTests(unittest.TestCase):
    def test_filesystem_type_reporting(self):
        self.assertIn(staging.filesystem_type('/'), ('ext4', 'btrfs', 'xfs', 'overlay', ''))
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIn(staging.filesystem_type(Path(tmp)), ('tmpfs', 'overlay', 'ext4', 'btrfs', 'xfs', ''))

    def test_ram_backed_tmp_is_detected_from_mounts(self):
        mounts = [('/tmp', 'tmpfs'), ('/', 'btrfs')]
        with patch.object(staging, '_mounts', return_value=mounts):
            self.assertTrue(staging.is_ram_backed('/tmp/x'))
            self.assertFalse(staging.is_ram_backed('/home/x'))
            self.assertFalse(staging.is_ram_backed('/tmp2/x'))

    def test_ram_backed_preferred_candidate_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(staging, '_mounts',
                               return_value=[(str(Path(tmp)), 'tmpfs'), ('/', 'btrfs')]),                  patch.dict(os.environ, {'XDG_STATE_HOME': str(Path(tmp) / 'state')}):
                with patch.object(staging, 'filesystem_type', return_value='tmpfs'):
                    with self.assertRaises(OSError):
                        staging.staging_root(Path(tmp) / 'ram', minimum_free=0)

    def test_staging_root_respects_free_space_reserve(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(OSError):
                staging.staging_root(Path(tmp), minimum_free=10**18)

    def test_staging_root_returns_existing_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = staging.staging_root(Path(tmp) / 'stage', minimum_free=0)
            self.assertTrue(root.is_dir())


if __name__ == '__main__':
    unittest.main()
