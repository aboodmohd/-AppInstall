"""Offline security and transaction tests for portable self-update on Linux."""
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import portable_update as portable


def stable(version="1.8.1"):
    tag = "v" + version
    archive = "appinstall-" + version + "-portable.tar.gz"
    return {
        "tag_name": tag, "draft": False, "prerelease": False,
        "assets": [
            {"name": archive, "size": 500,
             "browser_download_url":
             "https://github.com/aboodmohd/-AppInstall/releases/download/" + tag + "/" + archive},
            {"name": "SHA256SUMS", "size": 100,
             "browser_download_url":
             "https://github.com/aboodmohd/-AppInstall/releases/download/" + tag + "/SHA256SUMS"},
            {"name": "appinstall-release.json", "size": 200,
             "browser_download_url":
             "https://github.com/aboodmohd/-AppInstall/releases/download/" + tag + "/appinstall-release.json"},
            {"name": "appinstall-release.json.asc", "size": 50,
             "browser_download_url":
             "https://github.com/aboodmohd/-AppInstall/releases/download/" + tag + "/appinstall-release.json.asc"},
        ],
    }


def launcher(version):
    return ('#!/usr/bin/env bash\nVERSION="' + version + '"\n').encode()


def archive_bytes(version, extra=None):
    required = {
        "appinstall": launcher(version),
        "integration.py": b"# test installer\n",
        "source_transaction.py": b"# test transaction\n",
        "portable_update.py": b"# test updater\n",
        "manager_qml.py": b"# test manager\n",
        "manager_ui/main.qml": b"// test qml\n",
        "io.github.aboodmohd.AppInstall.desktop": b"[Desktop Entry]\n",
        "io.github.aboodmohd.AppInstall.AppImageReview.desktop": b"[Desktop Entry]\n",
    }
    required.update(extra or {})
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w:gz") as out:
        for name, contents in required.items():
            record = tarfile.TarInfo("appinstall-" + version + "/" + name)
            record.size = len(contents)
            out.addfile(record, io.BytesIO(contents))
    return stream.getvalue()


class PortableReleaseTests(unittest.TestCase):
    def test_exact_official_assets_and_published_stable_only(self):
        value = portable.parse_release(stable())
        self.assertEqual(value[0:2], ("1.8.1", "v1.8.1"))
        self.assertEqual(value[2]["name"], "appinstall-1.8.1-portable.tar.gz")
        for mutate in (
            lambda x: x.update(draft=True),
            lambda x: x.update(prerelease=True),
            lambda x: x.update(tag_name="v1.8.1rc1"),
            lambda x: x["assets"][0].update(
                browser_download_url="https://evil.invalid/app.tar.gz"),
            lambda x: x["assets"].append(dict(x["assets"][0])),
            lambda x: x["assets"][0].update(size=portable.MAX_ARCHIVE + 1),
            lambda x: x["assets"].pop(),
        ):
            with self.subTest(mutate=mutate):
                data = stable()
                mutate(data)
                with self.assertRaises(portable.PortableUpdateError):
                    portable.parse_release(data)

    def test_manifest_requires_single_exact_matching_checksum(self):
        digest = "a" * 64
        manifest = (digest + "  appinstall-1.8.1-portable.tar.gz\n").encode()
        self.assertEqual(portable.expected_digest(
            manifest, "appinstall-1.8.1-portable.tar.gz"), digest)
        for bad in (b"", manifest + manifest,
                    b"X" + manifest, digest.encode() + b"  ../bad\n",
                    (digest + "  appinstall-1.8.2-portable.tar.gz\n").encode()):
            with self.subTest(bad=bad):
                with self.assertRaises(portable.PortableUpdateError):
                    portable.expected_digest(bad, "appinstall-1.8.1-portable.tar.gz")

    def test_version_comparison_is_numeric_and_strict(self):
        self.assertGreater(portable._version("1.10.0"), portable._version("1.9.9"))
        for bad in ("1.8.0-rc1", "", "v1.8.0", "1.8"):
            with self.assertRaises(portable.PortableUpdateError):
                portable._version(bad)


class PortableInstallTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        self.state = self.home / ".local/share/appinstall"
        self.bin = self.home / ".local/bin"
        self.state.mkdir(parents=True)
        self.bin.mkdir(parents=True)
        (self.state / "integration.py").write_text("# user installed\n")
        (self.state / "launchers.json").write_text("{}")
        (self.state / "deployment.json").write_text("{}")
        (self.bin / "abood-appinstall").write_bytes(launcher("1.8.0"))
        (self.bin / "abood-appinstall").chmod(0o755)
        self.homePatch = patch.object(portable.Path, "home", return_value=self.home)
        self.homePatch.start()
        self.addCleanup(self.homePatch.stop)
        self.xdgPatch = patch.dict(os.environ, {"XDG_DATA_HOME": str(self.home / ".local/share"),
                                               "XDG_STATE_HOME": str(self.home / ".local/state")})
        self.xdgPatch.start()
        self.addCleanup(self.xdgPatch.stop)
        # Patching the os module is global: use the real (non-root) uid so
        # ownership checks in release_manifest agree with the created files.
        self.real_uid = os.geteuid()
        self.rootPatch = patch.object(portable.os, "geteuid",
                                      return_value=self.real_uid or 1000)
        self.rootPatch.start()
        self.addCleanup(self.rootPatch.stop)
        self.nativePatch = patch.object(portable, "native_package_present", return_value=False)
        self.nativePatch.start()
        self.addCleanup(self.nativePatch.stop)
        # The per-test HOME is on tmpfs here; staging must still be exercised.
        self.stagingPatch = patch('staging.filesystem_type', return_value='btrfs')
        self.stagingPatch.start()
        self.addCleanup(self.stagingPatch.stop)

    def test_installed_source_is_verified_read_only(self):
        self.assertEqual(portable.require_user_install(
            state=self.state, home=self.home)[0], "1.8.0")
        self.assertEqual(portable.installed_version(self.bin / "abood-appinstall"), "1.8.0")
        with self.assertRaises(portable.PortableUpdateError):
            portable.require_user_install(state=self.home, home=self.home)
        (self.bin / "abood-appinstall").unlink()
        (self.bin / "abood-appinstall").symlink_to(self.state / "integration.py")
        with self.assertRaises(portable.PortableUpdateError):
            portable.require_user_install(state=self.state, home=self.home)

    def test_native_install_and_root_are_not_overwritten(self):
        with patch.object(portable, "native_package_present", return_value=True):
            with self.assertRaises(portable.PortableUpdateError):
                portable.require_user_install(state=self.state, home=self.home)
        with patch.object(portable.os, "geteuid", return_value=0):
            with self.assertRaises(portable.PortableUpdateError):
                portable.require_user_install(state=self.state, home=self.home)

    def test_installed_version_refuses_ambiguous_launcher(self):
        # U-F8: a launcher carrying more than one VERSION line is refused
        # instead of silently reporting its first match.
        launcher = self.bin / "abood-appinstall"
        launcher.write_bytes(b'#!/bin/sh\nVERSION="1.0.0"\nVERSION="2.0.0"\n')
        with self.assertRaises(portable.PortableUpdateError):
            portable.installed_version(launcher)
        launcher.write_bytes(b'#!/bin/sh\nVERSION="1.0.0"\n')
        self.assertEqual(portable.installed_version(launcher), "1.0.0")
        launcher.write_bytes(b'#!/bin/sh\n')
        with self.assertRaises(portable.PortableUpdateError):
            portable.installed_version(launcher)

    def test_unpacks_only_regular_files_below_expected_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "valid.tar.gz"
            path.write_bytes(archive_bytes("1.8.1"))
            folder = portable.unpack_archive(path, Path(tmp), "1.8.1")
            self.assertEqual(portable.installed_version(folder / "appinstall"), "1.8.1")
            self.assertTrue((folder / "manager_ui/main.qml").is_file())

            for unsafe in ("../escape", "appinstall-1.8.1/../../escape"):
                bad = Path(tmp) / "unsafe.tar.gz"
                with tarfile.open(bad, "w:gz") as out:
                    item = tarfile.TarInfo(unsafe)
                    item.size = 3
                    out.addfile(item, io.BytesIO(b"bad"))
                with self.assertRaises(portable.PortableUpdateError):
                    portable.unpack_archive(bad, Path(tmp), "1.8.1")
            symlink = Path(tmp) / "symlink.tar.gz"
            with tarfile.open(symlink, "w:gz") as out:
                item = tarfile.TarInfo("appinstall-1.8.1/external")
                item.type = tarfile.SYMTYPE
                item.linkname = "/etc/passwd"
                out.addfile(item)
            with self.assertRaises(portable.PortableUpdateError):
                portable.unpack_archive(symlink, Path(tmp), "1.8.1")

    def require_nonroot(self):
        # Legacy portable evidence must be owned by the unprivileged user.
        if self.real_uid == 0:
            self.skipTest("portable migration requires a non-root owner")

    def test_valid_update_runs_existing_transaction_with_verified_input(self):
        self.require_nonroot()
        content = archive_bytes("1.8.1")
        digest = hashlib.sha256(content).hexdigest()
        filename = "appinstall-1.8.1-portable.tar.gz"
        manifest = (digest + "  " + filename + "\n").encode()
        release = portable.parse_release(stable())
        release[2]["size"] = len(content)
        release[3]["size"] = len(manifest)
        release[4]["size"] = len(manifest)
        release[5]["size"] = 9
        authenticated = {"release": "1.8.1", "sequence": 3,
                         "artifacts": [{"family": "portable", "name": filename,
                                        "size": len(content), "sha256": digest}]}
        calls = []
        def downloader(url, destination=None, limit=0):
            calls.append(url)
            if destination is None:
                payload = b"signature" if url.endswith(".asc") else manifest
                return payload, "", len(payload)
            destination.write_bytes(content)
            return None, digest, len(content)

        def run(cmd, **kwargs):
            self.assertEqual(Path(cmd[1]).name, "integration.py")
            self.assertEqual(Path(cmd[1]).parent, Path(kwargs["cwd"]))
            (self.bin / "abood-appinstall").write_bytes(launcher("1.8.1"))
            return type("Result", (), {"returncode": 0, "stdout": "ok", "stderr": ""})()

        current = ("1.8.0", self.bin / "abood-appinstall", self.state)
        with patch.object(portable, "require_user_install", return_value=current), \
             patch.object(portable.subprocess, "run", side_effect=run), \
             patch.object(portable.release_manifest, "verify_manifest",
                          return_value=authenticated), \
             patch.object(portable.release_manifest, "check_sequence", return_value="d"), \
             patch.object(portable.release_manifest, "advance_trust_state"):
            self.assertEqual(portable.apply_update("v1.8.1", current, release, downloader),
                             "v1.8.1")
        self.assertEqual(len(calls), 4)
        self.assertEqual(portable.installed_version(self.bin / "abood-appinstall"), "1.8.1")

    def test_genuine_signature_at_updater_entry_point(self):
        self.require_nonroot()
        from tests.test_release_manifest import artifact_set, generate_key, manifest, sign
        home = Path(self.tmp.name) / "gnupg"
        fingerprint, public = generate_key(home, "Portable Test <p@example.invalid>")
        content = archive_bytes("1.8.1")
        digest = hashlib.sha256(content).hexdigest()
        filename = "appinstall-1.8.1-portable.tar.gz"
        artifacts = artifact_set("1.8.1")
        for item in artifacts:
            if item["family"] == "portable":
                item.update(size=len(content), sha256=digest)
        value = manifest(release="1.8.1", sequence=10, artifacts=artifacts)
        manifest_file = Path(self.tmp.name) / "appinstall-release.json"
        manifest_file.write_text(json.dumps(value, sort_keys=True))
        signature_file = Path(self.tmp.name) / "appinstall-release.json.asc"
        sign(home, fingerprint, manifest_file, signature_file)
        sums = portable.release_manifest.sha256sums_text(value).encode()
        signature = signature_file.read_bytes()
        signed = manifest_file.read_bytes()

        def downloader(url, destination=None, limit=0):
            if destination is None:
                if url.endswith(".asc"):
                    return signature, "", len(signature)
                if url.endswith(".json"):
                    return signed, "", len(signed)
                return sums, "", len(sums)
            destination.write_bytes(content)
            return None, digest, len(content)

        real_run = subprocess.run
        def run(cmd, **kwargs):
            if len(cmd) > 1 and str(cmd[1]).endswith("integration.py"):
                pending = portable.release_manifest.trust_state_path().parent / "portable-update-pending"
                self.assertEqual((pending / manifest_file.name).read_bytes(), signed)
                self.assertEqual((pending / signature_file.name).read_bytes(), signature)
                self.assertEqual((pending / "SHA256SUMS").read_bytes(), sums)
                self.assertEqual((pending / filename).read_bytes(), content)
                bootstrapped = json.loads(
                    portable.release_manifest.trust_state_path().read_text())
                self.assertEqual((bootstrapped["sequence"], bootstrapped["authenticated"]),
                                 (0, False))
                (self.bin / "abood-appinstall").write_bytes(launcher("1.8.1"))
                return type("Result", (), {"returncode": 0, "stdout": "ok", "stderr": ""})()
            return real_run(cmd, **kwargs)

        release = portable.parse_release(stable())
        release[2]["size"] = len(content)
        release[3]["size"] = len(sums)
        release[4]["size"] = len(signed)
        release[5]["size"] = len(signature)
        current = ("1.8.0", self.bin / "abood-appinstall", self.state)
        with patch.object(portable, "require_user_install", return_value=current), \
             patch.object(portable.subprocess, "run", side_effect=run), \
             patch.object(portable.release_manifest, "PUBLIC_KEY", public), \
             patch.object(portable.release_manifest, "KEY_FINGERPRINT", fingerprint):
            self.assertEqual(portable.apply_update("v1.8.1", current, release, downloader),
                             "v1.8.1")
        state_path = portable.release_manifest.trust_state_path()
        self.assertFalse((state_path.parent / "portable-update-pending").exists())
        self.assertEqual(json.loads(state_path.read_text())["sequence"], 10)

    # --- U-F1 regression: --re-anchor-trust re-verifies the installed
    # version's official signed release and re-anchors the trust floor without
    # reinstalling, and refuses replays, conflicting manifests and bad tags. ---

    def _signed_reanchor_release(self, version, sequence, content):
        """Genuine signed release tuple + a downloader serving its assets."""
        from tests.test_release_manifest import artifact_set, generate_key, manifest, sign
        gnupg = Path(self.tmp.name) / ("reanchor-gnupg-" + version + "-" + str(sequence))
        fingerprint, public = generate_key(gnupg, "Reanchor <re@example.invalid>")
        digest = hashlib.sha256(content).hexdigest()
        artifacts = artifact_set(version)
        for item in artifacts:
            if item["family"] == "portable":
                item.update(size=len(content), sha256=digest)
        value = manifest(release=version, sequence=sequence, artifacts=artifacts)
        manifest_file = Path(self.tmp.name) / ("release-" + version + "-" + str(sequence) + ".json")
        manifest_file.write_text(json.dumps(value, sort_keys=True))
        signature_file = Path(self.tmp.name) / ("release-" + version + "-" + str(sequence) + ".asc")
        sign(gnupg, fingerprint, manifest_file, signature_file)
        sums = portable.release_manifest.sha256sums_text(value).encode()
        signed = manifest_file.read_bytes()
        signature = signature_file.read_bytes()
        release = portable.parse_release(stable(version))
        release[2]["size"] = len(content)
        release[3]["size"] = len(sums)
        release[4]["size"] = len(signed)
        release[5]["size"] = len(signature)

        def downloader(url, destination=None, limit=0):
            if destination is None:
                if url.endswith(".asc"):
                    return signature, "", len(signature)
                if url.endswith(".json"):
                    return signed, "", len(signed)
                return sums, "", len(sums)
            destination.write_bytes(content)
            return None, digest, len(content)

        return release, fingerprint, public, downloader

    def _install_matching_payload(self, content, version):
        """Place the signed archive's files where an installed tree would be."""
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / ("appinstall-" + version + "-portable.tar.gz")
            archive.write_bytes(content)
            folder = portable.unpack_archive(archive, Path(tmp), version)
            launcher = self.bin / "abood-appinstall"
            launcher.write_bytes((folder / "appinstall").read_bytes())
            launcher.chmod(0o755)
            for path in folder.glob("*.py"):
                (self.state / path.name).write_bytes(path.read_bytes())
            for directory in ("manager_ui", "install_ui"):
                source = folder / directory
                if source.is_dir():
                    for path in source.rglob("*"):
                        if path.is_file():
                            target = self.state / path.relative_to(folder)
                            target.parent.mkdir(parents=True, exist_ok=True)
                            target.write_bytes(path.read_bytes())
        deployment = self.state / "deployment.json"
        if deployment.exists():
            deployment.unlink()

    def _write_floor(self, sequence, release, fingerprint, public, manifest_sha256=None):
        floor = {"schema": 1, "sequence": sequence,
                 "manifest_sha256": manifest_sha256 or
                 hashlib.sha256(("floor-" + release + "-" + str(sequence)).encode()).hexdigest(),
                 "release": release,
                 "authorized_fingerprint": fingerprint, "authorized_public_key": public}
        path = portable.release_manifest.trust_state_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(floor, sort_keys=True))
        path.chmod(0o600)
        return floor

    def test_reanchor_advances_trapped_floor_to_official_release(self):
        self.require_nonroot()
        content = archive_bytes("1.8.1")
        release, fingerprint, public, downloader = \
            self._signed_reanchor_release("1.8.1", 102, content)
        self._install_matching_payload(content, "1.8.1")
        self._write_floor(101, "1.8.0", fingerprint, public)
        installation = ("1.8.1", self.bin / "abood-appinstall", self.state)
        with patch.object(portable, "release_for_tag", return_value=release), \
             patch.object(portable, "require_user_install", return_value=installation):
            self.assertEqual(portable.reanchor_trust(installation, downloader=downloader), "v1.8.1")
        floor = json.loads(portable.release_manifest.trust_state_path().read_text())
        self.assertEqual(floor["sequence"], 102)
        self.assertEqual(floor["release"], "1.8.1")

    def test_reanchor_refuses_replay_of_older_sequence(self):
        self.require_nonroot()
        content = archive_bytes("1.8.1")
        release, fingerprint, public, downloader = \
            self._signed_reanchor_release("1.8.1", 101, content)
        self._install_matching_payload(content, "1.8.1")
        self._write_floor(102, "1.8.1", fingerprint, public)
        installation = ("1.8.1", self.bin / "abood-appinstall", self.state)
        with patch.object(portable, "release_for_tag", return_value=release), \
             patch.object(portable, "require_user_install", return_value=installation):
            with self.assertRaises(portable.TrustStateRecoveryRequired):
                portable.reanchor_trust(installation, downloader=downloader)
        self.assertEqual(json.loads(portable.release_manifest.trust_state_path().read_text())["sequence"], 102)

    def test_reanchor_refuses_different_manifest_at_same_sequence(self):
        self.require_nonroot()
        content = archive_bytes("1.8.1")
        # Floor records a different digest at sequence 102; the official
        # release at the same sequence is a different manifest.
        release, fingerprint, public, downloader = \
            self._signed_reanchor_release("1.8.1", 102, content)
        floor_digest = hashlib.sha256(b"a different manifest at sequence 102").hexdigest()
        self._install_matching_payload(content, "1.8.1")
        self._write_floor(102, "1.8.1", fingerprint, public, manifest_sha256=floor_digest)
        installation = ("1.8.1", self.bin / "abood-appinstall", self.state)
        with patch.object(portable, "release_for_tag", return_value=release), \
             patch.object(portable, "require_user_install", return_value=installation):
            with self.assertRaises(portable.TrustStateRecoveryRequired):
                portable.reanchor_trust(installation, downloader=downloader)

    def test_reanchor_rejects_wrong_tag_argument(self):
        installation = ("1.8.1", self.bin / "abood-appinstall", self.state)
        with self.assertRaises(portable.PortableUpdateError):
            portable.reanchor_trust(installation, tag="v9.9.9")

    def test_reanchor_flag_aliases(self):
        # U-F1 recheck: the canonical --reanchor-trust (matching the native
        # installer) and the --re-anchor-trust compatibility alias both drive
        # the same re-anchor action.
        installation = ("1.8.1", self.bin / "abood-appinstall", self.state)
        for flag in ("--reanchor-trust", "--re-anchor-trust"):
            with self.subTest(flag=flag), \
                 patch.object(portable, "require_user_install", return_value=installation), \
                 patch.object(portable, "reanchor_trust", return_value="v1.8.1") as reanchor:
                self.assertEqual(portable.main([flag]), 0)
                reanchor.assert_called_once_with(installation, None)

    def test_reanchor_refuses_mismatched_installed_payload(self):
        self.require_nonroot()
        content = archive_bytes("1.8.1")
        release, fingerprint, public, downloader = \
            self._signed_reanchor_release("1.8.1", 102, content)
        self._install_matching_payload(content, "1.8.1")
        # Corrupt one installed source file so it no longer matches the archive.
        (self.state / "integration.py").write_text("# tampered after install\n")
        self._write_floor(101, "1.8.0", fingerprint, public)
        installation = ("1.8.1", self.bin / "abood-appinstall", self.state)
        with patch.object(portable, "release_for_tag", return_value=release), \
             patch.object(portable, "require_user_install", return_value=installation):
            with self.assertRaises(portable.TrustStateRecoveryRequired):
                portable.reanchor_trust(installation, downloader=downloader)

    def test_bad_digest_or_tag_cannot_call_install(self):
        release = portable.parse_release(stable())
        archive = archive_bytes("1.8.1")
        release[2]["size"] = len(archive)
        manifest = ("0" * 64 + "  appinstall-1.8.1-portable.tar.gz\n").encode()
        release[3]["size"] = len(manifest)
        def downloader(url, destination=None, limit=0):
            if destination is None:
                return (b"signature" if url.endswith(".asc") else manifest), "", len(manifest)
            destination.write_bytes(archive)
            return None, hashlib.sha256(archive).hexdigest(), len(archive)
        installation = ("1.8.0", self.bin / "abood-appinstall", self.state)
        authenticated = {"release": "1.8.1", "sequence": 3,
                         "artifacts": [{"family": "portable", "name": "appinstall-1.8.1-portable.tar.gz",
                                        "size": len(archive), "sha256": "0" * 64}]}
        with patch.object(portable.release_manifest, "verify_manifest",
                          return_value=authenticated), \
             patch.object(portable.release_manifest, "check_sequence", return_value="d"), \
             patch.object(portable.release_manifest, "advance_trust_state"), \
             patch.object(portable.subprocess, "run") as runner:
            with self.assertRaises(portable.PortableUpdateError):
                portable.apply_update("v1.8.1", installation, release, downloader)
            with self.assertRaises(portable.PortableUpdateError):
                portable.apply_update("v1.8.2", installation, release, downloader)
            runner.assert_not_called()

    def test_main_check_has_no_install_side_effect(self):
        fake = stable("1.8.1")
        response = portable.parse_release(fake)
        with patch.object(portable, "require_user_install",
                          return_value=("1.8.0", self.bin / "abood-appinstall", self.state)), \
             patch.object(portable, "current_release", return_value=response), \
             patch.object(portable, "apply_update") as installer:
            self.assertEqual(portable.main(["--desktop-check"]), 0)
            installer.assert_not_called()
        self.assertEqual(portable.installed_version(self.bin / "abood-appinstall"), "1.8.0")

    def test_desktop_check_reports_pending_recovery_without_network_or_writes(self):
        pending = portable.release_manifest.trust_state_path().parent / "portable-update-pending"
        pending.mkdir(parents=True)
        with patch.object(portable, "require_user_install", return_value=(
                 "1.8.0", self.bin / "abood-appinstall", self.state)), \
             patch.object(portable, "current_release") as fetch, \
             patch.object(portable, "reconcile_trust") as reconcile, \
             patch("sys.stderr", new_callable=io.StringIO) as stderr:
            self.assertEqual(portable.main(["--desktop-check"]), 6)
        self.assertIn("APPINSTALL_UPDATE_ERROR=recovery-required:", stderr.getvalue())
        fetch.assert_not_called()
        reconcile.assert_not_called()
        self.assertTrue(pending.is_dir())


if __name__ == "__main__":
    unittest.main()
