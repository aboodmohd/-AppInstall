#!/usr/bin/env python3
"""Unified installation engine (M2): detect -> inspect -> plan -> install -> verify.

Detection is by file content (magic bytes and archive listings), never by
filename alone. Inspection never executes package contents. Execution is
delegated to the existing proven backends:

- AppImage:        appimage_backend.install (FUSE or extracted copy)
- Flatpak:         flatpak --user (bundle / ref / repo)
- DEB/RPM native:  native_backend (apt/dnf/zypper via pkexec) on native hosts
- DEB/RPM other:   container_backend.Engine (rootless Podman/Distrobox)

Arch packages (pacman -U) and portable archives (safe user-space
extraction) became mutating in M6, after the M4 recovery foundation.
Snap/``.run``/``.bin`` remain inspection-only pending separate owner
approval.

Usage:
    install_engine.py --detect FILE
    install_engine.py --inspect FILE [--preview]
    install_engine.py --plan FILE
    install_engine.py --install [--extract] [--yes] FILE
"""
import configparser
from contextlib import contextmanager as _contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import zipfile

HEAD_LIMIT = 64 * 1024
MAX_MEMBERS = 10000
MEMBER_READ_LIMIT = 256 * 1024
LIST_TIMEOUT = 120

_ELF_MACHINES = {3: 'x86', 40: 'arm', 62: 'x86_64', 183: 'aarch64'}
_APPID = re.compile(r'^[A-Za-z0-9_]+(\.[A-Za-z0-9_-]+)+$')


class UnknownFormatError(ValueError):
    """Raised when content matches no supported format."""


class InstallationCancelled(RuntimeError):
    """The confirmer declined the installation plan."""


class VerificationError(RuntimeError):
    """Post-install verification failed; success is never claimed."""


def _head(path, limit=HEAD_LIMIT):
    with open(path, 'rb') as handle:
        return handle.read(limit)


def _size_and_hash(path):
    digest = hashlib.sha256()
    size = 0
    with open(path, 'rb') as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            size += len(chunk)
            digest.update(chunk)
    return size, digest.hexdigest()


# ── archive listing (passive; never extracts to a caller-visible tree) ──────

def _zip_entry_count(path):
    """Central-directory entry count from the EOCD record, read without
    materializing the whole directory. None when not a plain zip."""
    import struct as _struct
    try:
        with open(path, 'rb') as handle:
            handle.seek(0, 2)
            size = handle.tell()
            tail = min(size, 65557)
            handle.seek(size - tail)
            data = handle.read()
    except OSError:
        return None
    index = data.rfind(b'PK\x05\x06')
    if index < 0 or index + 22 > len(data):
        return None
    return _struct.unpack_from('<H', data, index + 10)[0]


def _zip_members(path):
    count = _zip_entry_count(path)
    if count is not None and count > MAX_MEMBERS:
        raise ValueError('Archive has too many entries')
    members = []
    with zipfile.ZipFile(path) as archive:
        # E-F17: read one entry past the cap so "more than MAX_MEMBERS" can be
        # distinguished from "exactly MAX_MEMBERS" (the tar/bsdtar paths already
        # allow exactly MAX_MEMBERS; the old >= check wrongly rejected them).
        for info in archive.infolist()[:MAX_MEMBERS + 1]:
            mode = (info.external_attr >> 16) & 0xFFFF
            members.append({'name': info.filename, 'size': info.file_size,
                            'mode': mode, 'is_dir': info.is_dir(),
                            'is_link': (mode & 0o170000) == 0o120000})
    if len(members) > MAX_MEMBERS:
        raise ValueError('Archive has too many entries')
    return members


def _tar_members(path):
    members = []
    with tarfile.open(path, 'r:*') as archive:
        while True:
            member = archive.next()
            if member is None:
                break
            members.append({'name': member.name, 'size': member.size,
                            'mode': member.mode, 'is_dir': member.isdir(),
                            'is_link': member.issym() or member.islnk()})
            if len(members) > MAX_MEMBERS:
                raise ValueError('Archive has too many entries')
    return members


