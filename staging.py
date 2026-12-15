"""Disk-backed staging selection for large downloads and archives.

When the system temporary directory is RAM-backed (tmpfs), staging large
downloads there consumes RAM. `staging_root()` prefers a disk-backed directory
under the user's state home in that case, and verifies free space against a
configurable reserve before returning it.
"""
import os
from pathlib import Path

MIN_FREE_BYTES = 3 * 1024 * 1024 * 1024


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
        if resolved.startswith(mountpoint) and len(mountpoint) > len(best):
            best, resolved_type = mountpoint, kind
    return resolved_type


def is_ram_backed(path):
    return filesystem_type(path) in ('tmpfs', 'ramfs')


def free_bytes(path):
    stat = os.statvfs(path)
    return stat.f_bavail * stat.f_frsize


def staging_root(preferred=None, *, minimum_free=MIN_FREE_BYTES):
    """Choose a staging directory, preferring disk-backed storage.

    Order: explicit preferred root (when disk-backed), the state-home staging
    directory, then the system temporary directory. Raises OSError when the
    chosen root has less than `minimum_free` bytes available.
    """
    candidates = []
    if preferred is not None:
        candidates.append(Path(preferred))
    state = Path(os.environ.get('XDG_STATE_HOME', Path.home() / '.local/state')) / 'appinstall' / 'staging'
    candidates.append(state)
    candidates.append(Path(os.environ.get('TMPDIR', '/tmp')))
    for candidate in candidates:
        candidate.mkdir(parents=True, exist_ok=True, mode=0o700)
        if is_ram_backed(candidate) and candidate != candidates[0]:
            continue
        if free_bytes(candidate) < minimum_free:
            raise OSError(f'Not enough free space for staging in {candidate}: '
                          f'{free_bytes(candidate)} bytes available, '
                          f'{minimum_free} required')
        return candidate
    raise OSError('No disk-backed staging directory is available')
