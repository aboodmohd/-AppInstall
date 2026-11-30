"""Test-only guard for a shiboken/Python 3.14 garbage-collection crash.

Qt wrapper objects created by the QML tests can be collected while the
interpreter is finishing unrelated (network) tests, which segfaults in
shiboken on Python 3.14. This module is imported first by unittest discovery;
disabling cyclic GC for the test process keeps those wrappers alive until
orderly shutdown. Production code is unaffected.
"""
import gc

gc.disable()


class GcGuardTests(__import__('unittest').TestCase):
    def test_guard_active(self):
        self.assertFalse(gc.isenabled())