def _bsdtar_members(path):
    if not shutil.which('bsdtar'):
        raise ValueError('bsdtar is required to list this archive type')
    # Stream the listing and kill past the cap: a crafted archive must not
    # be buffered whole in memory before the bound is checked.
    proc = subprocess.Popen(['bsdtar', '-tf', str(Path(path).resolve())],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    names = []
    try:
        for line in proc.stdout:
            names.append(line.decode(errors='replace').rstrip('\n'))
            if len(names) > MAX_MEMBERS:
                proc.kill()
                proc.wait(timeout=10)
                raise ValueError('Archive has too many entries')
        if proc.wait(timeout=LIST_TIMEOUT):
            raise ValueError('bsdtar could not list the archive')
    except ValueError:
        raise
    except Exception:
        try:
            proc.kill()
            proc.wait(timeout=10)
        except Exception:
            pass
        raise ValueError('bsdtar could not list the archive')
    return [{'name': n, 'size': None, 'mode': None, 'is_dir': n.endswith('/'),
             'is_link': False} for n in names]


# E-F16: memoise passive archive listings per (path, size, mtime) so the
# detect/inspect/plan passes of one process do not re-list the same archive
# several times. A changed file invalidates the entry; the cache is bounded.
_ARCHIVE_LISTING_CACHE = {}
_ARCHIVE_LISTING_CACHE_LIMIT = 8


def archive_members(path):
    """List archive members passively. Raises ValueError when unlistable."""
    path = Path(path)
    try:
        info = path.stat()
        cache_key = (str(path.resolve(strict=False)), info.st_size, info.st_mtime_ns)
    except OSError:
        cache_key = None
    if cache_key is not None and cache_key in _ARCHIVE_LISTING_CACHE:
        return _ARCHIVE_LISTING_CACHE[cache_key]
    if zipfile.is_zipfile(path):
        members = _zip_members(path)
    else:
        try:
            members = _tar_members(path)
        except ValueError as error:
            if 'too many' in str(error):
                raise  # never re-list an over-cap archive through bsdtar
            members = _bsdtar_members(path)
        except (tarfile.TarError, OSError, EOFError):
            # zstd-compressed tars and exotic variants: fall back to bsdtar
            # still listing (never extracting) the archive.
            members = _bsdtar_members(path)
    if cache_key is not None:
        if len(_ARCHIVE_LISTING_CACHE) >= _ARCHIVE_LISTING_CACHE_LIMIT:
            _ARCHIVE_LISTING_CACHE.pop(next(iter(_ARCHIVE_LISTING_CACHE)))
        _ARCHIVE_LISTING_CACHE[cache_key] = members
    return members


def _member_bytes(path, name, limit=MEMBER_READ_LIMIT):
    """Read one listed member's bytes (bounded). Nothing is extracted."""
    path = Path(path)
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            with archive.open(name) as handle:
                return handle.read(limit + 1)
    try:
        with tarfile.open(path, 'r:*') as archive:
            member = archive.getmember(name)
            handle = archive.extractfile(member)
            if handle is None:
                return b''
            return handle.read(limit + 1)
    except (tarfile.TarError, OSError, EOFError, KeyError):
        if not shutil.which('bsdtar'):
            return b''
        # Untrusted member names must never reach bsdtar as options
        # (e.g. --use-compress-program=... executes during inspection).
        if name.startswith('-'):
            raise ValueError(f'Unsafe archive member name: {name!r}')
        # E-F4: stream only ``limit + 1`` bytes from bsdtar instead of
        # communicate()-ing the whole member. A crafted multi-gigabyte member
        # must not be buffered into RAM just to slice off the first bytes.
        proc = subprocess.Popen(['bsdtar', '-xOf', str(Path(path).resolve()), '--', name],
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        chunks = []
        received = 0
        try:
            while received <= limit:
                chunk = proc.stdout.read(min(65536, limit + 1 - received))
                if not chunk:
                    break
                chunks.append(chunk)
                received += len(chunk)
            return b''.join(chunks)[:limit + 1]
        except Exception:
            return b''
        finally:
            try:
                proc.kill()
            except Exception:
                pass
            try:
                proc.stdout.close()
            except Exception:
                pass
            try:
                proc.wait(timeout=10)
            except Exception:
                pass


def _is_own_portable(members):
    names = {m['name'].lstrip('./').split('/')[-1] for m in members}
    return 'install-user.sh' in names and 'appinstall' in names


# ── detection ────────────────────────────────────────────────────────────────

def detect(path, url_hint=None):
    """Identify a package by content. Returns a Detection dict.

    `url_hint` is used only for Flatpak bundles, which have no reliable
    magic; that case is reported with `confidence: extension-hint` so plans
    can warn about it. Every other format is decided by bytes/listings.
    """
    path = Path(path)
    head = _head(path)
    if not head:
        raise UnknownFormatError(f'{path.name}: file is empty')
    size = path.stat().st_size

    def found(kind, evidence, confidence='content'):
        return {'kind': kind, 'evidence': evidence, 'confidence': confidence,
                'size': size, 'file': str(path)}

    # AppImage: ELF + "AI" runtime marker at offset 8.
    if head.startswith(b'\x7fELF') and len(head) >= 10 and head[8:10] == b'AI':
        return found('appimage', 'elf-appimage-marker')
    # DEB: ar archive; strong evidence is the debian-binary member header.
    if head.startswith(b'!<arch>\n'):
        member = head[8:24].decode(errors='replace').strip().rstrip('/')
        evidence = 'ar-debian-binary' if member == 'debian-binary' else 'ar-magic'
        return found('deb', evidence)
    # RPM: lead magic.
    if head[:4] == b'\xed\xab\xee\xdb':
        return found('rpm', 'rpm-lead-magic')
    # Snap: squashfs image (mutating support needs separate approval).
    if head[:4] == b'hsqs':
        return found('snap', 'squashfs-magic')
    # Archives: ZIP / tar.gz / tar.xz / tar.bz2 / tar.zst — decide by listing.
    is_zip = head[:4] == b'PK\x03\x04'
    is_tar = (head[:2] == b'\x1f\x8b' or head[:3] == b'BZh'
              or head[:6] == b'\xfd7zXZ\x00' or head[:4] == b'\x28\xb5\x2f\xfd')
    if is_zip or is_tar:
        try:
            members = archive_members(path)
        except (ValueError, OSError, zipfile.BadZipFile) as error:
            raise UnknownFormatError(f'{path.name}: archive cannot be listed: {error}')
        names = [m['name'] for m in members]
        # E-F13: Arch packages are identified by their content, not their file
        # name. A root-level .PKGINFO whose bytes look like a pacman control
        # file is an Arch package even when the archive has been renamed; a
        # nested decoy .PKGINFO inside an arbitrary portable archive still does
        # not match (only a root-level entry is considered).
        def _root_pkginfo_member():
            for member in members:
                member_name = member['name']
                stripped = member_name[2:] if member_name.startswith('./') else member_name
                if stripped == '.PKGINFO':
                    return member
            return None
        pkginfo_member = _root_pkginfo_member()
        if pkginfo_member is not None:
            try:
                pkginfo_head = _member_bytes(path, pkginfo_member['name'],
                                             4096).decode('utf-8', 'replace')
            except (ValueError, OSError):
                pkginfo_head = ''
            if 'pkgname' in pkginfo_head or 'pkgver' in pkginfo_head:
                return found('arch-package', 'archive-listing-pkginfo', 'listed-content')
        if _is_own_portable(members):
            return found('appinstall-portable', 'archive-listing-own-dist', 'listed-content')
        if is_zip and any(n.startswith(('objects/', 'refs/')) or n in ('metadata', 'summary')
                          for n in names):
            return found('flatpak', 'zip-ostree-layout', 'listed-content')
        return found('portable-archive', 'archive-listing', 'listed-content')
    # INI-style Flatpak ref/repo text.
    try:
        text = head.decode('utf-8')
    except UnicodeDecodeError:
        text = ''
    if text:
        upper = text.upper()
        if '[FLATPAK REF]' in upper:
            return found('flatpakref', 'ini-section-flatpak-ref')
        if '[FLATPAK REPO]' in upper:
            return found('flatpakrepo', 'ini-section-flatpak-repo')
        if text.lstrip().startswith('#!'):
            return found('executable-installer', 'shebang-script')
    # Flatpak bundles have no dependable magic: extension hint, flagged.
    hint_source = url_hint or path.name
    if hint_source.lower().endswith('.flatpak'):
        return found('flatpak', 'extension-hint-no-magic', 'extension-hint')
    raise UnknownFormatError(
        f'{path.name}: unrecognized format (magic bytes do not match any '
        'supported AppImage, DEB, RPM, Flatpak, Arch or portable archive)')


# ── inspection (passive; never executes package contents) ───────────────────

def _parse_ini_bytes(data):
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    parser.optionxform = str
    try:
        parser.read_string(data.decode(errors='replace'))
        return {section: dict(parser[section]) for section in parser.sections()}
    except configparser.Error:
        return {}


def _inspect_deb_rpm(path, kind):
    import container_backend

    info = container_backend.inspect_package(path)
    return {
        'kind': kind, 'name': info['name'], 'application_name': info.get('application_name') or info['name'],
        'version': info['version'], 'architecture': info['architecture'],
        'description': (info.get('description') or '').splitlines()[0] if info.get('description') else '',
        'dependencies': info.get('dependencies', ''), 'maintainer': info.get('maintainer', ''),
        'icon_name': info.get('icon_name', ''), 'icon': info.get('icon', ''),
        'container': info.get('container', ''), 'image': info.get('image', ''),
        'package_id': f"{kind}:{info['name']}",
    }


def _inspect_appimage(path, preview):
    import appimage_backend

    head = _head(path, 64)
    machine = None
    if len(head) >= 20 and head[:4] == b'\x7fELF':
        machine = _ELF_MACHINES.get(int.from_bytes(head[18:20], 'little'))
    result = {'kind': 'appimage', 'name': Path(path).stem, 'architecture': machine,
              'squashfs_offset': appimage_backend.squashfs_offset(path)}
    if preview:
        import staging as _staging
        import tempfile
        # Same extracted-size + reserve guard as the install path: a
        # squashfs bomb must not fill the disk during passive preview.
        estimate = appimage_backend.extracted_size(path, result.get('squashfs_offset'))
        needed = (estimate + (16 << 20)) if estimate else 0
        try:
            root = _staging.staging_root(minimum_free=needed, expected_bytes=needed // 2)
        except OSError:
            # Fall back to system temp only when the free-space guard for
            # the estimated extraction still passes there.
            if needed:
                try:
                    import tempfile as _tf2
                    if _staging.free_bytes(_tf2.gettempdir()) < needed:
                        result['warnings'] = ['Passive preview skipped: not enough free '
                                              'space for the estimated extracted size.']
                        return result
                except OSError:
                    result['warnings'] = ['Passive preview skipped: free space could not be verified.']
                    return result
            root = None
        with tempfile.TemporaryDirectory(prefix='appinstall-inspect-', dir=root) as tmp:
            try:
                extracted = appimage_backend.preview_contents(Path(path), Path(tmp))
            except Exception as error:  # passive preview is best-effort
                result['warnings'] = [f'Passive preview unavailable: {error}']
                return result
            entries = appimage_backend.safe_desktop_files(extracted)
            for entry in entries:
                values = appimage_backend.safe_desktop(entry)
                if values and values.get('Type') == 'Application':
                    result['name'] = values.get('Name', result['name'])
                    result['icon_name'] = values.get('Icon', '')
                    result['comment'] = values.get('Comment', '')
                    result['desktop_exec'] = values.get('Exec', '')
                    # Persist a validated copy of the preview icon so callers
                    # (installation preview) keep showing the real icon after
                    # the scratch extraction is gone.
                    icon_name = values.get('Icon', '')
                    candidates = [extracted / '.DirIcon']
                    if icon_name:
                        candidates += list(extracted.rglob(Path(icon_name).name + '.*'))
                    import catalog_artwork
                    for candidate in candidates:
                        try:
                            resolved = candidate.resolve(strict=True)
                        except OSError:
                            continue
                        if not resolved.is_relative_to(extracted.resolve()):
                            continue
                        if resolved.suffix.lower() not in ('.png', '.svg', '.webp', '.xpm'):
                            continue
                        if not catalog_artwork.valid_icon_file(resolved):
                            continue
                        cache = Path(os.environ.get('XDG_CACHE_HOME', Path.home() / '.cache')) \
                            / 'appinstall' / 'preview-icons'
                        cache.mkdir(parents=True, exist_ok=True, mode=0o700)
                        icon_bytes = resolved.read_bytes()
                        digest = hashlib.sha256(icon_bytes).hexdigest()
                        stored = cache / (digest + resolved.suffix.lower())
                        # Existence is not proof: revalidate a reused cache
                        # entry, and publish replacements atomically.
                        if stored.is_symlink() or not stored.exists() \
                                or not catalog_artwork.valid_icon_bytes(stored.read_bytes()):
                            fd, tmpname = tempfile.mkstemp(prefix='.icon-', dir=str(cache))
                            try:
                                with os.fdopen(fd, 'wb') as handle:
                                    handle.write(icon_bytes)
                                    handle.flush(); os.fsync(handle.fileno())
                                os.replace(tmpname, stored)
                            except BaseException:
                                try: os.unlink(tmpname)
                                except OSError: pass
                                raise
                        result['icon'] = str(stored)
                        break
                    break
    return result


def _inspect_arch(path):
    members = archive_members(path)
    pkginfo = next(m['name'] for m in members
                   if (m['name'][2:] if m['name'].startswith('./') else m['name']) == '.PKGINFO')
    fields = {}
    for line in _member_bytes(path, pkginfo).decode(errors='replace').splitlines():
        if '=' in line:
            key, value = line.split('=', 1)
            fields.setdefault(key.strip(), []).append(value.strip())
    if 'pkgname' not in fields:
        raise ValueError('Invalid Arch package: .PKGINFO has no pkgname')
    if not re.fullmatch(r'[a-z0-9@._+-]+', fields['pkgname'][0]) or fields['pkgname'][0].startswith(('-', '.')):
        raise ValueError('Invalid Arch package name in .PKGINFO')
    total = sum(m['size'] or 0 for m in members)
    return {'kind': 'arch-package', 'name': fields['pkgname'][0],
            'package_id': fields['pkgname'][0],
            # makepkg writes the full version (pkgver-pkgrel) in current
            # .PKGINFO files; older fixtures kept them separate. Combine
            # only when pkgver does not already carry the release.
            'version': (fields.get('pkgver', [''])[0]
                        + (('-' + fields['pkgrel'][0])
                           if fields.get('pkgrel') and not fields.get('pkgver', [''])[0].endswith('-' + fields['pkgrel'][0])
                           else '')),
            'architecture': fields.get('arch', [''])[0],
            'description': fields.get('pkgdesc', [''])[0],
            'dependencies': ', '.join(fields.get('depend', [])),
            'estimated_size': int(fields['installsize'][0]) if fields.get('installsize', [''])[0].isdigit() else total}


def _inspect_portable(path, members):
    names = [m['name'] for m in members]
    warnings = []
    for member in members:
        normalized = '/' + member['name'].lstrip('./')
        if member['name'].startswith('/') or '..' in Path(member['name']).parts:
            warnings.append(f"Unsafe member path rejected on install: {member['name']}")
        if member.get('is_link'):
            warnings.append(f"Link member requires validation: {member['name']}")
    desktop_name = next((n for n in names if n.endswith('.desktop') and '/applications/' in '/' + n), None) \
        or next((n for n in names if n.endswith('.desktop')), None)
    result = {'kind': 'portable-archive', 'estimated_size': sum(m['size'] or 0 for m in members),
              'member_count': len(members), 'warnings': warnings}
    if desktop_name:
        sections = _parse_ini_bytes(_member_bytes(path, desktop_name))
        entry = sections.get('Desktop Entry', {})
        result.update({'name': entry.get('Name') or Path(desktop_name).stem,
                       'icon_name': entry.get('Icon', ''),
                       'desktop_exec': entry.get('Exec', ''),
                       'description': entry.get('Comment', ''),
                       'desktop_file': desktop_name})
    executables = [m['name'] for m in members
                   if m.get('mode') is not None and (m['mode'] & 0o111) and not m['is_dir']]
    result['executables'] = executables[:16]
    if not desktop_name and not executables:
        warnings.append('No desktop entry or executable found; an application cannot be identified.')
    result['name'] = result.get('name') or Path(path).stem
    return result


def inspect(path, *, preview=False):
    """Passive inspection. `preview=True` additionally unpacks an AppImage
    payload with unsquashfs (still without executing any of its code)."""
    path = Path(path)
    detection = detect(path)
    size, digest = _size_and_hash(path)
    result = {'file': str(path), 'size': size, 'sha256': digest,
              'detection': detection}
    kind = detection['kind']
    if kind in ('deb', 'rpm'):
        result.update(_inspect_deb_rpm(path, kind))
    elif kind == 'appimage':
        result.update(_inspect_appimage(path, preview))
    elif kind in ('flatpakref', 'flatpakrepo'):
        import package_meta
        sections = _parse_ini_bytes(_head(path))
        section = sections.get('Flatpak Ref') or sections.get('Flatpak Repo') or {}
        display = package_meta.display_metadata(path, kind, package_meta.metadata_roots())
        result.update({'kind': kind,
                       'name': display.get('name') or section.get('Name') or Path(path).stem,
                       'package_id': display.get('appid') or section.get('Name', ''),
                       'description': display.get('description') or section.get('Comment', ''),
                       'icon_name': display.get('icon') or section.get('Icon', ''),
                       'url': section.get('Url', ''),
                       'architecture': section.get('Arch', ''),
                       'branch': section.get('Branch', 'stable')})
    elif kind == 'flatpak':
        result.update({'kind': kind, 'name': Path(path).stem,
                       'warnings': ['Bundle contents are validated by Flatpak at install time.']})
    elif kind == 'arch-package':
        result.update(_inspect_arch(path))
    elif kind == 'portable-archive':
        result.update(_inspect_portable(path, archive_members(path)))
    elif kind == 'appinstall-portable':
        result.update({'kind': kind, 'name': 'AppInstall portable distribution',
                       'warnings': ['This is AppInstall’s own signed distribution package; '
                                    'use the signed updater, not generic installation.']})
    elif kind == 'snap':
        result.update({'kind': kind, 'name': Path(path).stem,
                       'warnings': ['Snap installation is not enabled; it requires separate owner approval.']})
    elif kind == 'executable-installer':
        result.update({'kind': kind, 'name': Path(path).stem,
                       'warnings': ['Executable installers are never run automatically; '
                                    'support requires separate owner approval.']})
    result.setdefault('name', Path(path).stem)
    return result


# ── planning ─────────────────────────────────────────────────────────────────

PIPELINE = ('Detect', 'Validate', 'Extract metadata', 'Check compatibility',
            'Plan', 'Confirm', 'Stage', 'Verify package', 'Install',
            'Integrate desktop entry', 'Verify result')


def _native_manager(kind):
    try:
        import native_backend
        return native_backend.backend(kind)
    except Exception:
        return None


def _native_installed_version(kind, name):
    """Version a native package manager currently holds for ``name`` ('' if none).

    E-F3: the native install path used to hardcode ``installed: ''``, which
    disabled the already-installed check, the upgrade-vs-install decision and
    every downgrade guard downstream.
    """
    try:
        if kind == 'deb':
            probe = subprocess.run(['dpkg-query', '-W', '-f=${Version}', name],
                                   capture_output=True, text=True)
        else:
            probe = subprocess.run(['rpm', '-q', '--queryformat', '%{VERSION}-%{RELEASE}', name],
                                   capture_output=True, text=True)
    except OSError:
        return ''
    if probe.returncode:
        return ''
    return probe.stdout.strip()


_RPM_VERSION_RE = re.compile(r'^[A-Za-z0-9._:+~^-]+$')


def _refuse_native_downgrade(kind, version, installed):
    """Raise when ``version`` is older than the installed ``installed``.

    E-F3 / recheck 3: DEB compares via ``dpkg --compare-versions``; RPM
    compares via ``rpm.vercmp``. Both version strings are validated against a
    strict whitelist before any interpolation, so a crafted version cannot
    inject into the comparison. If the RPM tooling is unavailable the manager's
    own ordering applies (the audit marks dnf/zypper environment-dependent).
    """
    if not installed:
        return
    if kind == 'deb':
        probe = subprocess.run(['dpkg', '--compare-versions', version, 'lt', installed],
                               capture_output=True)
        if probe.returncode == 0:
            raise RuntimeError('Downgrades are not supported.')
    elif kind == 'rpm':
        if not (_RPM_VERSION_RE.fullmatch(version) and _RPM_VERSION_RE.fullmatch(installed)):
            return
        try:
            probe = subprocess.run(
                ['rpm', '--eval',
                 f'%{{lua:print(rpm.vercmp("{version}", "{installed}"))}}'],
                capture_output=True, text=True)
        except OSError:
            return
        if probe.returncode == 0 and probe.stdout.strip() == '-1':
            raise RuntimeError('Downgrades are not supported.')


def plan(path, *, preview=False):
    """Build the installation plan for a file without side effects (except
    the DEB/RPM preview staging already performed by the CONTAINER preview
    path, which inspect reuses)."""
    info = inspect(path, preview=preview)
    kind = info['kind']
    warnings = list(info.get('warnings') or [])
    backend = None
    mutating = False
    blocked_until = None
    explanation = ''
    if kind == 'appimage':
        backend, mutating = 'appimage', True
        explanation = 'Installed as a managed AppImage copy with a standalone launcher (FUSE, or extracted when needed).'
    elif kind in ('flatpak', 'flatpakref', 'flatpakrepo'):
        backend, mutating = 'flatpak-user', True
        explanation = 'Installed for the current user with Flatpak; removals and updates stay managed by Flatpak.'
    elif kind in ('deb', 'rpm'):
        manager = _native_manager(kind)
        if manager:
            backend, mutating = f'native-{kind}', True
            explanation = (f'This {kind.upper()} matches the host distribution; it is installed '
                           f'through the native package manager ({manager}).')
        else:
            backend, mutating = f'container-{kind}', True
            explanation = (f'This {kind.upper()} is not native to this distribution; it runs in the '
                           'AppInstall-managed rootless container and is exported as a standalone launcher.')
    elif kind == 'arch-package':
        backend, mutating = 'native-arch-pacman', True
        explanation = 'Arch packages install through pacman -U (a normal package transaction; never a partial upgrade).'
    elif kind == 'portable-archive':
        backend, mutating = 'portable-userspace', True
        explanation = 'Portable archives are extracted safely into user space with a standalone launcher; archive scripts are never run.'
    elif kind == 'appinstall-portable':
        backend = 'signed-portable-updater'
        explanation = 'Use AppInstall’s signed portable updater for this package.'
    elif kind in ('snap', 'executable-installer'):
        backend, blocked_until = kind, 'separate owner approval'
        explanation = 'Detection and inspection only; mutation is not enabled.'
    if info['detection']['confidence'] == 'extension-hint':
        warnings.append('Flatpak bundle identified by extension hint only (no magic exists); '
                        'Flatpak will validate the bundle at install time.')
    arch = info.get('architecture')
    if arch and kind in ('deb', 'rpm', 'arch-package'):
        host = os.uname().machine
        allowed = {'x86_64': {'amd64', 'x86_64'}, 'aarch64': {'arm64', 'aarch64'}}.get(host, set()) | {'all', 'noarch', 'any'}
        if arch not in allowed:
            warnings.append(f'Package architecture {arch} does not match this computer ({host}).')
            mutating = False
    return {'pipeline': list(PIPELINE), 'inspection': info, 'backend': backend,
            'mutating_supported': mutating, 'blocked_until': blocked_until,
            'explanation': explanation, 'warnings': warnings}


# ── execution (delegates to existing backends) ───────────────────────────────

def _default_appimage_dir():
    return Path(os.environ.get('APPINSTALL_APPIMAGES', Path.home() / 'Applications'))


def _run_flatpak(args, **kwargs):
    result = subprocess.run(['flatpak', *args], capture_output=True, text=True, timeout=1800, **kwargs)
    if result.returncode:
        tail = (result.stdout or result.stderr or '').strip().splitlines()[-8:]
        raise RuntimeError('Flatpak reported: ' + ' '.join(tail))
    return result


def _install_flatpak(info, kind):
    if not shutil.which('flatpak'):
        raise RuntimeError('Flatpak is not installed. Install it with your distribution’s package manager, then retry.')
    # Install the hash-verified staged copy, never the mutable preview path.
    with _staged_package_copy(info['file'], info.get('sha256'), info.get('size', 0)) as staged:
        staged_info = dict(info)
        staged_info['file'] = str(staged)
        return _install_flatpak_inner(staged_info, kind)


def _flatpak_bundle_ref(source):
    """Read the local bundle itself; flatpak info only queries installed refs.

    E-F17: reading a bundle's ref needs PyGObject + Flatpak introspection. When
    that optional dependency is absent, say exactly what to install (it ships as
    the ``python-gobject`` optdepend) instead of a generic verification error, so
    the bundle path degrades with actionable guidance rather than a cryptic crash.
    """
    try:
        import gi
        gi.require_version('Flatpak', '1.0')
        from gi.repository import Flatpak, Gio
    except (ImportError, ValueError) as error:
        raise VerificationError(
            'Flatpak bundle review requires PyGObject and the Flatpak 1.0 '
            'introspection data, which are not available here. Install your '
            'distribution\'s python-gobject / gir1.2-flatpak-1.0 packages (the '
            'AppInstall "python-gobject" optional dependency) and retry, or '
            'install the application from a .flatpakref instead.') from error
    bundle = Flatpak.BundleRef.new(Gio.File.new_for_path(str(source)))
    return bundle.format_ref() if bundle.get_kind() == Flatpak.RefKind.APP else ''


def _install_flatpak_inner(info, kind):
    source = info['file']
    if kind == 'flatpakrepo':
        sections = _parse_ini_bytes(_head(Path(source)))
        section = sections.get('Flatpak Repo') or {}
        title = re.sub(r'[^A-Za-z0-9_.-]+', '-', section.get('Title') or section.get('Name') or 'remote')
        if not info.get('url') or not title or title.startswith('-'):
            raise VerificationError('Missing repository URL or invalid remote name.')
        remotes = _run_flatpak(['remotes', '--user', '--columns=name']).stdout.splitlines()
        if title not in remotes:
            _run_flatpak(['remote-add', '--user', '--from', title, source])
        return {'kind': kind, 'remote': title, 'already_installed': title in remotes}
    appid = info.get('package_id') or ''
    ref = _flatpak_bundle_ref(source) if kind == 'flatpak' else ''
    if ref:
        appid = ref.split('/')[1]
    if kind == 'flatpakref' and appid:
        arch = info.get('architecture') or _run_flatpak(['--default-arch']).stdout.strip()
        branch = info.get('branch') or 'stable'
        ref = f'app/{appid}/{arch}/{branch}'
    if not ref or not _APPID.fullmatch(appid):
        raise VerificationError('Could not verify the Flatpak application identity.')
    warnings = []
    try:
        probe = subprocess.run(['flatpak', 'info', '--user', ref],
                               capture_output=True, timeout=60)
        already = probe.returncode == 0
    except subprocess.TimeoutExpired:
        # E-F10: bound the pre-install probe so a hung flatpak cannot block the
        # install indefinitely. Proceed (flatpak install validates the ref and
        # is idempotent) and surface the uncertainty as a warning.
        already = False
        warnings.append('Could not query the installed Flatpak refs in time; the '
                        'install will validate the reference.')
    if not already:
        _run_flatpak(['install', '--user', '--noninteractive', '-y', source])
    try:
        _verify(info, dict(application_id=appid, ref=ref))
    except VerificationError as error:
        # E-F10: the package was installed but could not be verified. Fail loud
        # (never silently track an unverified install) but say so, and point at
        # repair rather than reporting an untracked bare failure.
        raise VerificationError(
            'The Flatpak application was installed but could not be verified '
            f'({error}). Run "appinstall doctor" to inspect it, or remove it with '
            'flatpak --user uninstall and try again.') from error
    try:
        import launch_monitor
        export = launch_monitor.native_flatpak_export(appid)
        data = launch_monitor.data_root().parent
        if not export or not export.is_relative_to(data / 'flatpak'):
            raise RuntimeError('No user desktop export found.')
        link = data / 'applications' / export.name
        link.parent.mkdir(parents=True, exist_ok=True)
        if not link.exists() and not link.is_symlink():
            link.symlink_to(export)
        launch_monitor.adopt_flatpak(appid)
    except Exception as error:
        warnings.append(f'Flatpak application installed but AppInstall adoption failed: {error}')
    return {'kind': kind, 'application_id': appid, 'ref': ref,
            'already_installed': already, 'warnings': warnings}


MAX_PORTABLE_BYTES = 4 * 1024 * 1024 * 1024


def _portable_destination_default():
    data = Path(os.environ.get('XDG_DATA_HOME', Path.home() / '.local/share'))
    return data / 'appinstall' / 'portable-apps'


def _safe_member_target(root, name):
    if name.startswith('/') or name.startswith('\\'):
        raise RuntimeError(f'Unsafe absolute archive member: {name}')
    parts = [p for p in Path(name).parts if p not in ('', '.')]
    if any(p == '..' for p in parts):
        raise RuntimeError(f'Unsafe archive member path traversal: {name}')
    target = root.joinpath(*parts) if parts else root
    if not str(target.resolve()).startswith(str(root.resolve()) + os.sep) and target != root:
        raise RuntimeError(f'Archive member escapes destination: {name}')
    return target


@_contextmanager
def _portable_tar(path):
    try:
        archive = tarfile.open(path, 'r:*')
    except tarfile.ReadError:
        if _head(path, 4) != b'\x28\xb5\x2f\xfd':
            raise
        # Python before 3.14 lacks tarfile zstd. Decompress only; the same
        # Python checks below still control every member and destination.
        with subprocess.Popen(['zstd', '-dc', '--', str(path)], stdout=subprocess.PIPE) as proc:
            try:
                with tarfile.open(fileobj=proc.stdout, mode='r|') as stream:
                    yield stream
                while proc.stdout.read(65536):
                    pass
                if proc.wait():
                    raise RuntimeError('Invalid zstd data in portable archive.')
            finally:
                if proc.poll() is None:
                    proc.kill()
    else:
        with archive:
            yield archive


def _extract_portable(path, destination):
    """Stream-extract a portable archive with traversal/link/size guards.

    Nothing from the archive is executed; setuid bits are stripped and
    link members are refused outright.
    """
    import tempfile as _tempfile
    destination.mkdir(parents=True, exist_ok=True, mode=0o755)
    total = 0

    def copy_stream(source, target, executable):
        nonlocal total
        with open(target, 'wb') as out:
            while True:
                chunk = source.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_PORTABLE_BYTES:
                    raise RuntimeError('Portable archive exceeds the 4 GiB extraction limit')
                out.write(chunk)
            out.flush()
            os.fsync(out.fileno())
        target.chmod(0o755 if executable else 0o644)

    path = Path(path)
    seen = set()
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            for member in archive.infolist():
                if member.filename in seen:
                    raise RuntimeError(f'Duplicate archive member: {member.filename}')
                seen.add(member.filename)
                target = _safe_member_target(destination, member.filename)
                mode = (member.external_attr >> 16) & 0xFFFF
                if (mode & 0o170000) == 0o120000:
                    raise RuntimeError(f'Portable archive contains a link member: {member.filename}')
                if member.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(member) as source:
                    copy_stream(source, target, bool(mode & 0o111))
    else:
        with _portable_tar(path) as archive:
            for member in archive:
                if member.name in seen:
                    raise RuntimeError(f'Duplicate archive member: {member.name}')
                seen.add(member.name)
                if member.issym() or member.islnk():
                    raise RuntimeError(f'Portable archive contains a link member: {member.name}')
                target = _safe_member_target(destination, member.name)
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                if not member.isfile():
                    raise RuntimeError(f'Unsupported archive member type: {member.name}')
                target.parent.mkdir(parents=True, exist_ok=True)
                source = archive.extractfile(member)
                if source is None:
                    raise RuntimeError(f'Cannot read archive member: {member.name}')
                with source:
                    copy_stream(source, target, bool(member.mode & 0o111))
    for dirpath, _dirs, _files in os.walk(destination, topdown=False):
        try:
            dir_fd = os.open(dirpath, os.O_RDONLY)
            try: os.fsync(dir_fd)
            finally: os.close(dir_fd)
        except OSError:
            pass
    return destination


def _install_portable(info, install_dir=None):
    import launch_monitor
    import uuid as _uuid
    source_path = Path(info['file'])
    base = Path(install_dir) if install_dir else _portable_destination_default()
    base.mkdir(parents=True, exist_ok=True)
    try:
        import staging as _staging
        available = _staging.free_bytes(base)
    except OSError:
        available = None
    estimated = info.get('estimated_size') or 0
    if available is not None and available < estimated + 3 * 1024 * 1024 * 1024:
        raise RuntimeError('Not enough free disk space to extract this portable archive '
                           'while keeping the AppInstall storage reserve.')
    slug = re.sub(r'[^A-Za-z0-9_.-]+', '-', info.get('name') or source_path.stem).strip('-')[:40] or 'portable'
    ident = _uuid.uuid4().hex[:12]
    generation = base / f'{slug}-{ident}'
    generation.mkdir(mode=0o755)
    desktop_path = None
    key = f'portable-archive:{slug}-{ident}'
    try:
        extracted = _extract_portable(source_path, generation)
        desktops = sorted(extracted.rglob('*.desktop'))
        desktops.sort(key=lambda p: (0 if '/applications/' in str(p) else 1, str(p)))
        executables = [p for p in extracted.rglob('*')
                       if p.is_file() and not p.is_symlink() and (p.stat().st_mode & 0o111)]
        entry = {}
        desktop_source = None
        if desktops:
            desktop_source = desktops[0]
            sections = _parse_ini_bytes(desktop_source.read_bytes())
            entry = sections.get('Desktop Entry', {})
        exe = None
        exec_value = entry.get('Exec', '')
        tokens = exec_value.split()
        if tokens:
            token = tokens[0].strip('"\'')
            candidates = []
            if '/' in token:
                candidates = [extracted / token, desktop_source.parent / token if desktop_source else extracted / token,
                              Path(token)]
            else:
                candidates = [p for p in executables if p.name == token]
            for candidate in candidates:
                try:
                    resolved = candidate.resolve()
                except OSError:
                    continue
                if resolved.is_file() and resolved.is_relative_to(extracted.resolve()):
                    exe = resolved
                    break
        if exe is None:
            if len(executables) != 1:
                raise RuntimeError('Cannot identify the portable application’s main executable '
                                   f'({len(executables)} executable candidates found).')
            exe = executables[0]
        # Icon: validated published copy when a matching member exists;
        # otherwise only a plain themed name may survive, never raw
        # untrusted metadata (which could inject desktop-entry lines).
        import appimage_backend as _aib
        _dt = _aib.desktop_text
        icon_value = _dt(entry.get('Icon', ''))
        icon_out = icon_value if re.fullmatch(r'[A-Za-z0-9_.-]+', icon_value or '') else 'package-x-generic'
        icon_candidates = []
        if icon_value:
            icon_candidates += [p for p in extracted.rglob(Path(icon_value).name + '.*')]
            icon_candidates += [p for p in extracted.rglob('*') if p.name == '.DirIcon']
        import catalog_artwork
        for candidate in icon_candidates:
            if candidate.suffix.lower() in ('.png', '.webp', '.svg', '.xpm') \
                    and catalog_artwork.valid_icon_file(candidate):
                icon_out = str(candidate)
                break
        # Every value copied from the untrusted archive desktop entry is
        # sanitized exactly like AppImage metadata: control characters and
        # newlines flattened (no section/key injection), categories
        # allow-listed, Terminal whitelisted, Exec tokens desktop-quoted.
        import shlex as _shlex
        try:
            exec_tokens = _shlex.split(exec_value)
        except ValueError:
            exec_tokens = []
        raw_args = exec_tokens[1:] if exec_tokens and exe.name == Path(exec_tokens[0]).name else []
        quoted_args = []
        for token in raw_args:
            if re.fullmatch(r'%[fFuUdDnNickvm]', token):
                quoted_args.append(token)
            else:
                quoted_args.append(launch_monitor.desktop_quote(token))
        exec_line = launch_monitor.desktop_quote(str(exe)) + ((' ' + ' '.join(quoted_args)) if quoted_args else '')
        lines = ['[Desktop Entry]', 'Type=Application',
                 'Name=' + _dt(entry.get('Name') or info.get('name') or slug),
                 'Exec=' + exec_line,
                 'Icon=' + _dt(icon_out or 'package-x-generic'),
                 'Terminal=' + ('true' if _dt(entry.get('Terminal') or '').strip().lower() == 'true' else 'false'),
                 'Categories=' + _aib.categories(_dt(entry.get('Categories') or ''))]
        if entry.get('Comment'):
            lines.append('Comment=' + _dt(entry['Comment']))
        apps_dir = Path(os.environ.get('XDG_DATA_HOME', Path.home() / '.local/share')) / 'applications'
        apps_dir.mkdir(parents=True, exist_ok=True)
        desktop_path = apps_dir / f'appinstall-portable-{ident}.desktop'
        with open(desktop_path, 'w', encoding='utf-8') as handle:
            handle.write('\n'.join(lines) + '\n')
            handle.flush(); os.fsync(handle.fileno())
        try:
            dir_fd = os.open(str(apps_dir), os.O_RDONLY)
            try: os.fsync(dir_fd)
            finally: os.close(dir_fd)
        except OSError:
            pass
        launch_monitor.wrap_desktop(key, desktop_path, 'portable-archive',
                                    generation=str(generation), target=str(exe))
        # Verify inside the rollback boundary: a post-commit verification
        # failure must not leave a registered app the caller was told failed.
        if not desktop_path.is_file() or not exe.is_file():
            raise VerificationError('Portable application verification failed after install.')
    except BaseException as error:
        shutil.rmtree(generation, ignore_errors=True)
        if desktop_path is not None:
            desktop_path.unlink(missing_ok=True)
        # Remove registry record plus the backup/standalone script this
        # attempt created; surface (never hide) a rollback failure.
        try:
            record = launch_monitor.registry().get(key) or {}
            for field in ('backup', 'standalone_launcher'):
                created = record.get(field)
                if created:
                    Path(created).unlink(missing_ok=True)
            launch_monitor.update_registry(key, None)
        except Exception as rollback_error:
            raise RuntimeError(
                f'Portable install failed ({error}) and rollback is incomplete: '
                f'registry record for {key} may remain ({rollback_error}). '
                'Run appinstall doctor for recovery guidance.') from error
        raise
    return {'kind': 'portable-archive', 'desktop': str(desktop_path),
            'generation': str(generation), 'executable': str(exe),
            'application_id': key}


@_contextmanager
def _staged_package_copy(path, expected_sha256=None, expected_bytes=0):
    """Copy a package into private staging and re-verify its hash.

    The inspected file is never handed to a privileged tool directly: the
    exact bytes whose hash was reviewed are what pacman/pkexec/flatpak
    receive, even if the original path is replaced after the preview.
    """
    import staging as _staging
    import tempfile as _tempfile
    root = _staging.staging_root(expected_bytes=expected_bytes or 0)
    tmpdir = Path(_tempfile.mkdtemp(prefix="appinstall-staged-", dir=root))
    staged = tmpdir / Path(path).name
    try:
        digest = hashlib.sha256()
        with open(path, "rb") as source_handle, open(staged, "wb") as out:
            for chunk in iter(lambda: source_handle.read(1024 * 1024), b""):
                digest.update(chunk)
                out.write(chunk)
            out.flush()
            os.fsync(out.fileno())
        if expected_sha256 and digest.hexdigest() != expected_sha256:
            raise RuntimeError("Package file changed after review; refusing to install "
                               "bytes that were not inspected.")
        yield staged
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def _install_arch(info):
    if not shutil.which('pacman'):
        raise RuntimeError('pacman is not available on this distribution; '
                           'Arch packages can only install on Arch-based systems.')
    with _staged_package_copy(info['file'], info.get('sha256'),
                              Path(info['file']).stat().st_size) as staged:
        argv = ['pacman', '-U', '--noconfirm', str(staged)]
        if os.geteuid() != 0:
            if not shutil.which('pkexec'):
                raise RuntimeError('pkexec is required to run pacman as administrator.')
            argv = ['pkexec', *argv]
        result = subprocess.run(argv, capture_output=True, text=True, timeout=1800)
    if result.returncode:
        tail = (result.stdout + result.stderr).strip().splitlines()[-8:]
        raise RuntimeError('pacman reported: ' + ' '.join(tail))
    return {'kind': 'arch-package', 'package_id': info.get('package_id', ''),
            'version': info.get('version', '')}


def _verify(info, outcome):
    kind = info['kind']
    if kind == 'appimage':
        desktop = Path(outcome.get('desktop', '')) if isinstance(outcome, dict) else Path(str(outcome))
        if not desktop.is_file():
            raise VerificationError(f'AppImage launcher was not created: {desktop}')
        text = desktop.read_text(errors='replace')
        if 'X-AppInstall-Manifest=' not in text:
            raise VerificationError('AppImage launcher lacks the managed manifest reference.')
        return {'desktop': str(desktop)}
    if kind in ('flatpakref', 'flatpak'):
        appid = outcome.get('application_id', '')
        if not _APPID.fullmatch(appid) or (info.get('package_id') and info['package_id'] != appid):
            raise VerificationError('Could not verify the Flatpak application identity.')
        ref = outcome.get('ref') or f"app/{appid}/{info.get('architecture','')}/{info.get('branch','')}"
        fields = ref.split('/')
        listing = _run_flatpak(['info', '--user', '--show-ref', ref]).stdout.strip()
        if (len(fields) != 4 or fields[:2] != ['app', appid] or not all(fields)
                or info.get('architecture') and fields[2] != info['architecture']
                or info.get('branch') and fields[3] != info['branch']
                or ref != listing):
            raise VerificationError(f'Could not verify {ref} in the Flatpak user installation.')
        return outcome
    if kind == 'flatpakrepo':
        rows = _run_flatpak(['remotes','--user','--columns=name,url']).stdout.splitlines()
        if not info.get('url') or not any(
                row.split() == [outcome.get('remote'), info['url']] for row in rows):
            raise VerificationError('Could not verify the Flatpak user repository name and URL.')
        return outcome
    if kind in ('deb', 'rpm'):
        if info['_plan_backend'].startswith('native-'):
            name = info.get('package_id', '').split(':', 1)[-1]
            expected = info.get('version', '')
            if kind == 'deb':
                probe = subprocess.run(['dpkg-query', '-W', '-f=${db:Status-Status}\t${Version}', name],
                                       capture_output=True, text=True)
                expected = 'installed\t' + expected
            else:
                probe = subprocess.run(['rpm', '-q', '--queryformat', '%{VERSION}-%{RELEASE}', name], capture_output=True, text=True)
            if probe.returncode or probe.stdout.strip() != expected:
                raise VerificationError(f'{name} {info.get("version")} is not registered with the native package database.')
            return outcome
        record = outcome if isinstance(outcome, dict) else {}
        if record.get('status') != 'installed':
            raise VerificationError('Container package did not reach the installed state.')
        return outcome
    if kind == 'arch-package':
        name = info.get('package_id') or info.get('name', '')
        probe = subprocess.run(['pacman', '-Q', name], capture_output=True, text=True)
        expected = f"{name} {info.get('version', '')}".strip()
        if probe.returncode or probe.stdout.strip() != expected:
            raise VerificationError(f'pacman does not report {expected!r} as installed.')
        return outcome
    if kind == 'portable-archive':
        desktop = Path(outcome.get('desktop', '')) if isinstance(outcome, dict) else Path('')
        generation = Path(outcome.get('generation', '')) if isinstance(outcome, dict) else Path('')
        if not desktop.is_file() or not generation.is_dir():
            raise VerificationError('Portable application launcher or extraction tree is missing.')
        return outcome
    return outcome


def install_file(path, *, confirmer=None, chooser=None, extract=False,
                 install_dir=None, confirm_plan=True, force=False):
    """Plan, confirm, install through the selected backend, then verify.

    Returns the verified outcome. Raises InstallationCancelled when the
    confirmer declines, RuntimeError when the format/backend is not
    mutating-supported yet, and VerificationError when the result cannot
    be proven — success is never returned unverified.
    """
    planned = plan(path, preview=extract)
    info = planned['inspection']
    info['_plan_backend'] = planned['backend'] or ''
    if not planned['mutating_supported']:
        reason = planned['blocked_until'] or 'unsupported format'
        raise RuntimeError(f"Installation of {info['kind']} is not enabled (blocked until {reason}).")
    if confirm_plan and confirmer is not None and not confirmer(planned):
        raise InstallationCancelled('Installation cancelled by the user.')
    kind = info['kind']
    if kind == 'appimage':
        import appimage_backend
        destination = Path(install_dir) if install_dir else _default_appimage_dir()
        with _staged_package_copy(info['file'], info['sha256'], info['size']) as staged:
            try:
                entry = appimage_backend.install(str(staged), str(destination),
                                                 fallback=extract, force=force)
            except appimage_backend.DuplicateAppImage as error:
                # E-F12: surface the structured duplicate signal with the
                # explicit options instead of a bare failure.
                option = ('separate installation (force) is available'
                          if not force else 'pass --force again to confirm')
                raise RuntimeError(
                    f'{error} Options: reinstall the existing copy, cancel, or '
                    f'an intentional {option}.') from error
        outcome = {'kind': kind, 'desktop': str(entry)}
        _verify(info, outcome)
        return outcome
    if kind in ('flatpak', 'flatpakref', 'flatpakrepo'):
        outcome = _install_flatpak(info, kind)
        _verify(info, outcome)
        return outcome
    if kind in ('deb', 'rpm'):
        if planned['backend'].startswith('native-'):
            import native_backend
            installed = _native_installed_version(kind, info['name'])
            _refuse_native_downgrade(kind, info['version'], installed)
            with _staged_package_copy(info['file'], info.get('sha256'),
                                      info.get('size', 0)) as staged:
                native_backend.install({'file': str(staged), 'manager': _native_manager(kind),
                                        'installed': installed, 'version': info['version'],
                                        'name': info['name']})
            outcome = {'kind': kind, 'backend': planned['backend']}
            _verify(info, outcome)
            return outcome
        if chooser is None:
            raise RuntimeError('A chooser callback is required for container DEB/RPM installation '
                               '(it selects the launcher to export after the package installs).')
        import container_backend
        with _staged_package_copy(info['file'], info['sha256'], info['size']) as staged:
            full = container_backend.inspect_package(staged)
        full['source'] = info['file']
        engine_obj = container_backend.Engine()
        try:
            outcome = engine_obj.install(full, chooser)
        finally:
            engine_obj.close()
        _verify(info, outcome)
        return {'kind': kind, 'backend': planned['backend'], 'status': outcome.get('status'),
                'desktop': outcome.get('desktop', '')}
    if kind == 'arch-package':
        outcome = _install_arch(info)
        _verify(info, outcome)
        return outcome
    if kind == 'portable-archive':
        with _staged_package_copy(info['file'], info['sha256'], info['size']) as staged:
            outcome = _install_portable(dict(info, file=str(staged)), install_dir=install_dir)
        _verify(info, outcome)
        return outcome
    raise RuntimeError(f'Unhandled installation backend for {kind}')


def update_managed(key, new_path):
    """Replace a managed AppImage/portable app with a newer package file.

    Transaction order is install-first: the new generation is installed and
    verified while the old one is untouched. Only then is the old
    generation/manifest/launcher removed (with the same ownership and
    confinement checks as uninstall). If removal of the old copy fails, the
    new version stays active and the outcome reports it instead of rolling
    back a working update. User data outside the generation is never touched.
    """
    import launch_monitor
    spec = launch_monitor.registry().get(key)
    if not spec:
        raise RuntimeError(f'No managed application with key {key}')
    fmt = spec.get('format')
    warnings = []
    extract = False
    old_generation = None
    old_manifest = None
    if fmt == 'appimage':
        old_manifest = Path(spec.get('manifest', ''))
        info = json.loads(old_manifest.read_text()) if old_manifest.is_file() else {}
        old_generation = Path(info.get('generation', ''))
        extract = bool(info.get('fallback'))
    elif fmt == 'portable-archive':
        old_generation = Path(spec.get('generation', ''))
    else:
        raise RuntimeError(f'Managed file updates are not supported for {fmt} applications; '
                           'use the backend update path (Flatpak/native/container).')
    # E-F12: this is the sanctioned replace-existing path. The new generation
    # carries the same application identity as the installed one, so the
    # duplicate/upgrade detector must be bypassed here — otherwise every managed
    # update would be refused as a "duplicate".
    outcome = install_file(new_path, extract=extract, force=True,
                           confirmer=lambda planned: True)
    # Cleanup steps are independent: each failure is reported, never
    # strands the old registry record (phantom), and the old registry
    # record is always removed last-attempted so failures degrade to
    # orphaned files the doctor can see, not stuck records.
    previous_removed = True

    def _step(label, action):
        nonlocal previous_removed
        try:
            action()
        except Exception as error:
            previous_removed = False
            warnings.append(f'Previous cleanup step {label} incomplete: {error}')

    def _remove_generation():
        nonlocal previous_removed
        if fmt == 'appimage':
            root = _default_appimage_dir().resolve()
            confined = old_generation.is_dir() and not old_generation.is_symlink() \
                and old_generation.resolve().parent == root \
                and old_generation.name.startswith('.appinstall-')
            label = 'AppImage generation'
        else:
            base = _portable_destination_default().resolve()
            confined = old_generation.is_dir() and not old_generation.is_symlink() \
                and old_generation.resolve() != base \
                and base in old_generation.resolve().parents
            label = 'portable generation'
        if confined:
            shutil.rmtree(old_generation)
        elif old_generation.exists():
            previous_removed = False
            warnings.append(f'Previous {label} was not confined to the managed directory '
                            'and was left in place.')

    _step('generation', _remove_generation)
    if fmt == 'appimage' and old_manifest is not None:
        _step('manifest', lambda: old_manifest.unlink(missing_ok=True))

    def _remove_desktop():
        old_desktop = Path(spec.get('desktop', ''))
        if old_desktop.is_file() and not old_desktop.is_symlink():
            if hashlib.sha256(old_desktop.read_bytes()).hexdigest() == spec.get('desktop_hash'):
                old_desktop.unlink(missing_ok=True)
            else:
                warnings.append('Previous desktop launcher was edited and was left for review.')

    _step('desktop', _remove_desktop)
    _step('registry', lambda: launch_monitor.update_registry(key, None))
    return {**outcome, 'replaces': key, 'previous_removed': previous_removed,
            'warnings': warnings}


def _confirm_install_cli(planned):
    """Interactive confirmation for the CLI ``--install`` path.

    E-F1: without this, ``--install`` without ``--yes`` passed a null confirmer
    and ``confirm_plan=False``, so the engine installed silently. Require an
    explicit answer on a TTY; refuse outright when there is no TTY.
    """
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise InstallationCancelled(
            'Refusing to install without confirmation: re-run with --yes to '
            'accept the install plan non-interactively.')
    info = planned.get('inspection', {})
    label = info.get('name') or info.get('file') or planned.get('backend') or 'this package'
    print(f"Install {label} ({info.get('kind', 'unknown')})?")
    try:
        answer = input('Proceed? [y/N] ').strip().lower()
    except EOFError:
        answer = ''
    return answer in ('y', 'yes')


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    extract = '--extract' in argv
    preview = '--preview' in argv or extract
    yes = '--yes' in argv
    # E-F12: --force is the explicit "intentional separate installation" for an
    # AppImage whose identity/content is already managed.
    force = '--force' in argv
    flags = {'--extract', '--preview', '--yes', '--force'}
    args = [a for a in argv if a not in flags]
    if args and args[0] == '--update':
        if len(args) != 3:
            print('usage: install_engine.py --update KEY NEW_FILE', file=sys.stderr)
            return 2
        try:
            print(json.dumps(update_managed(args[1], args[2]), indent=2, default=str))
        except Exception as error:
            print(f'install_engine: {error}', file=sys.stderr)
            return 1
        return 0
    if len(args) != 2 or args[0] not in ('--detect', '--inspect', '--plan', '--install'):
        print(__doc__, file=sys.stderr)
        return 2
    action, target = args
    try:
        if action == '--detect':
            print(json.dumps(detect(target), indent=2))
        elif action == '--inspect':
            print(json.dumps(inspect(target, preview=preview), indent=2, default=str))
        elif action == '--plan':
            print(json.dumps(plan(target, preview=preview), indent=2, default=str))
        else:
            outcome = install_file(target, extract=extract, force=force,
                                   confirmer=(lambda p: True) if yes else _confirm_install_cli,
                                   confirm_plan=True)
            print(json.dumps(outcome, indent=2, default=str))
    except Exception as error:
        print(f'install_engine: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
