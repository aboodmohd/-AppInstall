#!/usr/bin/env python3
"""Detect AppInstall's installation mode and repair stale desktop entries.

Read-only by default. The only mutation is an explicit desktop-entry repair,
which rewrites the Exec line of an AppInstall entry whose launcher is missing
or points outside the verified native installation.
"""
import functools
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

PACKAGE = 'abood-appinstall'
NATIVE_EXEC = Path('/usr/bin/abood-appinstall')
NATIVE_MODULE_DIR = Path('/usr/lib/abood-appinstall')
DESKTOP_ID = 'io.github.aboodmohd.AppInstall.desktop'


def owner(path):
    """Return the package owning path, or an empty string on any failure."""
    checks = (
        ('pacman', ['pacman', '-Qoq', '--', str(path)]),
        ('dpkg', ['dpkg-query', '-S', str(path)]),
        ('rpm', ['rpm', '-qf', '--qf', '%{NAME}\n', str(path)]),
    )
    for manager, argv in checks:
        try:
            result = subprocess.run(argv, capture_output=True, text=True,
                                    timeout=8, check=False)
        except (OSError, subprocess.SubprocessError):
            continue
        if result.returncode == 0:
            value = result.stdout.strip().splitlines()[0] if result.stdout.strip() else ''
            if manager == 'dpkg' and ':' in value:
                value = value.split(':', 1)[0]
            if value == PACKAGE:
                return value
    return ''


@functools.lru_cache(maxsize=1)
def native_installation():
    """True only when a verified native package owns the CLI."""
    return NATIVE_EXEC.is_file() and owner(NATIVE_EXEC) == PACKAGE


def packaged_helper():
    for candidate in (NATIVE_MODULE_DIR/'appinstall-installer',
                      Path(__file__).resolve().parent/'appinstall-installer'):
        if candidate.is_file() and not candidate.is_symlink():
            return candidate
    return None


def user_desktop_entry(home=None):
    root = (Path(home)/'.local/share' if home else
            Path(os.environ.get('XDG_DATA_HOME', Path.home()/'.local/share')))
    return root/'applications'/DESKTOP_ID


def repair_user_desktop_entry(home=None):
    """Repair only an AppInstall entry with a stale/missing launcher.

    Native installations must execute the package-owned CLI. Other desktop
    entries and user-edited fields are preserved.
    """
    if not native_installation():
        return False
    entry = user_desktop_entry(home)
    if not entry.is_file() or entry.is_symlink():
        return False
    try:
        lines = entry.read_text(encoding='utf-8').splitlines()
    except (OSError, UnicodeError):
        return False
    exec_index = next((i for i, line in enumerate(lines)
                       if line.startswith('Exec=')), None)
    if exec_index is None:
        return False
    try:
        current, *args = shlex.split(lines[exec_index][5:].strip())
    except ValueError:
        return False
    expected = str(NATIVE_EXEC)
    if current == expected:
        return False
    # Only repair entries that clearly belong to AppInstall, use an explicit
    # absolute/~ launcher path, and whose launcher is gone. Existing portable
    # launchers and PATH-based commands are legitimate customizations: keep.
    text = '\n'.join(lines)
    is_ours = ('Name=AppInstall' in text or 'abood-appinstall' in current or
               '/appinstall' in current)
    if not is_ours or not current.startswith(('~', '/')):
        return False
    if Path(os.path.expanduser(current)).exists():
        return False
    lines[exec_index] = 'Exec='+shlex.join([expected, *args])
    fd, name = tempfile.mkstemp(dir=entry.parent,
                                prefix='.'+entry.name+'.', suffix='.tmp')
    with os.fdopen(fd, 'w', encoding='utf-8') as handle:
        handle.write('\n'.join(lines)+'\n')
    # E-F17: mkstemp creates the file 0600, but a desktop entry must stay
    # readable by the desktop environment. Restore the entry's original mode
    # (falling back to a sane default) before the atomic replace.
    try:
        os.chmod(name, entry.stat().st_mode & 0o777)
    except OSError:
        try:
            os.chmod(name, 0o644)
        except OSError:
            pass
    os.replace(name, entry)
    return True


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv == ['--repair-native-desktop']:
        changed = repair_user_desktop_entry()
        print('repaired' if changed else 'unchanged')
        return 0
    print('usage: install_mode.py --repair-native-desktop', file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main())
