#!/usr/bin/env python3
"""Disposable real-file portable AppInstall upgrade/rollback acceptance.

CI runs this as a non-root test user after installing an official portable
candidate. A locally manufactured NEXT version is used solely as a fixture;
the script never calls the network or any host package manager. It exercises
the production apply_update + subprocess integration + SourceTransaction path.
"""
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
from unittest.mock import patch

from signed_release_fixture import NAMES, generate_key, manifest_for, sha256sums

if len(sys.argv) != 2:
    raise SystemExit("Usage: ci_portable_upgrade.py <extracted-portable-source-directory>")

source = Path(sys.argv[1]).resolve()
home = Path.home()
state = Path(os.environ.get("XDG_DATA_HOME", str(home / ".local/share"))) / "appinstall"
config = Path(os.environ.get("XDG_CONFIG_HOME", str(home / ".config")))
launcher = home / ".local/bin/abood-appinstall"

if os.geteuid() == 0 or not (state / "portable_update.py").is_file():
    raise SystemExit("Run after a real non-root portable install.")
sys.path.insert(0, str(state))
import portable_update as updater  # noqa: E402
import settings  # noqa: E402

if Path(updater.__file__).resolve() != (state / "portable_update.py").resolve():
    raise SystemExit("Update helper was not loaded from the user installation.")

start_version = updater.installed_version(launcher)
parts = list(map(int, start_version.split(".")))
if len(parts) != 3:
    raise SystemExit("Bad installed version")
next_version = ".".join(map(str, (parts[0], parts[1], parts[2] + 1)))
fault_version = ".".join(map(str, (parts[0], parts[1], parts[2] + 2)))

# Genuine settings parser and MIME association record; preserve both and
# unrelated user-managed data through successful and failed updates.
settings.write({
    "theme": "dark",
    "favorites": ["flatpak:org.example.KeepFavorite"],
    "notifications": True,
    "uninstall_mode": "app_only",
})
keep = state / "user-keep-data.txt"
keep.write_text("user data must survive updates\n", encoding="utf-8")
legacy_registry = state / "launchers.json"
if not legacy_registry.exists():
    legacy_registry.write_text("{}", encoding="utf-8")
mime = config / "mimeapps.list"
association = state / "associations.json"
if not mime.is_file() or not association.is_file():
    raise AssertionError("Initial installation failed to record MIME associations")
snapshot = {f: f.read_bytes() for f in (settings.settings_path(), keep, mime, association, legacy_registry)}


def assert_preserved(expected_version):
    assert updater.installed_version(launcher) == expected_version
    assert (state / "portable_update.py").is_file()
    assert (state / "manager_ui/main.qml").is_file()
    assert settings.read()["theme"] == "dark"
    assert settings.read()["favorites"] == ["flatpak:org.example.KeepFavorite"]
    for path, old in snapshot.items():
        assert path.read_bytes() == old, f"User data changed during upgrade: {path}"
    assert not (state / ".source-update/journal.json").exists(), "Unrecovered transaction"


def archive_for(version, directory, inject_failure=False):
    """Construct a fully populated offline release fixture from the real source."""
    filename = f"appinstall-{version}-portable.tar.gz"
    output = directory / filename
    found_launcher = 0
    found_integration = 0
    with tarfile.open(output, "w:gz") as bundle:
        for path in sorted(source.rglob("*")):
            if path.is_symlink():
                raise AssertionError("Official portable input unexpectedly contains a link")
            if not path.is_file():
                continue
            relative = path.relative_to(source).as_posix()
            payload = path.read_bytes()
            if relative == "appinstall":
                original = ('VERSION="' + start_version + '"').encode()
                assert payload.count(original) == 1
                payload = payload.replace(original, ('VERSION="' + version + '"').encode())
                found_launcher += 1
            if relative == "integration.py" and inject_failure:
                anchor = b"from source_transaction import SourceTransaction, SourceTransactionError\n"
                assert payload.count(anchor) == 1
                injection = (
                    b"\n# Test-only failure injected in this synthetic archive.\n"
                    b"_original_publish = SourceTransaction._publish\n"
                    b"def _ci_fail_during_publish(self, stage, target):\n"
                    b"    if Path(target).name == 'manager_qml.py':\n"
                    b"        raise OSError('CI injected rollback test after partial publication')\n"
                    b"    return _original_publish(self, stage, target)\n"
                    b"SourceTransaction._publish = _ci_fail_during_publish\n"
                )
                payload = payload.replace(anchor, anchor + injection)
                found_integration += 1
            entry = tarfile.TarInfo(f"appinstall-{version}/{relative}")
            entry.mode = 0o755 if relative in ("appinstall", "install-user.sh") else 0o644
            entry.size = len(payload)
            bundle.addfile(entry, io.BytesIO(payload))
    assert found_launcher == 1
    if inject_failure:
        assert found_integration == 1
    return output


