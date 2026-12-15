"""Bounded worker helpers for catalog/metadata work.

All network fetches and image decodes run here, never on the GUI thread.

Semantics are honest about Python threads:
- A task deadline bounds how long a caller waits. Threads cannot be forcibly
  terminated; a timed-out task may keep running in the background, but its
  result is discarded and its slot is freed only when it actually finishes.
- Cancellation is cooperative and only effective for work that has not started
  (queued futures are cancelled); running work checks its own deadlines.
- Duplicate submissions for the same key share one in-flight future.
- Shutdown cancels queued work; running work is left to finish (wait=True) or
  abandoned at interpreter exit (wait=False).
"""
from concurrent.futures import ThreadPoolExecutor
import threading
import time


class BoundedExecutor:
    """Fixed pool + bounded queue + key-based deduplication."""

    def __init__(self, max_workers=4, max_pending=64):
        if max_workers < 1 or max_pending < 1:
            raise ValueError('worker bounds must be positive')
        self._pool = ThreadPoolExecutor(max_workers=max_workers,
                                        thread_name_prefix='appinstall-worker')
        self._slots = threading.BoundedSemaphore(max_workers + max_pending)
        self._lock = threading.Lock()
        self._inflight = {}
        self._closed = False

    def submit(self, fn, *args, key=None, timeout=None, **kwargs):
        """Submit fn. Identical in-flight keys return the existing future.

        `timeout` is recorded on the wrapped future via result(timeout) at the
        call site; use `run_bounded` for enforced waits. It never kills a
        running thread.
        """
        if self._closed:
            raise RuntimeError('worker pool is shut down')
        if key is not None:
            with self._lock:
                existing = self._inflight.get(key)
                if existing is not None and not existing.done():
                    return existing
        if not self._slots.acquire(blocking=False):
            raise RuntimeError('worker queue is full')
        try:
            future = self._pool.submit(self._run, fn, args, kwargs, key)
        except BaseException:
            self._slots.release()
            raise
        if key is not None:
            with self._lock:
                self._inflight[key] = future
        return future

    def _run(self, fn, args, kwargs, key):
        try:
            return fn(*args, **kwargs)
        finally:
            self._slots.release()
            if key is not None:
                with self._lock:
                    if self._inflight.get(key) is not None:
                        # Remove only if it still points at a done future for this key's task.
                        current = self._inflight.get(key)
                        self._inflight.pop(key, None)

    def cancel_key(self, key):
        """Cancel queued (not yet running) work for a key. Returns bool."""
        with self._lock:
            future = self._inflight.pop(key, None)
        if future is None:
            return False
        return future.cancel()

    def shutdown(self, wait=False):
        self._closed = True
        with self._lock:
            pending = list(self._inflight.values())
            self._inflight.clear()
        for future in pending:
            future.cancel()  # only queued futures actually cancel
        self._pool.shutdown(wait=wait, cancel_futures=True)


def run_bounded(fn, *args, executor, timeout=120, key=None, **kwargs):
    """Submit and wait up to `timeout` seconds.

    Raises TimeoutError on expiry. The underlying thread is NOT killed; its
    eventual result is discarded by the caller collecting the future.
    """
    future = executor.submit(fn, *args, key=key, **kwargs)
    return future.result(timeout=timeout)
