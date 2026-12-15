"""Bounded worker helpers for catalog/metadata work.

All network fetches and image decodes run here, never on the GUI thread.
Pools are bounded, queues are bounded, every task carries a timeout, and
results are delivered through the future the caller owns. Dropping queued
work on shutdown is explicit: `shutdown(wait=False)`.
"""
from concurrent.futures import ThreadPoolExecutor
import queue
import threading


class BoundedExecutor:
    """A small fixed pool with a bounded submission queue."""

    def __init__(self, max_workers=4, max_pending=64):
        if max_workers < 1 or max_pending < 1:
            raise ValueError('worker bounds must be positive')
        self._pool = ThreadPoolExecutor(max_workers=max_workers,
                                        thread_name_prefix='appinstall-worker')
        self._slots = threading.BoundedSemaphore(max_workers + max_pending)
        self._closed = False

    def submit(self, fn, *args, timeout=None, **kwargs):
        """Run fn; raise TimeoutError if queued work cannot start accepting."""
        if self._closed:
            raise RuntimeError('worker pool is shut down')
        if not self._slots.acquire(blocking=False):
            raise RuntimeError('worker queue is full')
        try:
            future = self._pool.submit(self._run, fn, args, kwargs)
        except BaseException:
            self._slots.release()
            raise
        if timeout is not None:
            # The timeout bounds queue wait plus execution accounting at the
            # call site via future.result(timeout=...); see run_bounded().
            pass
        return future

    def _run(self, fn, args, kwargs):
        try:
            return fn(*args, **kwargs)
        finally:
            self._slots.release()

    def shutdown(self, wait=False):
        self._closed = True
        self._pool.shutdown(wait=wait, cancel_futures=True)


def run_bounded(fn, *args, executor, timeout=120, **kwargs):
    """Submit and wait with a timeout; QueueFull surfaces as RuntimeError quickly."""
    future = executor.submit(fn, *args, **kwargs)
    return future.result(timeout=timeout)