def offline_release(archive, version, sequence, key_home, wrong_checksum=False,
                    rotation=None, signer=None):
    """Replay local transport while running genuine verification and trust writes."""
    tag = "v" + version
    filename = archive.name
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    artifacts = {"portable": archive}
    for family, name in NAMES.items():
        if family != "portable":
            path = archive.parent / name.format(v=version)
            path.write_text(f"Unused {family} test asset\n", encoding="utf-8")
            artifacts[family] = path
    metadata = manifest_for(version, artifacts, sequence)
    manifest = sha256sums(metadata).encode()
    if wrong_checksum:
        manifest = manifest.replace(digest.encode(), b"0" * 64)
    if rotation:
        metadata["next_key"] = rotation[2]
    signed = json.dumps(metadata, sort_keys=True).encode()
    signature = subprocess.run(
        ["gpg", "--batch", "--armor", "--local-user",
         (signer or updater.release_manifest.KEY_FINGERPRINT) + "!", "--detach-sign"],
        input=signed, capture_output=True, check=True, timeout=30,
        env=dict(os.environ, GNUPGHOME=str(key_home)),
    ).stdout
    next_signature = b""
    if rotation:
        next_signature = subprocess.run(
            ["gpg", "--batch", "--armor", "--local-user", rotation[1] + "!", "--detach-sign"],
            input=signed, capture_output=True, check=True, timeout=30,
            env=dict(os.environ, GNUPGHOME=str(rotation[0])),
        ).stdout
    assets = [
        {"name": filename, "size": archive.stat().st_size,
         "browser_download_url": f"https://github.com/{updater.REPO}/releases/download/{tag}/{filename}"},
        {"name": "SHA256SUMS", "size": len(manifest),
         "browser_download_url": f"https://github.com/{updater.REPO}/releases/download/{tag}/SHA256SUMS"},
        {"name": "appinstall-release.json", "size": len(signed),
         "browser_download_url": f"https://github.com/{updater.REPO}/releases/download/{tag}/appinstall-release.json"},
        {"name": "appinstall-release.json.asc", "size": len(signature),
         "browser_download_url": f"https://github.com/{updater.REPO}/releases/download/{tag}/appinstall-release.json.asc"},
    ]
    if rotation:
        assets.append({"name": "appinstall-release.json.next.asc", "size": len(next_signature),
                       "browser_download_url": f"https://github.com/{updater.REPO}/releases/download/{tag}/appinstall-release.json.next.asc"})
    release = updater.parse_release({
        "tag_name": tag,
        "draft": False,
        "prerelease": False,
        "assets": assets,
    })

    def downloader(url, destination=None, limit=None):
        if url == release[4]["url"] and destination is None:
            return signed, hashlib.sha256(signed).hexdigest(), len(signed)
        if url == release[5]["url"] and destination is None:
            return signature, hashlib.sha256(signature).hexdigest(), len(signature)
        if rotation and url == release[6]["url"] and destination is None:
            return next_signature, hashlib.sha256(next_signature).hexdigest(), len(next_signature)
        if url == release[3]["url"] and destination is None:
            return manifest, hashlib.sha256(manifest).hexdigest(), len(manifest)
        if url == release[2]["url"] and destination is not None:
            data = archive.read_bytes()
            if limit is not None and len(data) > limit:
                raise AssertionError("Test archive exceeded updater's limit")
            destination.write_bytes(data)
            return None, hashlib.sha256(data).hexdigest(), len(data)
        raise AssertionError("Updater requested an unexpected or network URL")

    return release, downloader


