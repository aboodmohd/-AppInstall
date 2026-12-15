"""Isolated real-source installation/upgrade smoke tests.

These tests use a disposable HOME/XDG tree. No system package or live user
installation is touched.
"""
import errno
import hashlib
import json
import os
import shlex
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
REGISTER = ROOT / "integration.py"
MIME = "application/vnd.flatpak"


class SourceUpgradeSmokeTests(unittest.TestCase):
    def prepare_legacy_portable_upgrade(self):
        self.register()
        launcher = self.home / ".local/bin/abood-appinstall"
        current = launcher.read_text().split('VERSION="', 1)[1].split('"', 1)[0]
        legacy = launcher.read_bytes().replace(
            ('VERSION="' + current + '"').encode(), b'VERSION="1.10.2"', 1)
        self.assertNotEqual(legacy, launcher.read_bytes())
        launcher.write_bytes(legacy)
        manifest = self.state / "deployment.json"
        recorded = json.loads(manifest.read_text())
        recorded["files"][str(launcher)] = hashlib.sha256(legacy).hexdigest()
        manifest.write_text(json.dumps(recorded))
        return launcher, legacy

    def test_portable_migration_requires_preexisting_legacy_registry(self):
        launcher, legacy = self.prepare_legacy_portable_upgrade()
        result = subprocess.run(
            [sys.executable, str(REGISTER)], env=self.env,
            capture_output=True, text=True, timeout=30,
        )
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("registry evidence", result.stderr)
        self.assertEqual(launcher.read_bytes(), legacy)
        self.assertFalse((self.home / "state/appinstall/trust-state.json").exists())

    def test_portable_migration_bootstraps_only_the_unauthenticated_floor(self):
        launcher, legacy = self.prepare_legacy_portable_upgrade()
        (self.state / "launchers.json").write_text("{}")
        self.register()
        self.assertNotEqual(launcher.read_bytes(), legacy)
        trust = json.loads((self.home / "state/appinstall/trust-state.json").read_text())
        self.assertEqual(trust["sequence"], 0)
        self.assertFalse(trust["authenticated"])
        self.assertEqual(trust["legacy_version"], "1.10.2")
        self.assertEqual(trust["migration_context"], "portable-migration")

    def test_portable_migration_persists_pre_replacement_legacy_evidence(self):
        launcher, legacy = self.prepare_legacy_portable_upgrade()
        (self.state / "launchers.json").write_text("{}")
        evidence = self.home / "state/appinstall/legacy-migration-evidence.json"
        script = """
import os, runpy, sys
from pathlib import Path
from source_transaction import SourceTransaction
publish = SourceTransaction._publish
def interrupt(self, stage, target):
    assert Path(sys.argv[2]).is_file(), 'legacy evidence not recorded before publication'
    publish(self, stage, target)
    os._exit(77)
SourceTransaction._publish = interrupt
runpy.run_path(sys.argv[1], run_name='__main__')
"""
        result = subprocess.run(
            [sys.executable, "-c", script, str(REGISTER), str(evidence)],
            cwd=ROOT, env=self.env, capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(result.returncode, 77, result.stderr)
        self.assertTrue((self.state / ".source-update/journal.json").exists())
        before = evidence.read_bytes()
        value = json.loads(evidence.read_text())
        self.assertEqual(evidence.stat().st_mode & 0o777, 0o600)
        self.assertFalse(value["authenticated"])
        self.assertEqual(value["installed_version"], "1.10.2")
        self.assertEqual(value["files"]["launcher"]["sha256"], hashlib.sha256(legacy).hexdigest())
        self.register()
        self.assertFalse((self.state / ".source-update/journal.json").exists())
        self.assertEqual(evidence.read_bytes(), before)
        self.assertNotEqual(launcher.read_bytes(), legacy)

    def test_source_replacement_refuses_marker_without_trust_floor(self):
        self.register()
        launcher = self.home / ".local/bin/abood-appinstall"
        current = launcher.read_text().split('VERSION="', 1)[1].split('"', 1)[0]
        legacy = launcher.read_bytes().replace(
            ('VERSION="' + current + '"').encode(), b'VERSION="1.10.2"', 1)
        self.assertNotEqual(legacy, launcher.read_bytes())
        launcher.write_bytes(legacy)
        trust = self.home / "state/appinstall"
        trust.mkdir(parents=True, exist_ok=True)
        marker = trust / "security-era.json"
        marker.write_text('{"schema":1,"era":1,"policy":"signed-updates"}')
        deployment = (self.state / "deployment.json").read_bytes()
        result = subprocess.run(
            [sys.executable, str(REGISTER)], env=self.env,
            capture_output=True, text=True, timeout=30,
        )
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("recovery is required", result.stderr)
        self.assertEqual(launcher.read_bytes(), legacy)
        self.assertEqual((self.state / "deployment.json").read_bytes(), deployment)
        self.assertFalse((trust / "trust-state.json").exists())

    def test_legacy_portable_uninstaller_blocks_overlay(self):
        # v1.9.0's uninstaller dispatches into the shared AppInstall data
        # directory. Replacing that module would change what the old command removes.
        legacy = self.home / ".local/bin/appinstall-uninstall"
        legacy.parent.mkdir(parents=True)
        self.state.mkdir(parents=True)
        legacy.write_text(f"#!/bin/sh\nexec python3 {shlex.quote(str(self.state / 'integration.py'))} --uninstall\n")
        (self.state / "associations.json").write_text("{}")
        before = self.defaults_file.read_bytes()
        result = subprocess.run(
            [sys.executable, str(REGISTER)], env=self.env,
            capture_output=True, text=True, timeout=30,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("legacy portable", result.stderr)
        self.assertEqual(self.defaults_file.read_bytes(), before)
        self.assertFalse((self.home / ".local/bin/abood-appinstall").exists())

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="appinstall-upgrade-")
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name) / "home with spaces"
        self.home.mkdir()
        self.config = self.home / "config"
        self.config.mkdir()
        self.data = self.home / "data"
        self.state = self.data / "appinstall"
        self.defaults_file = self.config / "mimeapps.list"
        self.defaults_file.write_text(
            "[Default Applications]\n"
            "application/vnd.flatpak=original.desktop;\n"
            "text/plain=editor.desktop;\n"
        )
        self.env = dict(os.environ)
        self.env.update({
            "HOME": str(self.home),
            "XDG_CONFIG_HOME": str(self.config),
            "XDG_DATA_HOME": str(self.data),
            "XDG_STATE_HOME": str(self.home / "state"),
            "QT_QPA_PLATFORM": "offscreen",
        })

    def register(self, *args):
        result = subprocess.run(
            [sys.executable, str(REGISTER), *args],
            cwd=ROOT,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

    def test_clean_registration_and_rollback_keep_app_data(self):
        # Fresh XDG/HOME tree with no prior AppInstall registration.
        self.assertFalse(self.state.exists())
        self.register()

        installed = self.home / ".local/bin/abood-appinstall"
        self.assertTrue(installed.is_file())
        self.assertEqual(installed.read_bytes(), (ROOT / "appinstall").read_bytes())
        self.assertTrue((self.data / "applications/io.github.aboodmohd.AppInstall.desktop").exists())
        self.assertTrue((self.state / "manager.py").exists())
        self.assertTrue((self.state / "launch_monitor.py").exists())
        saved = json.loads((self.state / "associations.json").read_text())
        self.assertEqual(saved[MIME], "original.desktop;")
        self.assertIn(MIME + "=io.github.aboodmohd.AppInstall.desktop;", self.defaults_file.read_text())
        advertised = next(line.removeprefix("MimeType=").strip(";").split(";")
                          for line in (self.data / "applications/io.github.aboodmohd.AppInstall.desktop")
                          .read_text().splitlines() if line.startswith("MimeType="))
        self.assertEqual(len(advertised), 14)
        for mime in advertised:
            self.assertIn(mime + "=io.github.aboodmohd.AppInstall.desktop;", self.defaults_file.read_text())

        # Desktop registration removal is not application-data removal.
        registry = self.state / "containers/registry.json"
        registry.parent.mkdir(parents=True, exist_ok=True)
        data = {"rpm:keep": {"name": "Keep", "status": "installed"}}
        registry.write_text(json.dumps(data))
        self.register("--uninstall")

        self.assertFalse(installed.exists())
        self.assertFalse((self.data / "applications/io.github.aboodmohd.AppInstall.desktop").exists())
        self.assertIn(MIME + "=original.desktop;", self.defaults_file.read_text())
        self.assertIn("text/plain=editor.desktop;", self.defaults_file.read_text())
        self.assertEqual(json.loads(registry.read_text()), data)

    def test_incomplete_checkout_cannot_overwrite_existing_source_install(self):
        # Incomplete clone must fail before touching the existing deployment.
        self.register()
        old_module = self.state / "manager.py"
        old_module.write_text("# working deployed manager\n")
        old_associations = (self.state / "associations.json").read_bytes()
        old_defaults = self.defaults_file.read_bytes()
        old_launcher = (self.data / "applications/io.github.aboodmohd.AppInstall.desktop").read_bytes()
        old_executable = (self.home / ".local/bin/abood-appinstall").read_bytes()

        incomplete = Path(self.temp.name) / "incomplete source"
        incomplete.mkdir()
        broken = incomplete / "integration.py"
        broken.write_bytes(REGISTER.read_bytes())
        result = subprocess.run(
            [sys.executable, str(broken)],
            cwd=incomplete,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Incomplete AppInstall source directory", result.stderr)
        self.assertIn("No user files were changed", result.stderr)
        self.assertEqual(old_module.read_text(), "# working deployed manager\n")
        self.assertEqual((self.state / "associations.json").read_bytes(), old_associations)
        self.assertEqual(self.defaults_file.read_bytes(), old_defaults)
        self.assertEqual((self.data / "applications/io.github.aboodmohd.AppInstall.desktop").read_bytes(), old_launcher)
        self.assertEqual((self.home / ".local/bin/abood-appinstall").read_bytes(), old_executable)

    def test_source_upgrade_keeps_records_original_association_and_modules(self):
        registry = self.state / "containers" / "registry.json"
        registry.parent.mkdir(parents=True)
        original = {"deb:untouched": {"version": "1.0", "source": "/tmp/not-present.deb"}}
        registry.write_text(json.dumps(original))
        self.register()
        saved = json.loads((self.state / "associations.json").read_text())
        self.assertEqual(saved[MIME], "original.desktop;")
        self.assertIn(MIME + "=io.github.aboodmohd.AppInstall.desktop;", self.defaults_file.read_text())
        self.assertEqual(json.loads(registry.read_text()), original)

        # Emulate an old deployed module and upgrade by rerunning registration.
        deployed = self.state / "manager.py"
        deployed.write_text("# previous version\n")
        self.register()
        self.assertEqual(deployed.read_bytes(), (ROOT / "manager.py").read_bytes())
        self.assertEqual(json.loads((self.state / "associations.json").read_text()), saved)
        self.assertEqual(json.loads(registry.read_text()), original)
        self.assertIn("text/plain=editor.desktop;", self.defaults_file.read_text())

        self.register("--uninstall")
        self.assertIn(MIME + "=original.desktop;", self.defaults_file.read_text())
        self.assertIn("text/plain=editor.desktop;", self.defaults_file.read_text())
        self.assertEqual(json.loads(registry.read_text()), original)


    def test_stale_appimage_launcher_remains_intact_across_source_upgrade(self):
        apps = self.data / 'applications'
        apps.mkdir(parents=True, exist_ok=True)
        stale = apps / 'legacy.desktop'
        manifest = self.state / 'old-version-no-longer-here.json'
        original = (
            '[Desktop Entry]\nType=Application\nName=Legacy Application\n'
            'Exec=/old/Application.AppImage\n'
            'X-AppInstall-Manifest=' + str(manifest) + '\n'
        )
        stale.write_text(original)
        result = self.register()
        self.assertIn('Skipped stale AppInstall launcher', result.stderr)
        self.assertNotIn('[Errno 2]', result.stderr)
        self.assertIn('No files were removed', result.stderr)
        self.assertEqual(stale.read_text(), original)
        self.assertFalse(manifest.exists())
        again = self.register()
        self.assertIn('Skipped stale AppInstall launcher', again.stderr)
        self.assertEqual(stale.read_text(), original)

    def test_uninstall_respects_default_changed_after_installation(self):
        self.register()
        current = self.defaults_file.read_text()
        self.assertIn(MIME + "=io.github.aboodmohd.AppInstall.desktop;", current)
        self.defaults_file.write_text(
            current.replace(MIME + "=io.github.aboodmohd.AppInstall.desktop;", MIME + "=user-choice.desktop;")
        )
        self.register("--uninstall")
        final = self.defaults_file.read_text()
        self.assertIn(MIME + "=user-choice.desktop;", final)
        self.assertIn("text/plain=editor.desktop;", final)


class SourceTransactionRecoveryTests(unittest.TestCase):
    """All real user data lives in disposable HOME/XDG test directories."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='appinstall-transaction-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.state = self.root / 'data/appinstall'
        self.first = self.root / 'bin/appinstall'
        self.second = self.root / 'config/mimeapps.list'
        self.first.parent.mkdir(parents=True)
        self.second.parent.mkdir(parents=True)
        self.first.write_bytes(b'old executable')
        self.second.write_bytes(b'old mime defaults')
        sys.path.insert(0, str(ROOT))
        from source_transaction import SourceTransaction
        self.transaction = SourceTransaction

    def test_disk_full_mid_commit_rolls_back_all_files(self):
        with self.transaction(self.state, (self.first, self.second)) as txn:
            original = txn._publish
            attempts = 0

            def fail_on_second(stage, target):
                nonlocal attempts
                attempts += 1
                if attempts == 2:
                    raise OSError(errno.ENOSPC, 'No space left on device')
                return original(stage, target)

            with patch.object(txn, '_publish', side_effect=fail_on_second):
                with self.assertRaises(OSError) as error:
                    txn.apply({
                        self.first: (b'new executable', 0o755),
                        self.second: (b'new mime defaults', 0o600),
                    })
            self.assertEqual(error.exception.errno, errno.ENOSPC)
            self.assertFalse(txn.journal.exists())

        self.assertEqual(self.first.read_bytes(), b'old executable')
        self.assertEqual(self.second.read_bytes(), b'old mime defaults')

    def test_failed_uninstall_recovers_removed_file(self):
        with self.transaction(self.state, (self.first, self.second)) as txn:
            with patch.object(txn, '_publish',
                              side_effect=OSError(errno.ENOSPC, 'No space left')):
                with self.assertRaises(OSError):
                    txn.apply({
                        self.first: None,
                        self.second: (b'new mime defaults', 0o600),
                    })
        self.assertEqual(self.first.read_bytes(), b'old executable')
        self.assertEqual(self.second.read_bytes(), b'old mime defaults')

    def interrupt_publish(self, after):
        # os._exit simulates SIGKILL/power interruption: finally/__exit__
        # cannot execute, so the persisted journal must guide the next run.
        script = r"""
import os
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from source_transaction import SourceTransaction
state, first, second = map(Path, sys.argv[2:5])
after = (first, second)[int(sys.argv[5])-1]
with SourceTransaction(state, (first, second)) as transaction:
    publish = transaction._publish
    def interrupt(stage, target):
        publish(stage, target)
        if target == after:
            os._exit(77)
    transaction._publish = interrupt
    transaction.apply({
        first: (b'new executable', 0o755),
        second: (b'new mime defaults', 0o600),
    })
"""
        result = subprocess.run(
            [sys.executable, '-c', script, str(ROOT),
             str(self.state), str(self.first), str(self.second), str(after)],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 77, result.stderr)

    def test_invalid_backup_blocks_all_recovery_writes(self):
        self.interrupt_publish(after=2)
        next(self.first.parent.glob('.appinstall.appinstall-backup-*')).unlink()
        with self.assertRaisesRegex(RuntimeError, 'missing backup'):
            with self.transaction(self.state, (self.first, self.second)):
                self.fail('recovery should have refused to proceed')
        self.assertEqual(self.first.read_bytes(), b'new executable')
        self.assertEqual(self.second.read_bytes(), b'new mime defaults')

    def test_changed_backup_blocks_all_recovery_writes(self):
        self.interrupt_publish(after=2)
        next(self.first.parent.glob('.appinstall.appinstall-backup-*')).write_bytes(b'changed')
        with self.assertRaisesRegex(RuntimeError, 'backup contents changed'):
            with self.transaction(self.state, (self.first, self.second)):
                self.fail('recovery should not use a changed backup')
        self.assertEqual(self.first.read_bytes(), b'new executable')
        self.assertEqual(self.second.read_bytes(), b'new mime defaults')

    def test_quarantined_journal_blocks_retry_after_partial_publication(self):
        self.interrupt_publish(after=1)
        journal = self.state/'.source-update/journal.json'
        journal.write_text('{interrupted')
        backups = {p: p.read_bytes() for p in self.root.rglob('*.appinstall-backup-*')}
        self.assertEqual(len(backups), 2)
        for attempt in range(2):
            with self.subTest(attempt=attempt):
                with self.assertRaisesRegex(RuntimeError, 'quarantin'):
                    with self.transaction(self.state, (self.first, self.second)):
                        self.fail('partial publication still needs recovery')
                self.assertEqual(self.first.read_bytes(), b'new executable')
                self.assertEqual(self.second.read_bytes(), b'old mime defaults')
                self.assertEqual({p: p.read_bytes() for p in backups}, backups)

    def test_next_run_recovers_after_abrupt_process_exit(self):
        self.interrupt_publish(after=1)
        self.assertEqual(self.first.read_bytes(), b'new executable')
        self.assertEqual(self.second.read_bytes(), b'old mime defaults')
        with self.transaction(self.state, (self.first, self.second)) as transaction:
            self.assertFalse(transaction.journal.exists())
        self.assertEqual(self.first.read_bytes(), b'old executable')
        self.assertEqual(self.second.read_bytes(), b'old mime defaults')


if __name__ == "__main__":
    unittest.main()
