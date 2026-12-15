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

    def test_existing_public_directory_is_never_chmodded(self):
        with tempfile.TemporaryDirectory() as tmp:
            existing = Path(tmp) / 'shared'
            existing.mkdir(mode=0o755)
            existing.chmod(0o755)
            with self.assertRaises(OSError):
                staging._validate_candidate(existing)
            self.assertEqual(existing.stat().st_mode & 0o077, 0o055)

    def test_missing_nested_directory_is_created_private(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'a' / 'b' / 'staging'
            staging._validate_candidate(target)
            self.assertEqual(target.stat().st_mode & 0o077, 0)
            self.assertEqual((target.parent.parent).stat().st_mode & 0o077, 0)

    def test_symlink_candidate_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'real'
            target.mkdir(mode=0o700)
            link = Path(tmp) / 'link'
            link.symlink_to(target, target_is_directory=True)
            with self.assertRaises(OSError):
                staging._validate_candidate(link)

    def test_staging_root_returns_existing_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = staging.staging_root(Path(tmp) / 'stage', minimum_free=0)
            self.assertTrue(root.is_dir())


if __name__ == '__main__':
    unittest.main()
