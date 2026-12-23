"""Disk-backed staging selection for large downloads and archives.

Rules:
- Mount matching respects directory boundaries (`/tmp` does not cover `/tmp2`).
- RAM-backed candidates (tmpfs/ramfs) are rejected, including an explicitly
  preferred one; unknown filesystem types are a last resort only when no
  known disk-backed candidate exists.
- Candidates must be real directories (no symlinks), user-owned, and private
  (mode & 0o077 == 0 after creation/chmod).
- Free space must cover the caller's expected bytes **plus** the reserve.
"""
import json
import os
from pathlib import Path
import re

MIN_FREE_BYTES = 3 * 1024 * 1024 * 1024
_RAM_TYPES = ('tmpfs', 'ramfs')

# E-F17: /proc/mounts octal-escapes space, tab, newline and backslash as
# \040, \011, \012 and \134. Decode every escape in one pass (a literal
# backslash only ever appears encoded, so there is no double-decode hazard).
_MOUNT_ESCAPE = re.compile(r'\\([0-7]{3})')


def _decode_mount_field(field):
    return _MOUNT_ESCAPE.sub(lambda match: chr(int(match.group(1), 8)), field)


def _mounts():
    try:
        lines = Path('/proc/mounts').read_text().splitlines()
    except OSError:
        return []
    mounts = []
    for line in lines:
        fields = line.split()
        if len(fields) >= 3:
            mounts.append((_decode_mount_field(fields[1]), fields[2]))
    return mounts


def filesystem_type(path):
    """Filesystem type of the longest mount covering path, or '' if unknown."""
    resolved = str(Path(path).resolve())
    best, resolved_type = '', ''
    for mountpoint, kind in _mounts():
        if mountpoint == '/':
            covered = True
        else:
            covered = resolved == mountpoint or resolved.startswith(mountpoint + '/')
        if covered and len(mountpoint) > len(best):
            best, resolved_type = mountpoint, kind
    return resolved_type


def is_ram_backed(path):
    return filesystem_type(path) in _RAM_TYPES


def free_bytes(path):
    stat = os.statvfs(path)
    return stat.f_bavail * stat.f_frsize


def _validate_candidate(candidate):
    """Ensure a dedicated private staging directory exists.

    Never chmod a pre-existing directory: missing components are created
    one at a time with mode 0o700, and a pre-existing leaf must already be
    user-owned and private, otherwise the candidate is rejected.
    """
    candidate = Path(candidate)
    if candidate.is_symlink() or candidate.parent.is_symlink():
        raise OSError(f'Staging path is a symbolic link: {candidate}')
    created = not candidate.exists()
    if created:
        missing = []
        cursor = candidate
        while not cursor.exists():
            missing.append(cursor)
            if cursor.parent == cursor:
                break
            cursor = cursor.parent
        for path in reversed(missing):
            path.mkdir(mode=0o700)
    if candidate.is_symlink() or not candidate.is_dir():
        raise OSError(f'Staging path is not a directory: {candidate}')
    stat = candidate.stat()
    if stat.st_uid != os.geteuid():
        raise OSError(f'Staging directory is not user-owned: {candidate}')
    if stat.st_mode & 0o077:
        if not created:
            raise OSError(f'Staging directory is not private: {candidate}')
        # fchmod the opened directory descriptor (never a re-resolved
        # path), so a leaf swapped for a symlink cannot redirect chmod.
        fd = os.open(candidate, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0)
                     | getattr(os, 'O_NOFOLLOW', 0))
        try:
            os.fchmod(fd, 0o700)
        finally:
            os.close(fd)
        if candidate.stat().st_mode & 0o077:
            raise OSError(f'Staging directory is not private: {candidate}')


def staging_root(preferred=None, *, minimum_free=MIN_FREE_BYTES, expected_bytes=0):
    """Pick a disk-backed staging directory with `expected_bytes` + reserve free.

    Raises OSError when no candidate qualifies. RAM-backed candidates are
    skipped entirely; unknown filesystem types are used only if no candidate
    reports a known disk filesystem.
    """
    if expected_bytes < 0 or minimum_free < 0:
        raise ValueError('sizes must be non-negative')
    needed = minimum_free + expected_bytes
    candidates = []
    if preferred is not None:
        candidates.append(Path(preferred))
    candidates.append(Path(os.environ.get('XDG_STATE_HOME', Path.home() / '.local/state'))
                      / 'appinstall' / 'staging')
    candidates.append(Path(os.environ.get('TMPDIR', '/tmp')))
    unknown = []
    for candidate in candidates:
        kind = filesystem_type(candidate)
        if kind in _RAM_TYPES:
            continue
        try:
            _validate_candidate(candidate)
            available = free_bytes(candidate)
        except OSError:
            continue
        if available < needed:
            continue
        if kind:
            return candidate
        unknown.append(candidate)
    if unknown:
        return unknown[0]
    raise OSError('No disk-backed staging directory with enough free space is available')


