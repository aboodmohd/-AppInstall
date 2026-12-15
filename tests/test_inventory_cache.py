"""Inventory cache invalidation: hash-safe and never a mutation authority."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import manager


class InventoryCacheTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='appinstall-cache-')
        self.addCleanup(self.temp.cleanup)
        self.data = Path(self.temp.name) / 'data'
        self.desktop = self.data / 'applications' / 'appinstall-x.desktop'
        self.desktop.parent.mkdir(parents=True)
        self.desktop.write_text('[Desktop Entry]\nType=Application\nName=Cache App\nExec=/bin/true\n')
        self.registry = self.data / 'appinstall' / 'launchers.json'
        self.registry.parent.mkdir(parents=True)
        record = {'key': 'appimage:cachetest', 'name': 'Cache App', 'format': 'appimage',
                  'desktop': str(self.desktop), 'command': '/bin/true',
                  'desktop_hash': hashlib.sha256(self.desktop.read_bytes()).hexdigest()}
        self.registry.write_text(json.dumps({'appimage:cachetest': record}))
        self.env = patch.dict(os.environ, {'XDG_DATA_HOME': str(self.data)})
        self.env.start()
        self.addCleanup(self.env.stop)
        manager._inventory_cache.clear()
        manager._registry_cache.clear()
        self.addCleanup(manager._inventory_cache.clear)
        self.addCleanup(manager._registry_cache.clear)

    def test_repeat_load_is_cached_and_copied(self):
        first = manager.load_inventory_cached()
        first[0]['name'] = 'Mutated'
        second = manager.load_inventory_cached()
        self.assertEqual(second[0]['name'], 'Cache App')

    def test_desktop_hash_change_invalidates(self):
        manager.load_inventory_cached()
        self.desktop.write_text('[Desktop Entry]\nType=Application\nName=Renamed\nExec=/bin/true\n')
        apps = manager.load_inventory_cached()
        self.assertEqual(len(apps), 1)

    def test_registry_change_invalidates(self):
        manager.load_inventory_cached()
        record = json.loads(self.registry.read_text())['appimage:cachetest']
        record['name'] = 'Renamed App'
        self.registry.write_text(json.dumps({'appimage:cachetest': record}))
        apps = manager.load_inventory_cached()
        self.assertEqual(apps[0]['name'], 'Renamed App')

    def test_corrupt_registry_is_not_cached_as_valid(self):
        manager.load_inventory_cached()
        self.registry.write_text('{broken')
        self.assertEqual(manager.load_inventory_cached(), [])


if __name__ == '__main__':
    unittest.main()
