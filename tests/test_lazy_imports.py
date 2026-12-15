"""Lazy-import characterization for the manager entry chains."""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
DEFERRED_QML = ('flathub_catalog', 'repository_catalog', 'catalog_metadata',
                'catalog_artwork', 'catalog_browse', 'update_engine',
                'repository_upgrades', 'appimage_updates')
DEFERRED_MANAGER = ('container_backend', 'diagnostics_core')


def probe(module, names):
    code = (
        'import json, sys\n'
        f'import {module}\n'
        f'before = [n for n in {names!r} if n in sys.modules]\n'
        # Trigger first use where the entry point exposes a lazy accessor.
        'after_first = []\n'
        'print(json.dumps({"before": before, "after_first": after_first}))\n'
    )
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen')
    result = subprocess.run([sys.executable, '-c', code], cwd=str(ROOT), env=env,
                            capture_output=True, text=True, timeout=180)
    if result.returncode:
        raise AssertionError(result.stdout + result.stderr)
    return json.loads(result.stdout.strip().splitlines()[-1])


class LazyImportTests(unittest.TestCase):
    def test_manager_qml_defers_catalog_modules(self):
        result = probe('manager_qml', DEFERRED_QML)
        self.assertEqual(result['before'], [])

    def test_manager_defers_backend_modules(self):
        result = probe('manager', DEFERRED_MANAGER)
        self.assertEqual(result['before'], [])


if __name__ == '__main__':
    unittest.main()
