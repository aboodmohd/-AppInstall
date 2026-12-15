#!/usr/bin/env python3
"""Unified installation engine (M2): detect -> inspect -> plan -> install -> verify.

Detection is by file content (magic bytes and archive listings), never by
filename alone. Inspection never executes package contents. Execution is
delegated to the existing proven backends:

- AppImage:        appimage_backend.install (FUSE or extracted copy)
- Flatpak:         flatpak --user (bundle / ref / repo)
- DEB/RPM native:  native_backend (apt/dnf/zypper via pkexec) on native hosts
- DEB/RPM other:   container_backend.Engine (rootless Podman/Distrobox)

New-format mutating backends (Arch packages, portable archives, Snap,
``.run``/``.bin``) stay disabled here: Arch and portable-archive installs
arrive in M6 only after the M4 recovery foundation is accepted, and
Snap/``.run``/``.bin`` require separate owner approval. Their detection and
read-only inspection work today.

Usage:
    install_engine.py --detect FILE
    install_engine.py --inspect FILE [--preview]
    install_engine.py --plan FILE
    install_engine.py --install [--extract] [--yes] FILE
"""
import configparser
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

def _zip_members(path):
    members = []
    with zipfile.ZipFile(path) as archive:
        for info in archive.infolist()[:MAX_MEMBERS]:
            mode = (info.external_attr >> 16) & 0xFFFF
            members.append({'name': info.filename, 'size': info.file_size,
                            'mode': mode, 'is_dir': info.is_dir(),
                            'is_link': (mode & 0o170000) == 0o120000})
    if len(members) >= MAX_MEMBERS:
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
    result = subprocess.run(['bsdtar', '-tf', str(path)], capture_output=True,
                            timeout=LIST_TIMEOUT)
    if result.returncode:
        raise ValueError('bsdtar could not list the archive')
    names = result.stdout.decode(errors='replace').splitlines()
    if len(names) > MAX_MEMBERS:
        raise ValueError('Archive has too many entries')
    return [{'name': n, 'size': None, 'mode': None, 'is_dir': n.endswith('/'),
             'is_link': False} for n in names]


