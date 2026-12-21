#!/usr/bin/env python3
"""Review-initiated self-updates for AppInstall *portable user installations*.

Works without a host package manager. Downloads ONLY the latest published
stable source archive and signed manifest from the official GitHub release.
SourceTransaction in integration.py owns recoverable publication.
"""
import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.parse
import urllib.request

import release_manifest
import staging as _staging
from source_transaction import file_digest, sync_dir

REPO = "aboodmohd/-AppInstall"
API_URL = "https://api.github.com/repos/" + REPO + "/releases/latest"
API_RELEASES = "https://api.github.com/repos/" + REPO + "/releases/"
VERSION = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")
MAX_JSON = 1024 * 1024
MAX_ARCHIVE = 100 * 1024 * 1024
MAX_SIGNATURE = 16 * 1024
MAX_UNPACKED = 180 * 1024 * 1024
MAX_MEMBERS = 4096
ALLOWED_HOSTS = frozenset((
    "api.github.com", "github.com", "release-assets.githubusercontent.com",
    "objects.githubusercontent.com",
))


class PortableUpdateError(Exception):
    """A safe refusal: do not change the installed application."""


class TrustStateRecoveryRequired(PortableUpdateError):
    """The update was installed, but the anti-replay floor was not recorded."""


class SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urllib.parse.urlsplit(newurl)
        if parsed.scheme != "https" or parsed.hostname not in ALLOWED_HOSTS:
            raise PortableUpdateError("Release download redirected outside the approved GitHub hosts.")
        if parsed.username or parsed.password or parsed.port not in (None, 443):
            raise PortableUpdateError("Release download redirected to an unexpected address.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _fetch(url, destination=None, limit=MAX_JSON):
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or parsed.hostname not in ALLOWED_HOSTS:
        raise PortableUpdateError("Refusing a non-GitHub or non-HTTPS download.")
    if parsed.username or parsed.password or parsed.port not in (None, 443):
        raise PortableUpdateError("Unexpected release address.")
    opener = urllib.request.build_opener(SafeRedirect())
    request = urllib.request.Request(url, headers={
        "User-Agent": "AppInstall-portable-update/1.8",
        "Accept": ("application/vnd.github+json"
                   if url == API_URL or url.startswith(API_RELEASES)
                   else "application/octet-stream"),
    })
    try:
        with opener.open(request, timeout=25) as response:
            total = 0
            digest = hashlib.sha256()
            parts = [] if destination is None else None
            sink = destination.open("xb") if destination is not None else None
            try:
                while True:
                    part = response.read(128 * 1024)
                    if not part:
                        break
                    total += len(part)
                    if total > limit:
                        raise PortableUpdateError("Release asset exceeds the bounded download limit.")
                    digest.update(part)
                    if sink:
                        sink.write(part)
                    else:
                        parts.append(part)
                if sink:
                    sink.flush()
                    os.fsync(sink.fileno())
            finally:
                if sink:
                    sink.close()
            return (b"".join(parts) if parts is not None else None, digest.hexdigest(), total)
    except (OSError, ValueError, urllib.error.URLError) as error:
        raise PortableUpdateError("Could not securely download release data: " + str(error)) from error


def parse_release(data):
    """Return (version, tag, archive_asset, manifest_asset) from stable metadata."""
    if not isinstance(data, dict) or data.get("draft") is not False or data.get("prerelease") is not False:
        raise PortableUpdateError("Only an official, published stable release is supported.")
    tag = data.get("tag_name", "")
    if not isinstance(tag, str) or not tag.startswith("v") or not VERSION.fullmatch(tag[1:]):
        raise PortableUpdateError("Invalid stable release version.")
    version = tag[1:]
    archive_name = "appinstall-" + version + "-portable.tar.gz"
    names = (archive_name, "SHA256SUMS", "appinstall-release.json",
             "appinstall-release.json.asc", "appinstall-release.json.next.asc")
    assets = data.get("assets")
    if not isinstance(assets, list):
        raise PortableUpdateError("Release assets are missing.")
    selected = {}
    for asset in assets:
        if not isinstance(asset, dict) or asset.get("name") not in names:
            continue
        name = asset["name"]
        if name in selected:
            raise PortableUpdateError("Duplicate release asset: " + name)
        url = asset.get("browser_download_url")
        expected = f"https://github.com/{REPO}/releases/download/{tag}/{name}"
        size = asset.get("size")
        limit = MAX_ARCHIVE if name == archive_name else (
            MAX_SIGNATURE if name.endswith(".asc") else MAX_JSON)
        if url != expected or type(size) is not int or not (0 < size <= limit):
            raise PortableUpdateError("Release asset URL or size is not trusted: " + name)
        selected[name] = {"name": name, "url": url, "size": size}
    if any(name not in selected for name in names[:-1]):
        raise PortableUpdateError("This release does not include the verified portable source asset.")
    return (version, tag, selected[archive_name], selected["SHA256SUMS"],
            selected["appinstall-release.json"],
            selected["appinstall-release.json.asc"], selected.get(names[-1]))


def current_release():
    payload, _, _ = _fetch(API_URL, limit=MAX_JSON)
    try:
        return parse_release(json.loads(payload.decode("utf-8")))
    except (ValueError, UnicodeError, TypeError) as error:
        raise PortableUpdateError("Invalid GitHub stable release response.") from error


def release_for_tag(tag):
    """Return the official published stable release metadata for one exact tag."""
    if not isinstance(tag, str) or not tag.startswith("v") or not VERSION.fullmatch(tag[1:]):
        raise PortableUpdateError("Invalid stable release tag.")
    url = API_RELEASES + "tags/" + urllib.parse.quote(tag, safe="")
    payload, _, _ = _fetch(url, limit=MAX_JSON)
    try:
        release = parse_release(json.loads(payload.decode("utf-8")))
    except (ValueError, UnicodeError, TypeError) as error:
        raise PortableUpdateError("Invalid GitHub stable release response.") from error
    if release[1] != tag:
        raise PortableUpdateError("Published release tag does not match the requested tag.")
    return release


def _version(text):
    if not isinstance(text, str) or not VERSION.fullmatch(text):
        raise PortableUpdateError("Invalid installed AppInstall version.")
    return tuple(int(part) for part in text.split("."))


def installed_version(launcher):
    if launcher.is_symlink() or not launcher.is_file():
        raise PortableUpdateError("Portable AppInstall user launcher is missing or is a symlink.")
    # U-F8: require exactly one VERSION line. A crafted launcher carrying
    # several must be refused, not silently reported by its first match.
    matches = re.findall(rb'(?m)^VERSION="([0-9]+\.[0-9]+\.[0-9]+)"$',
                         launcher.read_bytes()[:128 * 1024])
    if not matches:
        raise PortableUpdateError("Portable launcher has no recognizable release version.")
    if len(matches) > 1:
        raise PortableUpdateError("Portable launcher carries multiple release versions; refusing an ambiguous identity.")
    result = matches[0].decode("ascii")
    _version(result)
    return result


def native_package_present():
    """Do not create a shadow update over an existing native installation."""
    checks = (
        ("pacman", ("pacman", "-Qq", "abood-appinstall")),
        ("dpkg-query", ("dpkg-query", "-W", "-f=" + chr(36) + "{Status}", "abood-appinstall")),
        ("rpm", ("rpm", "-q", "abood-appinstall")),
    )
    for binary, args in checks:
        if not shutil.which(binary):
            continue
        try:
            result = subprocess.run(args, capture_output=True, text=True, timeout=8)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise PortableUpdateError("Could not verify native package ownership.") from error
        if result.returncode == 0:
            if binary != "dpkg-query" or result.stdout.strip() == "install ok installed":
                return True
    return False


def require_user_install(state=None, home=None):
    if os.geteuid() == 0:
        raise PortableUpdateError("Run the portable updater as the regular desktop user, not root.")
    home = Path.home() if home is None else Path(home)
    data = Path(os.environ.get("XDG_DATA_HOME", home / ".local/share"))
    expected = data / "appinstall"
    actual = Path(__file__).resolve().parent if state is None else Path(state)
    if actual.resolve() != expected.resolve():
        raise PortableUpdateError("Portable updates are available only for an installed user-source copy.")
    if actual.is_symlink() or not (actual / "integration.py").is_file() or (actual / "integration.py").is_symlink():
        raise PortableUpdateError("No intact portable source installation was found.")
    launcher = home / ".local/bin/abood-appinstall"
    version = installed_version(launcher)
    if native_package_present():
        raise PortableUpdateError("Native AppInstall package detected; use the distro's package update instead.")
    return version, launcher, actual


def expected_digest(manifest, filename):
    try:
        lines = manifest.decode("utf-8").splitlines()
    except UnicodeError as error:
        raise PortableUpdateError("Checksum manifest is not UTF-8.") from error
    hashes = []
    for line in lines:
        match = re.fullmatch(r"([0-9a-fA-F]{64})  ([A-Za-z0-9._-]+)", line)
        if not match:
            raise PortableUpdateError("Checksum manifest contains an invalid entry.")
        if match[2] == filename:
            hashes.append(match[1].lower())
    if len(hashes) != 1:
        raise PortableUpdateError("Checksum manifest does not identify the archive exactly once.")
    return hashes[0]


def unpack_archive(archive, directory, version):
    """Extract regular files only, with bounded total expanded size and no links."""
    prefix = "appinstall-" + version
    folder = directory / prefix
    count = 0
    total = 0
    seen = set()
    try:
        with tarfile.open(archive, mode="r:gz") as bundle:
            for item in bundle:
                count += 1
                if count > MAX_MEMBERS:
                    raise PortableUpdateError("Portable archive contains too many entries.")
                rel = PurePosixPath(item.name)
                if (rel.is_absolute() or not rel.parts or rel.parts[0] != prefix
                        or any(x in ("", ".", "..") for x in item.name.split("/"))
                        or item.name in seen or (not item.isfile() and not item.isdir())):
                    raise PortableUpdateError("Portable archive includes an unsafe path or entry.")
                seen.add(item.name)
                target = directory.joinpath(*rel.parts)
                if item.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                if item.size < 0 or item.size > MAX_UNPACKED:
                    raise PortableUpdateError("Portable file exceeds the extraction limit.")
                total += item.size
                if total > MAX_UNPACKED:
                    raise PortableUpdateError("Portable archive expands beyond its limit.")
                target.parent.mkdir(parents=True, exist_ok=True)
                source = bundle.extractfile(item)
                if source is None:
                    raise PortableUpdateError("Portable archive file could not be read.")
                with target.open("xb") as dest, source:
                    copied = shutil.copyfileobj(source, dest, length=128 * 1024)
                if target.stat().st_size != item.size:
                    raise PortableUpdateError("Portable archive entry length is invalid.")
                target.chmod(0o755 if rel.as_posix() in (
                    prefix + "/appinstall", prefix + "/install-user.sh") else 0o644)
    except (tarfile.TarError, EOFError, OSError) as error:
        raise PortableUpdateError("Could not unpack the verified portable archive: " + str(error)) from error
    required = ("appinstall", "integration.py", "source_transaction.py",
                "portable_update.py", "manager_qml.py", "manager_ui/main.qml",
                "io.github.aboodmohd.AppInstall.desktop", "io.github.aboodmohd.AppInstall.AppImageReview.desktop")
    if any(not (folder / name).is_file() for name in required):
        raise PortableUpdateError("Portable archive lacks required installation files.")
    if installed_version(folder / "appinstall") != version:
        raise PortableUpdateError("Archive launcher version does not match the release.")
    return folder


def _persist_signed_update(pending, files):
    """Publish all recovery inputs together before invoking source registration."""
    staging = Path(tempfile.mkdtemp(prefix=".portable-update-", dir=pending.parent))
    try:
        for source in files:
            fd = os.open(staging / source.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as saved, source.open("rb") as original:
                shutil.copyfileobj(original, saved)
                saved.flush()
                os.fsync(saved.fileno())
        sync_dir(staging)
        staging.rename(pending)
        sync_dir(pending.parent)
    finally:
        if staging.exists():
            shutil.rmtree(staging)


def _retire_signed_update(pending):
    # An interrupted cleanup must not leave an incomplete live record.
    with tempfile.TemporaryDirectory(prefix=".portable-retired-", dir=pending.parent) as retired:
        pending.rename(Path(retired) / "evidence")
        sync_dir(pending.parent)


@contextmanager
def _portable_update_lock():
    root = release_manifest.trust_state_path().parent
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(root / ".portable-update.lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield root / "portable-update-pending"


def _staging_root_or_error(expected_bytes=0):
    """Staging selection as a clean PortableUpdateError (never a traceback)."""
    try:
        return _staging.staging_root(expected_bytes=expected_bytes)
    except OSError as error:
        raise PortableUpdateError(str(error)) from error


def _publish_verified_update(installation, version, folder, evidence, authenticated, digest,
                             next_fingerprint=None):
    current, launcher, state = installation
    with _portable_update_lock() as pending:
        if os.path.lexists(pending):
            raise TrustStateRecoveryRequired(
                "An earlier portable update has pending signed evidence; recovery is required.")
        _bootstrap_legacy_floor_if_needed(installation)
        again, actual_launcher, actual_state = require_user_install()
        if (again != current or actual_launcher.resolve() != launcher.resolve()
                or actual_state.resolve() != state.resolve()):
            raise PortableUpdateError("Installed portable version changed; check again.")
        old_launcher = launcher.read_bytes()
        _persist_signed_update(pending, evidence)
        result = subprocess.run([sys.executable, str(folder / "integration.py")],
                                cwd=str(folder), capture_output=True, text=True,
                                timeout=180)
        if result.returncode != 0:
            if (launcher.is_file() and not launcher.is_symlink() and launcher.read_bytes() == old_launcher
                    and not os.path.lexists(state / ".source-update")
                    and not os.path.lexists(state / ".source-update-quarantine")):
                _retire_signed_update(pending)
            raise PortableUpdateError(
                "Recoverable source update did not complete: " +
                (result.stderr or result.stdout)[-1200:])
        if installed_version(launcher) != version or launcher.read_bytes() != (folder / "appinstall").read_bytes():
            raise TrustStateRecoveryRequired("Installed launcher does not match the verified archive.")
        try:
            release_manifest.advance_trust_state(authenticated, digest,
                                                 next_fingerprint=next_fingerprint)
            _retire_signed_update(pending)
        except (OSError, release_manifest.TrustStateError) as error:
            raise TrustStateRecoveryRequired(
                "The update was installed, but trust recovery did not complete: " + str(error)
            ) from error


def apply_update(tag, installation, release, downloader=_fetch):
    """Install verified user-source files via the existing recoverable transaction."""
    version, release_tag, archive, manifest, signed_manifest, signature, next_signature = release
    if tag != release_tag:
        raise PortableUpdateError("Published release changed; check for updates again.")
    current = installation[0]
    if _version(version) <= _version(current):
        raise PortableUpdateError("Refusing to reinstall or downgrade an existing version.")
    reconcile_trust(installation)
    with tempfile.TemporaryDirectory(prefix="appinstall-portable-update-",
                                     dir=_staging_root_or_error(expected_bytes=MAX_ARCHIVE)) as temp:
        directory = Path(temp)
        checksum, _, checksum_size = downloader(manifest["url"], limit=MAX_JSON)
        if checksum_size != manifest["size"]:
            raise PortableUpdateError("Checksum manifest length changed during download.")
        signed, _, signed_size = downloader(signed_manifest["url"], limit=MAX_JSON)
        if signed_size != signed_manifest["size"]:
            raise PortableUpdateError("Signed release manifest length changed during download.")
        signature_bytes, _, signature_size = downloader(signature["url"], limit=MAX_SIGNATURE)
        if signature_size != signature["size"]:
            raise PortableUpdateError("Release signature length changed during download.")
        next_signature_bytes = None
        if next_signature is not None:
            next_signature_bytes, _, next_signature_size = downloader(
                next_signature["url"], limit=MAX_SIGNATURE)
            if next_signature_size != next_signature["size"]:
                raise PortableUpdateError("Rotation signature length changed during download.")
        manifest_file = directory / "appinstall-release.json"
        signature_file = directory / "appinstall-release.json.asc"
        next_signature_file = directory / "appinstall-release.json.next.asc"
        sums_file = directory / "SHA256SUMS"
        manifest_file.write_bytes(signed)
        signature_file.write_bytes(signature_bytes)
        sums_file.write_bytes(checksum)
        evidence_files = [manifest_file, signature_file, sums_file]
        if next_signature_bytes is not None:
            next_signature_file.write_bytes(next_signature_bytes)
            evidence_files.append(next_signature_file)
        floor = _read_floor(allow_legacy_missing=True)
        try:
            authenticated = release_manifest.verify_manifest(
                manifest_file, signature_file, sums_path=sums_file, tag=release_tag,
                expected_names={"portable": archive["name"]},
                next_signature_path=next_signature_file if next_signature_bytes is not None else None,
                authorized_public_key=floor.get('authorized_public_key'),
                authorized_fingerprint=floor.get('authorized_fingerprint'))
            verified_archive = release_manifest.artifact(authenticated, "portable")
            trust_digest = release_manifest.check_sequence(authenticated, floor)
            next_fingerprint = (release_manifest.public_key_fingerprint(authenticated['next_key'])
                                if authenticated.get('next_key') else None)
        except release_manifest.ManifestError as error:
            raise PortableUpdateError("Release authentication failed: " + str(error)) from error
        archive_file = directory / archive["name"]
        _, received, archive_size = downloader(archive["url"], destination=archive_file, limit=MAX_ARCHIVE)
        if archive_size != archive["size"] or archive_size != verified_archive["size"] \
                or received != verified_archive["sha256"]:
            raise PortableUpdateError("Archive hash or size does not match SHA256SUMS.")
        folder = unpack_archive(archive_file, directory, version)
        try:
            _publish_verified_update(installation, version, folder, evidence_files + [archive_file],
                                     authenticated, trust_digest, next_fingerprint)
        except OSError as error:
            raise PortableUpdateError("Could not preserve portable update evidence: " + str(error)) from error
    return release_tag


def reanchor_trust(installation, tag=None, downloader=_fetch):
    """Re-anchor the trust floor to the installed version's signed official release."""
    current, launcher, state = installation
    expected_tag = "v" + current
    if tag is not None and tag != expected_tag:
        raise PortableUpdateError(
            "Re-anchoring accepts only the installed version's release tag (" + expected_tag + ").")
    release = release_for_tag(expected_tag)
    version, release_tag, archive, manifest, signed_manifest, signature, next_signature = release
    if release_tag != expected_tag or version != current:
        raise PortableUpdateError("Published release does not describe the installed version.")
    with tempfile.TemporaryDirectory(prefix="appinstall-reanchor-",
                                     dir=_staging_root_or_error(expected_bytes=MAX_ARCHIVE)) as temp:
        directory = Path(temp)
        checksum, _, checksum_size = downloader(manifest["url"], limit=MAX_JSON)
        if checksum_size != manifest["size"]:
            raise PortableUpdateError("Checksum manifest length changed during download.")
        signed, _, signed_size = downloader(signed_manifest["url"], limit=MAX_JSON)
        if signed_size != signed_manifest["size"]:
            raise PortableUpdateError("Signed release manifest length changed during download.")
        signature_bytes, _, signature_size = downloader(signature["url"], limit=MAX_SIGNATURE)
        if signature_size != signature["size"]:
            raise PortableUpdateError("Release signature length changed during download.")
        next_signature_bytes = None
        if next_signature is not None:
            next_signature_bytes, _, next_signature_size = downloader(
                next_signature["url"], limit=MAX_SIGNATURE)
            if next_signature_size != next_signature["size"]:
                raise PortableUpdateError("Rotation signature length changed during download.")
        manifest_file = directory / "appinstall-release.json"
        signature_file = directory / "appinstall-release.json.asc"
        next_signature_file = directory / "appinstall-release.json.next.asc"
        sums_file = directory / "SHA256SUMS"
        manifest_file.write_bytes(signed)
        signature_file.write_bytes(signature_bytes)
        sums_file.write_bytes(checksum)
        if next_signature_bytes is not None:
            next_signature_file.write_bytes(next_signature_bytes)
        floor = _read_floor()
        try:
            authenticated = release_manifest.verify_manifest(
                manifest_file, signature_file, sums_path=sums_file, tag=release_tag,
                expected_names={"portable": archive["name"]},
                next_signature_path=next_signature_file if next_signature_bytes is not None else None,
                authorized_public_key=floor.get("authorized_public_key"),
                authorized_fingerprint=floor.get("authorized_fingerprint"))
            if authenticated["release"] != current:
                raise PortableUpdateError("Signed release does not describe the installed version.")
            verified_archive = release_manifest.artifact(authenticated, "portable")
        except release_manifest.ManifestError as error:
            raise PortableUpdateError("Release authentication failed: " + str(error)) from error
        next_fingerprint = (release_manifest.public_key_fingerprint(authenticated["next_key"])
                            if authenticated.get("next_key") else None)
        archive_file = directory / archive["name"]
        _, received, archive_size = downloader(archive["url"], destination=archive_file, limit=MAX_ARCHIVE)
        if archive_size != archive["size"] or archive_size != verified_archive["size"] \
                or received != verified_archive["sha256"]:
            raise PortableUpdateError("Archive hash or size does not match SHA256SUMS.")
        folder = unpack_archive(archive_file, directory, version)
        with _portable_update_lock() as pending:
            if os.path.lexists(pending):
                raise TrustStateRecoveryRequired(
                    "An earlier portable update has pending signed evidence; recovery is required.")
            source_fd = os.open(state / ".source-update.lock",
                                os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
            with os.fdopen(source_fd, "w") as source_lock:
                fcntl.flock(source_lock, fcntl.LOCK_EX)
                if (os.path.lexists(state / ".source-update")
                        or os.path.lexists(state / ".source-update-quarantine")):
                    raise TrustStateRecoveryRequired(
                        "Recover the interrupted source transaction before re-anchoring trust.")
                floor = _read_floor()
                again, actual_launcher, actual_state = require_user_install()
                if (again != current or actual_launcher.resolve() != launcher.resolve()
                        or actual_state.resolve() != state.resolve()):
                    raise TrustStateRecoveryRequired(
                        "Installed portable version changed during trust re-anchoring.")
                _check_installed_payload(folder, launcher, state)
                try:
                    trust_digest = release_manifest.check_sequence(authenticated, floor)
                    release_manifest.advance_trust_state(
                        authenticated, trust_digest, next_fingerprint=next_fingerprint)
                except release_manifest.TrustStateError as error:
                    raise TrustStateRecoveryRequired(
                        "Portable trust re-anchoring was refused: " + str(error)) from error
    return expected_tag


def _read_floor(allow_legacy_missing=False):
    try:
        return release_manifest.read_trust_state()
    except (OSError, release_manifest.TrustStateError) as error:
        if allow_legacy_missing and not os.path.lexists(release_manifest.trust_state_path()):
            try:
                if release_manifest.read_security_era() is None:
                    return {'schema': 1, 'sequence': 0, 'release': ''}
            except (OSError, release_manifest.TrustStateError):
                pass
        raise TrustStateRecoveryRequired(str(error)) from error


def _bootstrap_legacy_floor_if_needed(installation):
    path = release_manifest.trust_state_path()
    if os.path.lexists(path):
        return False
    if release_manifest.read_security_era() is not None:
        raise TrustStateRecoveryRequired('Security-era marker exists without a trust floor; recovery is required.')
    _, launcher, state = installation
    evidence = {
        'installed_version': installed_version(launcher),
        'transaction_context': 'portable-migration',
        'launcher': str(launcher),
        'registry': str(state / 'launchers.json'),
        'deployment': str(state / 'deployment.json'),
    }
    try:
        release_manifest.bootstrap_trust_state(evidence)
        return True
    except (OSError, release_manifest.TrustStateError) as error:
        raise PortableUpdateError('Legacy portable migration evidence is not valid: ' + str(error)) from error


def _check_recovery_status(installation):
    floor = _read_floor(allow_legacy_missing=True)
    pending = release_manifest.trust_state_path().parent / "portable-update-pending"
    if os.path.lexists(pending) or (floor["release"] and floor["release"] != installation[0]):
        raise TrustStateRecoveryRequired("Portable installation and trust state need reconciliation.")


def _check_installed_payload(folder, launcher, state):
    pairs = [(folder / "appinstall", launcher)]
    pairs.extend((path, state / path.name) for path in folder.glob("*.py"))
    pairs.extend((path, state / path.relative_to(folder))
                 for directory in ("manager_ui", "install_ui")
                 for path in (folder / directory).rglob("*") if path.is_file())
    deployment = state / "deployment.json"
    if deployment.is_file() and not deployment.is_symlink():
        try:
            recorded = json.loads(deployment.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise TrustStateRecoveryRequired("Installed deployment manifest is invalid.") from error
        files = recorded.get("files") if isinstance(recorded, dict) and recorded.get("format") == 2 else None
        if not isinstance(files, dict):
            raise TrustStateRecoveryRequired("Installed deployment manifest is invalid.")
        root = state.resolve()
        for name in files:
            installed = Path(name)
            if not installed.is_absolute():
                raise TrustStateRecoveryRequired("Deployment manifest contains a relative path.")
            try:
                relative = installed.resolve().relative_to(root)
            except (OSError, ValueError):
                # Icons are copied verbatim from the signed archive. Desktop
                # entries are rewritten at install time, so they cannot be
                # compared byte-for-byte here.
                icon = re.search(r"/icons/hicolor/([0-9]+)x[0-9]+/apps/[^/]+\.png$", str(installed))
                if icon:
                    expected = folder / ("appinstall-" + icon.group(1) + ".png")
                    if expected.is_file():
                        pairs.append((expected, installed))
                continue
            expected = folder / relative
            if expected.is_file():
                pairs.append((expected, installed))
    for expected, installed in pairs:
        if (not installed.is_file() or installed.resolve() != installed.absolute()
                or file_digest(installed) != file_digest(expected)):
            raise TrustStateRecoveryRequired(
                "Installed file does not match signed recovery evidence: " + str(installed))


def _verify_pending_update(pending, installation):
    _, launcher, state = installation
    if pending.is_symlink() or not pending.is_dir():
        raise TrustStateRecoveryRequired("Pending signed recovery evidence is not a directory.")
    manifest_file = pending / "appinstall-release.json"
    if manifest_file.is_symlink() or not manifest_file.is_file() or manifest_file.stat().st_size > MAX_JSON:
        raise TrustStateRecoveryRequired("Pending signed manifest is missing or invalid.")
    pending_manifest = release_manifest.parse_manifest(manifest_file.read_bytes())
    pending_version = pending_manifest["release"]
    name = "appinstall-" + pending_version + "-portable.tar.gz"
    sums = pending / "SHA256SUMS"
    archive = pending / name
    if sums.is_symlink() or not sums.is_file() or sums.stat().st_size > MAX_JSON:
        raise TrustStateRecoveryRequired("Pending signed checksums are missing or invalid.")
    next_signature = pending / "appinstall-release.json.next.asc"
    floor = _read_floor()
    authenticated = release_manifest.verify_manifest(
        manifest_file, pending / "appinstall-release.json.asc",
        sums_path=sums, tag="v" + pending_version, expected_names={"portable": name},
        next_signature_path=next_signature if next_signature.is_file() else None,
        authorized_public_key=floor.get('authorized_public_key'),
        authorized_fingerprint=floor.get('authorized_fingerprint'))
    verified = release_manifest.artifact(authenticated, "portable")
    if (archive.is_symlink() or not archive.is_file()
            or archive.stat().st_size != verified["size"] or verified["size"] > MAX_ARCHIVE
            or file_digest(archive) != verified["sha256"]):
        raise TrustStateRecoveryRequired("Pending recovery archive does not match the signed manifest.")
    # Only the installed release must match the payload. Evidence for a newer
    # release whose source transaction rolled back is retired by the caller.
    if authenticated["release"] == installation[0]:
        with tempfile.TemporaryDirectory(prefix="appinstall-trust-reconcile-",
                                         dir=_staging_root_or_error()) as temp:
            folder = unpack_archive(archive, Path(temp), pending_version)
            _check_installed_payload(folder, launcher, state)
    return authenticated


def reconcile_trust(installation):
    """Reconcile a committed installation from retained, authenticated evidence."""
    current, launcher, state = installation
    floor = _read_floor(allow_legacy_missing=True)
    pending = release_manifest.trust_state_path().parent / "portable-update-pending"
    if not os.path.lexists(pending) and not (floor["release"] and floor["release"] != current):
        return False
    try:
        with _portable_update_lock() as pending:
            source_fd = os.open(state / ".source-update.lock",
                                os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
            with os.fdopen(source_fd, "w") as source_lock:
                fcntl.flock(source_lock, fcntl.LOCK_EX)
                floor = _read_floor()
                if installed_version(launcher) != current:
                    raise TrustStateRecoveryRequired("Installed version changed during recovery.")
                if not os.path.lexists(pending):
                    if not floor["release"] or floor["release"] == current:
                        return False
                    raise TrustStateRecoveryRequired("Installed version and trust floor differ without recovery evidence.")
                if (os.path.lexists(state / ".source-update")
                        or os.path.lexists(state / ".source-update-quarantine")):
                    raise TrustStateRecoveryRequired("Recover the interrupted source transaction before trust recovery.")
                authenticated = _verify_pending_update(pending, installation)
                if authenticated["release"] != current:
                    if floor.get("release") != current or floor.get("sequence", 0) <= 0:
                        raise TrustStateRecoveryRequired(
                            "Pending signed evidence does not describe the installed release.")
                    # The signed source transaction rolled back cleanly: no
                    # installation happened, so retire the pending record.
                    _retire_signed_update(pending)
                    return False
                digest = release_manifest.check_sequence(authenticated)
                next_fingerprint = (release_manifest.public_key_fingerprint(authenticated['next_key'])
                                    if authenticated.get('next_key') else None)
                release_manifest.advance_trust_state(authenticated, digest,
                                                     next_fingerprint=next_fingerprint)
                _retire_signed_update(pending)
                return True
    except TrustStateRecoveryRequired:
        raise
    except (OSError, ValueError, release_manifest.ManifestError, PortableUpdateError) as error:
        raise TrustStateRecoveryRequired("Portable signed evidence could not be reconciled: " + str(error)) from error


def main(argv=None):
    parser = argparse.ArgumentParser(description="AppInstall portable user-source updater (published stable only)")
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--desktop-check", "--check", action="store_true")
    actions.add_argument("--desktop-update", "--update", metavar="VERSION_TAG")
    actions.add_argument("--recover-trust", action="store_true")
    # U-F1 recheck: --reanchor-trust is the canonical name (matching the native
    # installer); --re-anchor-trust is kept as a compatibility alias.
    actions.add_argument("--reanchor-trust", "--re-anchor-trust", metavar="TAG",
                         nargs="?", const="",
                         help="re-verify the installed version's official release and re-anchor trust")
    options = parser.parse_args(argv)
    try:
        installation = require_user_install()
        if options.reanchor_trust is not None:
            reanchor_trust(installation, options.reanchor_trust or None)
            print("Trust state re-anchored for installed v" + installation[0] + ".")
            return 0
        if options.recover_trust:
            if reconcile_trust(installation):
                print("Trust state reconciled for installed v" + installation[0] + ".")
            else:
                print("No portable trust recovery is pending.")
            return 0
        if options.desktop_check:
            _check_recovery_status(installation)
        recovered = not options.desktop_check and reconcile_trust(installation)
        if recovered and options.desktop_update == "v" + installation[0]:
            print("APPINSTALL_UPDATED=v" + installation[0])
            return 0
        release = current_release()
        current = _version(installation[0])
        latest = _version(release[0])
        if options.desktop_check:
            if latest > current:
                print("APPINSTALL_UPDATE=" + release[1])
            return 0
        if latest <= current:
            raise PortableUpdateError("No newer published stable release is available.")
        tag = apply_update(options.desktop_update, installation, release)
        print("APPINSTALL_UPDATED=" + tag)
        return 0
    except TrustStateRecoveryRequired as error:
        print("APPINSTALL_UPDATE_ERROR=recovery-required: " + " ".join(str(error).splitlines()),
              file=sys.stderr)
        return 6
    except (PortableUpdateError, subprocess.TimeoutExpired) as error:
        print("AppInstall portable update refused: " + str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
