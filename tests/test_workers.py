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


class DeadlineAndDedupTests(unittest.TestCase):
    def test_duplicate_key_shares_one_future(self):
        pool = workers.BoundedExecutor(max_workers=1)
        try:
            calls = []
            gate = threading.Event()
            def work():
                calls.append(1)
                gate.wait(10)
                return 'x'
            first = pool.submit(work, key='same')
            second = pool.submit(work, key='same')
            self.assertIs(first, second)
            gate.set()
            self.assertEqual(first.result(timeout=10), 'x')
            self.assertEqual(calls, [1])
        finally:
            pool.shutdown(wait=True)

    def test_timeout_does_not_kill_the_thread(self):
        pool = workers.BoundedExecutor(max_workers=1)
        gate = threading.Event()
        try:
            def slow():
                gate.wait(10)
                return 'done'
            future = pool.submit(slow)
            with self.assertRaises(TimeoutError):
                future.result(timeout=0.3)
            self.assertFalse(future.done())
            gate.set()
            self.assertEqual(future.result(timeout=10), 'done')
        finally:
            gate.set()
            pool.shutdown(wait=True)

    def test_cancelled_queued_work_releases_slot_exactly_once(self):
        pool = workers.BoundedExecutor(max_workers=1, max_pending=1)
        gate = threading.Event()
        try:
            running = pool.submit(lambda: gate.wait(10))
            queued = pool.submit(lambda: 'never', key='q')
            with self.assertRaises(RuntimeError):
                pool.submit(lambda: 'overflow')
            self.assertTrue(pool.cancel_key('q'))
            self.assertTrue(queued.cancelled())
            # The cancelled slot must be reusable immediately...
            replacement = pool.submit(lambda: 'replacement', key='r')
            gate.set()
            self.assertEqual(running.result(timeout=10), True)
            self.assertEqual(replacement.result(timeout=10), 'replacement')
            # ...exactly once: no double release can mint extra capacity.
            pool2_check = pool.submit(lambda: 'after')
            self.assertEqual(pool2_check.result(timeout=10), 'after')
        finally:
            gate.set()
            pool.shutdown(wait=True)

    def test_older_finish_cannot_evict_newer_dedup_entry(self):
        pool = workers.BoundedExecutor(max_workers=2, max_pending=4)
        gate = threading.Event()
        try:
            old = pool.submit(lambda: 'old', key='k')
            self.assertEqual(old.result(timeout=10), 'old')
            def new_work():
                gate.wait(10)
                return 'new'
            new = pool.submit(new_work, key='k')
            # Simulate the older task's done-callback firing late.
            pool._finish('k', old)
            again = pool.submit(new_work, key='k')
            self.assertIs(again, new)
            gate.set()
            self.assertEqual(new.result(timeout=10), 'new')
        finally:
            gate.set()
            pool.shutdown(wait=True)

    def test_concurrent_duplicate_submission_runs_once(self):
        pool = workers.BoundedExecutor(max_workers=2, max_pending=16)
        gate = threading.Event()
        calls = []
        results = []
        try:
            def work():
                calls.append(1)
                gate.wait(10)
                return 'shared'
            def submitter():
                results.append(pool.submit(work, key='dup'))
            threads = [threading.Thread(target=submitter) for _ in range(8)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=10)
            gate.set()
            for future in results:
                self.assertEqual(future.result(timeout=10), 'shared')
            self.assertEqual(len(calls), 1)
        finally:
            gate.set()
            pool.shutdown(wait=True)

    def test_queued_deadline_cancels_before_start(self):
        pool = workers.BoundedExecutor(max_workers=1, max_pending=4)
        gate = threading.Event()
        try:
            running = pool.submit(lambda: gate.wait(10))
            queued = pool.submit(lambda: 'late', timeout=0.3)
            with self.assertRaises(Exception):
                queued.result(timeout=10)
            self.assertTrue(queued.cancelled())
            gate.set()
            running.result(timeout=10)
        finally:
            gate.set()
            pool.shutdown(wait=True)

    def test_shutdown_cancels_queued_and_rejects_new(self):
        pool = workers.BoundedExecutor(max_workers=1, max_pending=4)
        gate = threading.Event()
        try:
            running = pool.submit(lambda: gate.wait(10))
            queued = pool.submit(lambda: 'never', key='q')
            pool.shutdown(wait=False)
            self.assertTrue(queued.cancelled())
            with self.assertRaises(RuntimeError):
                pool.submit(lambda: 'too late')
            gate.set()
            self.assertEqual(running.result(timeout=10), True)
        finally:
            gate.set()
            pool.shutdown(wait=True)

    def test_dedup_hit_registers_its_own_deadline(self):
        pool = workers.BoundedExecutor(max_workers=1, max_pending=4)
        gate = threading.Event()
        try:
            running = pool.submit(lambda: gate.wait(10))
            queued = pool.submit(lambda: 'late', key='k')
            again = pool.submit(lambda: 'late', key='k', timeout=0.3)
            self.assertIs(again, queued)
            with self.assertRaises(Exception):
                again.result(timeout=10)
            self.assertTrue(again.cancelled())
            gate.set()
            running.result(timeout=10)
        finally:
            gate.set()
            pool.shutdown(wait=True)

    def test_run_bounded_converts_cancellation_to_timeout(self):
        pool = workers.BoundedExecutor(max_workers=1, max_pending=4)
        gate = threading.Event()
        try:
            running = pool.submit(lambda: gate.wait(10))
            with self.assertRaises(TimeoutError):
                workers.run_bounded(lambda: 'never', executor=pool, timeout=0.3)
            gate.set()
            running.result(timeout=10)
        finally:
            gate.set()
            pool.shutdown(wait=True)

    def test_cancel_queued_work(self):
        pool = workers.BoundedExecutor(max_workers=1)
        gate = threading.Event()
        try:
            running = pool.submit(lambda: gate.wait(10))
            queued = pool.submit(lambda: 'never', key='q')
            self.assertTrue(pool.cancel_key('q'))
            self.assertTrue(queued.cancelled() or queued.done())
            gate.set()
            running.result(timeout=10)
        finally:
            gate.set()
            pool.shutdown(wait=True)


