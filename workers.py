"""Bounded worker helpers for catalog/metadata work.

All network fetches and image decodes run here, never on the GUI thread.

Semantics are honest about Python threads:
- A caller-supplied deadline bounds how long a caller waits, and queued
  (not yet started) work is cancelled when its deadline expires. Threads
  cannot be forcibly terminated: a task that already started keeps running
  in the background, its result is discarded by callers that stopped
  waiting, and its slot is freed only when it actually finishes.
- Cancellation is cooperative and only effective for work that has not
  started (queued futures are cancelled); running work must check its own
  deadlines.
- Duplicate submissions for the same key share one in-flight future.
  Submission and registration are atomic under one lock.
- Slot and dedup-entry release happen exactly once, via a done-callback
  that is registered after the lock is released (a future that completes
  instantly would otherwise invoke the callback inline while the lock is
  held). The callback only evicts its own dedup entry, so an older task
  finishing can never remove a newer submission for the same key.
- Shutdown is atomic with submission: once shutdown starts, new work is
  rejected, queued work is cancelled, and running work is left to finish
  (wait=True) or abandoned at interpreter exit (wait=False).
"""
from concurrent.futures import ThreadPoolExecutor
import threading
import weakref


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
        self._finished = weakref.WeakSet()
        self._closed = False

    def submit(self, fn, *args, key=None, timeout=None, **kwargs):
        """Submit fn atomically (dedup check + registration under one lock).

        `timeout` bounds queue wait: a timer cancels the future if it has
        not started by then. It never kills a running thread; callers that
        wait should also pass the timeout to future.result()/run_bounded().
        """
        with self._lock:
            if self._closed:
                raise RuntimeError('worker pool is shut down')
            dedup_hit = None
            if key is not None:
                existing = self._inflight.get(key)
                if existing is not None and not existing.done():
                    dedup_hit = existing
                elif existing is not None:
                    self._inflight.pop(key, None)
            if dedup_hit is not None:
                future = dedup_hit
                # Register this caller's deadline too: the first
                # submitter's timer alone must not define theirs.
                if timeout is not None:
                    self._arm_timer(future, timeout)
                return future
            if not self._slots.acquire(blocking=False):
                raise RuntimeError('worker queue is full')
            try:
                future = self._pool.submit(fn, *args, **kwargs)
            except BaseException:
                self._slots.release()
                raise
            if key is not None:
                self._inflight[key] = future
        # Register callbacks after releasing the lock: a future that is
        # already done invokes callbacks inline, and _finish needs the lock.
        future.add_done_callback(lambda done, k=key, f=future: self._finish(k, f))
        if timeout is not None:
            self._arm_timer(future, timeout)
        return future

    @staticmethod
    def _arm_timer(future, timeout):
        timer = threading.Timer(timeout, future.cancel)
        timer.daemon = True
        future.add_done_callback(lambda done, t=timer: t.cancel())
        timer.start()

    def _finish(self, key, future):
        with self._lock:
            if future in self._finished:
                return
            self._finished.add(future)
            # Only evict our own entry; a newer submission for the same key
            # must survive this older task finishing.
            if key is not None and self._inflight.get(key) is future:
                self._inflight.pop(key, None)
        self._slots.release()

    def cancel_key(self, key):
        """Cancel queued (not yet running) work for a key. Returns bool."""
        with self._lock:
            future = self._inflight.get(key)
        if future is None:
            return False
        return future.cancel()

    def shutdown(self, wait=False):
        if wait and threading.current_thread() in getattr(self._pool, '_threads', set()):
            wait = False  # cannot join ourselves; downgrade instead of raising mid-state
        with self._lock:
            self._closed = True
            pending = list(self._inflight.values())
        for future in pending:
            future.cancel()  # only queued futures actually cancel
        self._pool.shutdown(wait=wait, cancel_futures=True)


def run_bounded(fn, *args, executor, timeout=120, key=None, **kwargs):
    """Submit and wait up to `timeout` seconds.

    Raises TimeoutError on expiry. The underlying thread is NOT killed; its
    eventual result is discarded by the caller collecting the future.
    """
    future = executor.submit(fn, *args, key=key, timeout=timeout, **kwargs)
    try:
        return future.result(timeout=timeout)
    except TimeoutError:
        raise
    except Exception:
        # A deadline timer cancelling queued work surfaces as
        # CancelledError; normalize every expiry to TimeoutError.
        if future.cancelled():
            raise TimeoutError(f'work did not start within {timeout} seconds') from None
        raise
