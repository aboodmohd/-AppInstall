"""Bounded workers, icon validation and GUI-thread audits (M1 Task 4)."""
import os
from pathlib import Path
import subprocess
import sys
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import workers


class BoundedExecutorTests(unittest.TestCase):
    def test_runs_work_and_bounds_the_queue(self):
        pool = workers.BoundedExecutor(max_workers=1, max_pending=1)
        gate = threading.Event()
        try:
            def slow():
                gate.wait(5)
                return 'slow'
            first = pool.submit(slow)
            second = pool.submit(lambda: 'fast')
            with self.assertRaises(RuntimeError):
                pool.submit(lambda: 'overflow')
            gate.set()
            self.assertEqual(first.result(timeout=10), 'slow')
            self.assertEqual(second.result(timeout=10), 'fast')
        finally:
            gate.set() if 'gate' in dir() else None
            pool.shutdown(wait=True)

    def test_shutdown_rejects_new_work(self):
        pool = workers.BoundedExecutor(max_workers=1)
        pool.shutdown(wait=True)
        with self.assertRaises(RuntimeError):
            pool.submit(lambda: 1)


class IconValidationTests(unittest.TestCase):
    def test_malformed_icon_bytes_return_empty_not_raise(self):
        import catalog_artwork as artwork
        for payload in (b'', b'not an image', b'\x89PNG garbage', b'\xff\xd8\xff' + b'\x00' * 32):
            self.assertEqual(artwork._format(payload), '')
        oversized = b'\x89PNG\r\n\x1a\n' + b'\x00\x00\x00\rIHDR' + (5000).to_bytes(4, 'big') \
            + (5000).to_bytes(4, 'big') + b'\x08\x02\x00\x00\x00' + b'\x00' * 4
        self.assertEqual(artwork._format(oversized), '')


class GuiThreadAuditTests(unittest.TestCase):
    def test_catalog_network_calls_stay_off_the_gui_entry_path(self):
        text = (ROOT / 'manager_qml.py').read_text()
        worker = text[text.index('class CatalogWorker'):text.index('class UpdateModel')]
        self.assertIn('flathub_catalog', worker)
        self.assertIn('catalog_artwork.cache_results', worker)

    def test_update_timer_is_single_instance(self):
        text = (ROOT / 'manager_qml.py').read_text()
        self.assertEqual(text.count('self._update_timer = QtCore.QTimer(self)'), 1)
        self.assertEqual(text.count('self._update_timeout = QtCore.QTimer(self)'), 1)


if __name__ == '__main__':
    unittest.main()
