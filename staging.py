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
import os
from pathlib import Path

MIN_FREE_BYTES = 3 * 1024 * 1024 * 1024
_RAM_TYPES = ('tmpfs', 'ramfs')


def _mounts():
    try:
        lines = Path('/proc/mounts').read_text().splitlines()
    except OSError:
        return []
    mounts = []
    for line in lines:
        fields = line.split()
        if len(fields) >= 3:
            mounts.append((fields[1].replace('\\040', ' '), fields[2]))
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
    if candidate.is_symlink():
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
        candidate.chmod(0o700)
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