installation = updater.require_user_install()
assert installation[0] == start_version
assert_preserved(start_version)
base = updater.release_manifest.read_trust_state()["sequence"]

with tempfile.TemporaryDirectory(prefix="appinstall-real-upgrade-") as tmp:
    fixtures = Path(tmp)
    key_home = fixtures / "gnupg"
    fingerprint, public = generate_key(key_home)
    updater.release_manifest.KEY_FINGERPRINT = fingerprint
    updater.release_manifest.PUBLIC_KEY = public
    good = archive_for(next_version, fixtures)
    release, download = offline_release(good, next_version, base + 1, key_home, wrong_checksum=True)
    try:
        updater.apply_update("v" + next_version, installation, release, downloader=download)
    except updater.PortableUpdateError:
        pass
    else:
        raise AssertionError("Bad SHA256SUMS must block the upgrade")
    assert_preserved(start_version)
    print("PASS: wrong checksum refused with no source/user data changes")

    release, download = offline_release(good, next_version, base + 1, key_home)
    assert updater.apply_update(
        "v" + next_version, installation, release, downloader=download
    ) == "v" + next_version
    assert_preserved(next_version)
    assert updater.release_manifest.read_trust_state()["sequence"] == base + 1
    pending = updater.release_manifest.trust_state_path().parent / "portable-update-pending"
    assert not pending.exists(), "Successful update left a pending trust record"
    print(f"PASS: verified real source transaction {start_version} -> {next_version}")

    preinstall = archive_for(fault_version, fixtures)
    release, download = offline_release(preinstall, fault_version, base + 2, key_home)
    installation = updater.require_user_install()
    real_run = subprocess.run

    def interrupt_installation(cmd, **kwargs):
        if len(cmd) > 1 and str(cmd[1]).endswith("integration.py"):
            raise OSError("interrupted before installation")
        return real_run(cmd, **kwargs)

    with patch.object(updater.subprocess, "run", side_effect=interrupt_installation):
        try:
            updater.apply_update("v" + fault_version, installation, release, downloader=download)
        except updater.PortableUpdateError:
            pass
        else:
            raise AssertionError("Pre-install interruption must refuse the update")
    assert_preserved(next_version)
    assert pending.is_dir(), "Pre-install interruption should retain signed evidence"
    assert updater.reconcile_trust(installation) is False
    assert not pending.exists(), "Clean pre-install rollback must clear pending evidence"
    assert_preserved(next_version)
    print("PASS: pre-install interruption recovers without wedging later updates")

    bad = archive_for(fault_version, fixtures, inject_failure=True)
    release, download = offline_release(bad, fault_version, base + 2, key_home)
    installation = updater.require_user_install()
    assert installation[0] == next_version
    try:
        updater.apply_update(
            "v" + fault_version, installation, release, downloader=download
        )
    except updater.PortableUpdateError as error:
        assert "Recoverable source update did not complete" in str(error)
    else:
        raise AssertionError("Injected filesystem publication failure must propagate")
    assert_preserved(next_version)
    assert updater.release_manifest.read_trust_state()["sequence"] == base + 1
    assert not pending.exists(), "Verified rollback left a pending trust record"
    print("PASS: partial multi-file update rolled back with settings/MIME preserved")

    after_rollback = fixtures / "after-rollback"
    after_rollback.mkdir()
    recovery_archive = archive_for(fault_version, after_rollback)
    release, download = offline_release(recovery_archive, fault_version, base + 3, key_home)
    with patch.object(updater.release_manifest, "advance_trust_state",
                      side_effect=OSError("injected trust floor write failure")):
        try:
            updater.apply_update("v" + fault_version, installation, release, downloader=download)
        except updater.TrustStateRecoveryRequired:
            pass
        else:
            raise AssertionError("Floor write failure must require recovery")
    assert_preserved(fault_version)
    assert updater.release_manifest.read_trust_state()["sequence"] == base + 1
    assert pending.is_dir()

    module = state / "manager_qml.py"
    original = module.read_bytes()
    module.write_bytes(original + b"\n# post-install corruption\n")
    installed = updater.require_user_install()
    try:
        updater.reconcile_trust(installed)
    except updater.TrustStateRecoveryRequired:
        pass
    else:
        raise AssertionError("Recovery must not trust a modified installed module")
    assert updater.release_manifest.read_trust_state()["sequence"] == base + 1
    assert pending.is_dir()
    with patch.object(updater, "current_release",
                      side_effect=AssertionError("Update looked up a release before reconciliation")):
        assert updater.main(["--desktop-update", "v" + fault_version]) != 0
    module.write_bytes(original)

    with patch.object(updater, "current_release",
                      side_effect=AssertionError("Explicit trust recovery must not use the network")):
        assert updater.main(["--recover-trust"]) == 0
    assert updater.release_manifest.read_trust_state()["sequence"] == base + 3
    assert not pending.exists()
    assert_preserved(fault_version)
    print("PASS: recovered the committed installation from local signed evidence")

    # Genuine key rotation: dual-signed transition, interrupted floor write,
    # local recovery, retirement of the original key and acceptance of the new.
    parts = list(map(int, fault_version.split(".")))
    rotation_version = ".".join(map(str, (parts[0], parts[1], parts[2] + 1)))
    following_version = ".".join(map(str, (parts[0], parts[1], parts[2] + 2)))
    new_home = fixtures / "gnupg-rotated"
    new_fingerprint, new_public = generate_key(new_home, "Rotation Fixture <rotate@example.invalid>")
    rotation_archive = archive_for(rotation_version, fixtures)
    release, download = offline_release(
        rotation_archive, rotation_version, base + 4, key_home,
        rotation=(new_home, new_fingerprint, new_public))
    installation = updater.require_user_install()
    with patch.object(updater.release_manifest, "advance_trust_state",
                      side_effect=OSError("injected rotation floor write failure")):
        try:
            updater.apply_update("v" + rotation_version, installation, release, downloader=download)
        except updater.TrustStateRecoveryRequired:
            pass
        else:
            raise AssertionError("Rotation floor write failure must require recovery")
    floor = updater.release_manifest.read_trust_state()
    assert floor["sequence"] == base + 3, "Interrupted rotation lowered or advanced the floor"
    assert "authorized_fingerprint" not in floor
    assert pending.is_dir(), "Interrupted rotation lost its signed evidence"
    installed = updater.require_user_install()
    assert updater.reconcile_trust(installed)
    floor = updater.release_manifest.read_trust_state()
    assert floor["sequence"] == base + 4
    assert floor["authorized_fingerprint"] == new_fingerprint
    assert not pending.exists()
    print("PASS: interrupted rotation recovered from dual-signed local evidence")

    (fixtures / "retired").mkdir()
    retired_archive = archive_for(following_version, fixtures / "retired")
    release, download = offline_release(retired_archive, following_version, base + 5, key_home)
    installation = updater.require_user_install()
    try:
        updater.apply_update("v" + following_version, installation, release, downloader=download)
    except updater.PortableUpdateError as error:
        assert "authentication" in str(error).lower() or "signature" in str(error).lower(), error
    else:
        raise AssertionError("The retired original key must no longer update")
    assert_preserved(rotation_version)
    print("PASS: the original signing authority is retired after the replacement")

    (fixtures / "authorized").mkdir()
    new_archive = archive_for(following_version, fixtures / "authorized")
    release, download = offline_release(new_archive, following_version, base + 5, new_home,
                                        signer=new_fingerprint)
    installation = updater.require_user_install()
    assert updater.apply_update(
        "v" + following_version, installation, release, downloader=download
    ) == "v" + following_version
    assert updater.release_manifest.read_trust_state()["sequence"] == base + 5
    assert_preserved(following_version)
    print("PASS: the authorized replacement key signs later releases")

print("PASS: portable source upgrade/rollback on this disposable Linux image")
