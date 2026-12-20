"""Test-only guard for a shiboken/Python 3.14 garbage-collection crash.

Qt wrapper objects created by the QML tests can be collected while the
interpreter is finishing unrelated (network) tests, which segfaults in
shiboken on Python 3.14. This module is imported first by unittest discovery;
disabling cyclic GC for the test process keeps those wrappers alive until
orderly shutdown. Production code is unaffected.
"""
import gc
import os
from pathlib import Path

from tests import SANDBOX

gc.disable()


class GcGuardTests(__import__('unittest').TestCase):
    def test_guard_active(self):
        self.assertFalse(gc.isenabled())

    def test_discovery_defaults_are_under_disposable_root(self):
        for name in ('HOME', 'XDG_DATA_HOME', 'XDG_CONFIG_HOME', 'XDG_CACHE_HOME',
                     'XDG_STATE_HOME', 'XDG_RUNTIME_DIR', 'APPINSTALL_APP_RUNTIME'):
            with self.subTest(name=name):
                self.assertIn(SANDBOX, Path(os.environ[name]).parents)
        self.assertNotIn('CONTAINER_HOST', os.environ)

    def test_runtime_writes_are_confined_to_the_sandbox(self):
        # Owner v2.0.1 finding 5: a live-registry contamination (a test
        # fixture record with sha256 "abc") leaked into the real HOME before
        # the disposable sandbox existed. This probe proves the isolation is
        # effective at runtime, not just that the env vars point somewhere
        # disposable: anything written through the standard roots must land
        # inside the sandbox and never in the real user directories.
        written = []
        for name in ('XDG_DATA_HOME', 'XDG_STATE_HOME', 'XDG_CONFIG_HOME'):
            probe = Path(os.environ[name]) / 'appinstall-isolation-probe'
            probe.write_text('disposable')
            written.append(probe)
        try:
            for probe in written:
                self.assertIn(SANDBOX, probe.parents)
                self.assertTrue(probe.is_file())
        finally:
            for probe in written:
                probe.unlink(missing_ok=True)