def _tree_usage(path, cap=50000):
    total, count, truncated = 0, 0, False
    for root, dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.lstat(Path(root) / name).st_size
            except OSError:
                continue
            count += 1
            if count >= cap:
                truncated = True
                return total, count, truncated
    return total, count, truncated


def usage_report(data_home=None, state_home=None, cache_home=None):
    """Storage usage for managed areas, plus cleanup *candidates*.

    Read-only: nothing is deleted. Cleanup candidates are leftover
    download staging directories under the staging root (normally already
    removed); containers, runtimes and user data are never candidates.
    """
    data_home = Path(data_home) if data_home else Path(
        os.environ.get('XDG_DATA_HOME', Path.home() / '.local/share'))
    state_home = Path(state_home) if state_home else Path(
        os.environ.get('XDG_STATE_HOME', Path.home() / '.local/state'))
    cache_home = Path(cache_home) if cache_home else Path(
        os.environ.get('XDG_CACHE_HOME', Path.home() / '.cache'))
    areas = {
        'portable-apps': data_home / 'appinstall' / 'portable-apps',
        'containers': data_home / 'appinstall' / 'containers',
        'package-cache': data_home / 'appinstall' / 'containers' / 'packages',
        'launcher-backups': state_home / 'appinstall' / 'launcher-backups',
        'launch-history': state_home / 'appinstall' / 'launches',
        'staging': state_home / 'appinstall' / 'staging',
        'artwork-cache': cache_home / 'appinstall' / 'catalog-artwork',
    }
    report = {}
    for label, path in areas.items():
        if path.is_dir() and not path.is_symlink():
            size, count, truncated = _tree_usage(path)
            report[label] = {'path': str(path), 'bytes': size, 'files': count,
                             'truncated': truncated}
        else:
            report[label] = {'path': str(path), 'bytes': 0, 'files': 0, 'truncated': False}
    candidates = []
    staging_root_dir = areas['staging']
    if staging_root_dir.is_dir():
        try:
            children = sorted(staging_root_dir.iterdir())
        except OSError:
            children = []
        for child in children:
            if child.is_dir() and not child.is_symlink() and \
                    (child.name.startswith('appinstall-url-')
                     or child.name.startswith('appinstall-inspect-')):
                size, count, _ = _tree_usage(child)
                candidates.append({'path': str(child), 'bytes': size, 'files': count})
    # E-F6: content-addressed package-cache entries left by passive previews
    # that were never installed are reclaimable. List the ones no registry
    # record references (the actual deletion lives in container_backend's
    # prune_package_cache so the grace window and lock stay in one place).
    package_cache = areas['package-cache']
    if package_cache.is_dir() and not package_cache.is_symlink():
        try:
            registry = json.loads(
                (data_home / 'appinstall' / 'containers' / 'registry.json').read_text())
        except (OSError, ValueError):
            registry = {}
        referenced = set()
        if isinstance(registry, dict):
            for record in registry.values():
                if isinstance(record, dict) and isinstance(record.get('sha256'), str):
                    referenced.add(record['sha256'].lower())
        try:
            entries = sorted(package_cache.iterdir())
        except OSError:
            entries = []
        for entry in entries:
            if entry.is_symlink() or not entry.is_file():
                continue
            if entry.name.split('.', 1)[0].lower() in referenced:
                continue
            try:
                size = entry.stat().st_size
            except OSError:
                continue
            candidates.append({'path': str(entry), 'bytes': size, 'files': 1})
    try:
        free = free_bytes(data_home if data_home.exists() else Path.home())
    except OSError:
        free = None
    return {'areas': report, 'free_bytes': free, 'reserve_bytes': MIN_FREE_BYTES,
            'cleanup_candidates': candidates}