class IconValidationTests(unittest.TestCase):
    def test_malformed_icon_bytes_return_empty_not_raise(self):
        import catalog_artwork as artwork
        for payload in (b'', b'not an image', b'\x89PNG garbage', b'\xff\xd8\xff' + b'\x00' * 32):
            self.assertEqual(artwork._format(payload), '')
        oversized = b'\x89PNG\r\n\x1a\n' + b'\x00\x00\x00\rIHDR' + (5000).to_bytes(4, 'big') \
            + (5000).to_bytes(4, 'big') + b'\x08\x02\x00\x00\x00' + b'\x00' * 4
        self.assertEqual(artwork._format(oversized), '')


class CachedIconValidationTests(unittest.TestCase):
    def test_cached_malformed_images_are_rejected(self):
        import base64, tempfile
        import catalog_artwork as artwork
        valid = base64.b64decode(
            'iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAIAAACQkWg2AAAAFklEQVR42mPQnXmGJMQwqmFUw/DVAAAYGZIQKxM24wAAAABJRU5ErkJggg==')
        truncated = valid[:20]
        header_only = valid[:33]
        oversized = valid.replace(b'\x00\x00\x00\x10\x00\x00\x00\x10', b'\x00\x00\x10\x00\x00\x00\x10\x00')
        with tempfile.TemporaryDirectory() as tmp:
            for name, payload, expected in (
                    ('valid.png', valid, True),
                    ('bad.png', b'\x89PNG garbage garbage garbage', False),
                    ('truncated.png', truncated, False),
                    ('header.png', header_only, False),
                    ('oversized.png', oversized, False)):
                path = Path(tmp) / name
                path.write_bytes(payload)
                self.assertEqual(artwork._load(path), expected, name)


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