def archive_members(path):
    """List archive members passively. Raises ValueError when unlistable."""
    path = Path(path)
    if zipfile.is_zipfile(path):
        return _zip_members(path)
    try:
        return _tar_members(path)
    except (tarfile.TarError, OSError, EOFError, ValueError):
        # zstd-compressed tars and exotic variants: fall back to bsdtar still
        # listing (never extracting) the archive.
        return _bsdtar_members(path)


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
        proc = subprocess.Popen(['bsdtar', '-xOf', str(path), name],
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        try:
            data = proc.stdout.read(limit + 1)
            proc.terminate()
            proc.wait(timeout=10)
            return data
        except Exception:
            proc.kill()
            return b''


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
        if any((n[2:] if n.startswith('./') else n) == '.PKGINFO' or n.endswith('/.PKGINFO') for n in names):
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
        try:
            root = _staging.staging_root(minimum_free=0)
        except OSError:
            root = None  # transient preview scratch; system temp is acceptable here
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
                        digest = hashlib.sha256(resolved.read_bytes()).hexdigest()
                        stored = cache / (digest + resolved.suffix.lower())
                        if not stored.exists():
                            tmp = stored.with_suffix(stored.suffix + '.tmp')
                            tmp.write_bytes(resolved.read_bytes())
                            os.replace(tmp, stored)
                        result['icon'] = str(stored)
                        break
                    break
    return result


def _inspect_arch(path):
    members = archive_members(path)
    pkginfo = next(m['name'] for m in members if m['name'].endswith('.PKGINFO'))
    fields = {}
    for line in _member_bytes(path, pkginfo).decode(errors='replace').splitlines():
        if '=' in line:
            key, value = line.split('=', 1)
            fields.setdefault(key.strip(), []).append(value.strip())
    if 'pkgname' not in fields:
        raise ValueError('Invalid Arch package: .PKGINFO has no pkgname')
    total = sum(m['size'] or 0 for m in members)
    return {'kind': 'arch-package', 'name': fields['pkgname'][0],
            'package_id': fields['pkgname'][0],
            'version': '-'.join(fields.get('pkgver', [''])) + (('-' + fields['pkgrel'][0]) if fields.get('pkgrel') else ''),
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
        backend, blocked_until = 'native-arch-pacman', 'M4 recovery acceptance, then M6'
        explanation = 'Arch packages will install through pacman in M6, after the M4 recovery foundation.'
    elif kind == 'portable-archive':
        backend, blocked_until = 'portable-userspace', 'M4 recovery acceptance, then M6'
        explanation = 'Portable archives will install to user space in M6, after the M4 recovery foundation.'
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
    if arch and kind in ('deb', 'rpm'):
        host = os.uname().machine
        allowed = {'x86_64': {'amd64', 'x86_64'}, 'aarch64': {'arm64', 'aarch64'}}.get(host, set()) | {'all', 'noarch'}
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


def _flatpak_appid_after(before, after):
    added = sorted(set(after) - set(before))
    return added[0] if len(added) == 1 else ''


def _install_flatpak(info, kind):
    if not shutil.which('flatpak'):
        raise RuntimeError('Flatpak is not installed. Install it with your distribution’s package manager, then retry.')
    source = info['file']
    if kind == 'flatpakrepo':
        sections = _parse_ini_bytes(_head(Path(source)))
        section = sections.get('Flatpak Repo') or {}
        title = re.sub(r'[^A-Za-z0-9_.-]+', '-', section.get('Title') or section.get('Name') or 'remote')
        remotes = _run_flatpak(['remotes', '--user', '--columns=name']).stdout.splitlines()
        if title not in remotes:
            _run_flatpak(['remote-add', '--user', '--from', title, source])
        return {'kind': kind, 'remote': title}
    before = _run_flatpak(['list', '--user', '--app', '--columns=application']).stdout.splitlines()
    appid = info.get('package_id') or ''
    if kind == 'flatpakref' and appid:
        arch = subprocess.run(['flatpak', '--default-arch'], capture_output=True, text=True).stdout.strip()
        branch = info.get('branch') or 'stable'
        probe = subprocess.run(['flatpak', 'info', '--user', f'app/{appid}/{arch}/{branch}'],
                               capture_output=True)
        if probe.returncode == 0:
            appid = appid  # already installed; verified below
            return {'kind': kind, 'application_id': appid, 'already_installed': True}
    _run_flatpak(['install', '--user', '--noninteractive', '-y', source])
    after = _run_flatpak(['list', '--user', '--app', '--columns=application']).stdout.splitlines()
    appid = appid or _flatpak_appid_after(before, after)
    if kind == 'flatpakref' and appid and appid not in after:
        raise VerificationError(f'Flatpak did not install {appid}.')
    if appid:
        try:
            import launch_monitor
            launch_monitor.adopt_flatpak(appid)
        except Exception:
            pass  # adoption is integration polish; Flatpak's own export stands alone
    return {'kind': kind, 'application_id': appid}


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
    if kind == 'flatpakref':
        appid = outcome.get('application_id', '')
        if appid:
            listing = _run_flatpak(['list', '--user', '--app', '--columns=application']).stdout.splitlines()
            if appid not in listing:
                raise VerificationError(f'{appid} is not in the Flatpak user installation.')
        return outcome
    if kind in ('deb', 'rpm'):
        if info['_plan_backend'].startswith('native-'):
            name = info.get('package_id', '').split(':', 1)[-1]
            if kind == 'deb':
                probe = subprocess.run(['dpkg-query', '-W', '-f=${Version}', name], capture_output=True, text=True)
            else:
                probe = subprocess.run(['rpm', '-q', '--queryformat', '%{VERSION}-%{RELEASE}', name], capture_output=True, text=True)
            if probe.returncode or probe.stdout.strip() != info.get('version', ''):
                raise VerificationError(f'{name} {info.get("version")} is not registered with the native package database.')
            return outcome
        record = outcome if isinstance(outcome, dict) else {}
        if record.get('status') != 'installed':
            raise VerificationError('Container package did not reach the installed state.')
        return outcome
    return outcome


def install_file(path, *, confirmer=None, chooser=None, extract=False,
                 install_dir=None, confirm_plan=True):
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
        entry = appimage_backend.install(info['file'], str(destination), fallback=extract)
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
            native_backend.install({'file': info['file'], 'manager': _native_manager(kind),
                                    'installed': '', 'version': info['version'],
                                    'name': info['name']})
            outcome = {'kind': kind, 'backend': planned['backend']}
            _verify(info, outcome)
            return outcome
        if chooser is None:
            raise RuntimeError('A chooser callback is required for container DEB/RPM installation '
                               '(it selects the launcher to export after the package installs).')
        import container_backend
        full = container_backend.inspect_package(info['file'])
        outcome = container_backend.Engine().install(full, chooser)
        _verify(info, outcome)
        return {'kind': kind, 'backend': planned['backend'], 'status': outcome.get('status'),
                'desktop': outcome.get('desktop', '')}
    raise RuntimeError(f'Unhandled installation backend for {kind}')


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    extract = '--extract' in argv
    preview = '--preview' in argv or extract
    yes = '--yes' in argv
    flags = {'--extract', '--preview', '--yes'}
    args = [a for a in argv if a not in flags]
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
            outcome = install_file(target, extract=extract,
                                   confirmer=(lambda p: True) if yes else None,
                                   confirm_plan=yes)
            print(json.dumps(outcome, indent=2, default=str))
    except Exception as error:
        print(f'install_engine: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
