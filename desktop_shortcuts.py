#!/usr/bin/env python3
"""Add/remove desktop shortcuts for managed applications (v2.0.1 M2).

Design rules:
- Shortcuts are REGULAR executable .desktop files in the user's configured
  XDG desktop directory — never symbolic links. KDE's desktop containment
  shows trust overlays for symlinked/untrusted desktop files; regular
  user-owned files avoid that, and global overlay settings are never
  touched.
- The desktop directory comes from ~/.config/user-dirs.dirs
  (XDG_DESKTOP_DIR), so localized directory names (e.g. a translated
  "Desktop") are honored; $HOME/Desktop is the fallback.
- The shortcut keeps the real application icon, name and launch target, so
  it launches exactly like the menu entry and works without AppInstall
  running. The launch target is the standalone launcher when one exists; a
  native Flatpak without a standalone launcher is shortcut-able through its
  validated desktop-entry Exec argv (never an unvalidated command). Shortcut
  eligibility depends only on a safely launchable target — icon availability
  never gates it; the icon is the validated real path, a theme icon name, or
  the generic icon, in that order.
- Ownership is recorded by content hash in
  $XDG_STATE_HOME/appinstall/desktop-shortcuts.json. A shortcut is only
  rewritten or removed when its current bytes match our record;
  user-customized shortcuts are never overwritten.
- Duplicate shortcuts for the same application are avoided: a previous
  record for the same key is retired first when it still matches.
- Writes are atomic (exclusive temporary file + fsync + rename) and the
  result is verified with lstat to be a regular, user-owned 0755 file.
  Symbolic links at the target path are refused, never followed; the
  target is re-verified (same inode, same bytes) immediately before the
  rename, and removals are conditional the same way, so a file swapped in
  concurrently is never overwritten or removed. The Exec line follows the
  Desktop Entry Spec escaping rules (reserved characters, field codes,
  value escaping), and every field is kept to a single, injection-free
  line.
- Uninstalling an application removes its managed shortcut so no broken link
  is left behind, while a customized shortcut is preserved and reported.
"""
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile

SHORTCUT_TAG = 'X-AppInstall-Shortcut='
_SHORTCUT_MODE = stat.S_IRWXU | stat.S_IRGRP | stat.S_IXGRP | stat.S_IROTH | stat.S_IXOTH
_CONTROL_CHARS = re.compile(r'[\x00-\x1f\x7f]')
# Desktop Entry Spec 1.5 section 7: reserved characters in an Exec argument.
_EXEC_RESERVED = frozenset(' \t\n"\'\\><~|&;$*?#()`')
# Desktop Entry Spec 1.5 section 5.2: field codes pass through an Exec line
# unquoted and undoubled; everything else is escaped as a literal argument.
_FIELD_CODES = frozenset('%f %F %u %U %d %D %n %N %v %m %i %c %k'.split())


class ShortcutError(RuntimeError):
    """Raised when a shortcut cannot be safely created or removed."""


def desktop_dir(home=None):
    """Configured XDG desktop directory, honoring localized names."""
    home = Path(home) if home else Path(os.environ.get('HOME', Path.home()))
    config = Path(os.environ.get('XDG_CONFIG_HOME', home / '.config'))
    entry = None
    try:
        for line in (config / 'user-dirs.dirs').read_text(errors='replace').splitlines():
            if line.startswith('XDG_DESKTOP_DIR='):
                entry = line.split('=', 1)[1].strip().strip('"')
                break
    except OSError:
        pass
    if entry:
        # Values are quoted, $HOME-prefixed shell strings.
        path = Path(entry.replace('$HOME', str(home)))
        if not path.is_absolute():
            path = home / path
        return path
    return home / 'Desktop'


def records_path(state_home=None):
    state = Path(state_home) if state_home else Path(
        os.environ.get('XDG_STATE_HOME', Path.home() / '.local/state'))
    return state / 'appinstall' / 'desktop-shortcuts.json'


def _load_records(state_home=None):
    path = records_path(state_home)
    try:
        value = json.loads(path.read_text())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_records(records, state_home=None):
    path = records_path(state_home)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # mkstemp (O_CREAT|O_EXCL) instead of a predictable .json.tmp name, so
    # a pre-planted symlink can never redirect the records write.
    temporary = _write_temporary(path, json.dumps(records, indent=2,
                                                  sort_keys=True), 0o600)
    _atomic_replace(temporary, path)


def _hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _sanitize_name(name):
    """A single safe filename component: no separators, no control characters."""
    cleaned = re.sub(r'[/\x00-\x1f\x7f]', '-', str(name)).strip()
    return cleaned or 'Application'


def _escape_exec(path):
    """Escape one Exec argument per Desktop Entry Spec 1.5 section 7.

    A literal percent sign is doubled (field-code rule). An argument
    containing any reserved character is quoted, escaping the double quote,
    backtick, dollar sign and backslash inside the quotes; the file-level
    value escaping (backslash -> double backslash) is then applied on top,
    because the spec applies that rule before the quoting rule at parse
    time (a literal backslash in a quoted argument needs four backslashes
    in the file, a literal dollar sign needs ``\\$``).
    """
    argument = str(path).replace('%', '%%')
    if any(character in _EXEC_RESERVED for character in argument):
        inner = (argument.replace('\\', '\\\\')
                         .replace('"', '\\"')
                         .replace('`', '\\`')
                         .replace('$', '\\$'))
        quoted = '"' + inner + '"'
    else:
        quoted = argument
    return quoted.replace('\\', '\\\\')


def _safe_target(target_dir, name):
    """Resolve the shortcut path and refuse anything that leaves the desktop."""
    target = target_dir / (name + '.desktop')
    try:
        resolved_dir = target_dir.resolve()
        resolved = target.resolve()
    except OSError as error:
        raise ShortcutError(f'Cannot resolve the shortcut path: {error}') from error
    if resolved.parent != resolved_dir:
        raise ShortcutError('The shortcut name would escape the desktop directory.')
    return target


def _open_no_follow(path):
    """Open path for reading without following a final symbolic link.

    Verifies via fstat that the opened file is a regular file owned by the
    current user. Returns (descriptor, stat result). Raises ShortcutError
    for symlinks, unexpected file types, or foreign ownership; lets
    FileNotFoundError propagate when the path is missing.
    """
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError as error:
        if error.errno == errno.ELOOP:
            raise ShortcutError(
                f'{path} is a symbolic link; AppInstall never writes through '
                'one.') from error
        raise
    try:
        info = os.fstat(descriptor)
    except BaseException:
        os.close(descriptor)
        raise
    if not stat.S_ISREG(info.st_mode):
        os.close(descriptor)
        raise ShortcutError(
            f'{path} is not a regular file; it will not be modified.')
    if hasattr(os, 'getuid') and info.st_uid != os.getuid():
        os.close(descriptor)
        raise ShortcutError(
            f'{path} is not owned by the current user; it will not be modified.')
    return descriptor, info


def _content_sha256(descriptor):
    digest = hashlib.sha256()
    while True:
        chunk = os.read(descriptor, 65536)
        if not chunk:
            break
        digest.update(chunk)
    return digest.hexdigest()


def _write_temporary(target, content, mode):
    """Write content to a fresh exclusive temporary file next to target.

    mkstemp creates with O_CREAT|O_EXCL, so the temporary file can never be
    a pre-planted symlink. Returns the temporary path; the caller owns the
    rename (or the cleanup).
    """
    data = content.encode('utf-8')
    descriptor, temporary = tempfile.mkstemp(prefix='.' + target.name + '.',
                                             suffix='.tmp', dir=str(target.parent))
    try:
        with os.fdopen(descriptor, 'wb') as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, mode)
        return temporary
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def _require_unchanged(target, info, expected_sha256):
    """Re-verify the target immediately before the atomic rename.

    The target must still be the exact regular file that was validated:
    the same inode (a swap is refused) and the same bytes (an in-place
    edit is refused). Symbolic links are refused by _open_no_follow;
    FileNotFoundError propagates when the target is gone.
    """
    descriptor, current = _open_no_follow(target)
    try:
        if (current.st_dev, current.st_ino) != (info.st_dev, info.st_ino):
            raise ShortcutError(
                f'{target} changed during the shortcut write; it will not be '
                'overwritten.')
        if _content_sha256(descriptor) != expected_sha256:
            raise ShortcutError(
                f'{target} changed during the shortcut write; it will not be '
                'overwritten.')
    finally:
        os.close(descriptor)


def _atomic_replace(temporary, target):
    """Rename the temporary file into place, cleaning up on failure."""
    try:
        os.replace(temporary, target)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    try:  # Best-effort: make the rename itself durable across a crash.
        directory = os.open(str(target.parent),
                            os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0))
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    except OSError:
        pass


def _unlink_if_managed(candidate, expected_sha256):
    """Unlink only when the file is still exactly the file we recorded.

    Raises ShortcutError when the file was customized, swapped, or is not a
    regular user-owned file; FileNotFoundError propagates when it is gone.
    """
    info = os.lstat(candidate)
    if stat.S_ISLNK(info.st_mode):
        raise ShortcutError(
            f'{candidate} is a symbolic link; AppInstall never removes through '
            'one.')
    if _hash(candidate) != expected_sha256:
        raise ShortcutError(
            f'{candidate} was customized after installation; it will not be '
            'removed.')
    descriptor, pinned = _open_no_follow(candidate)
    try:
        if _content_sha256(descriptor) != expected_sha256:
            raise ShortcutError(
                f'{candidate} was customized after installation; it will not '
                'be removed.')
    finally:
        os.close(descriptor)
    current = os.lstat(candidate)
    if (not stat.S_ISREG(current.st_mode)
            or (current.st_dev, current.st_ino) != (pinned.st_dev, pinned.st_ino)):
        raise ShortcutError(
            f'{candidate} changed during removal; it will not be removed.')
    candidate.unlink()


def _verify_owned_regular(target):
    """Confirm the shortcut is a regular file owned by the current user.

    Uses lstat, so a symbolic link swapped in after the rename cannot pass
    verification by pointing at a regular file.
    """
    info = os.lstat(target)
    if not stat.S_ISREG(info.st_mode):
        raise ShortcutError(f'{target} is not a regular file after write.')
    if hasattr(os, 'getuid') and info.st_uid != os.getuid():
        raise ShortcutError(f'{target} is not owned by the current user after write.')


def _escape_exec_token(token):
    """Escape one Exec token, passing Desktop Entry field codes through.

    A native Flatpak Exec already carries field codes (``%u`` etc.) and the
    exact argv Flatpak expects; those codes must survive verbatim, while any
    other argument is escaped as a literal per the spec.
    """
    token = str(token)
    if token in _FIELD_CODES:
        return token
    return _escape_exec(token)


def _desktop_content(record, exec_target, icon):
    description = (record.get('description') or '').strip()
    comment = description.splitlines()[0] if description else 'Installed with AppInstall'
    comment = _CONTROL_CHARS.sub(' ', comment).strip() or 'Installed with AppInstall'
    icon = _CONTROL_CHARS.sub('', str(icon))
    if isinstance(exec_target, (list, tuple)):
        # A validated native Flatpak argv is written verbatim (field codes
        # preserved, other arguments quoted). No %U is appended: the argv
        # already ends at the application ID, and an extra field code there
        # would be parsed as a command inside the sandbox.
        command = ' '.join(_escape_exec_token(token) for token in exec_target)
    else:
        command = _escape_exec(exec_target) + ' %U'
    lines = ['[Desktop Entry]',
             'Type=Application',
             'Version=1.0',
             'Name=' + _sanitize_name(record.get('name') or record['key']),
             'Comment=' + comment,
             'Exec=' + command,
             'Icon=' + icon,
             'Terminal=false',
             'Categories=Utility;',
             SHORTCUT_TAG + record['key']]
    return '\n'.join(lines) + '\n'


_NO_LAUNCH_TARGET = (
    'This application has no standalone launcher; repair or reinstall it '
    'before adding a desktop shortcut.')


def shortcut_launch_target(record):
    """The validated launch target for a desktop shortcut.

    Returns the standalone launcher path (a string) when one exists, or —
    for a native Flatpak without a standalone launcher — the exact argv of
    its validated desktop-entry ``Exec=`` line (a list), derived through
    ``launch_monitor.flatpak_exec_argv``. An unvalidated Exec is always
    refused. Raises ShortcutError when no safely launchable target exists.
    """
    if not isinstance(record, dict) or 'key' not in record:
        raise ShortcutError('Invalid application record.')
    key = record['key']
    if not isinstance(key, str) or not key or _CONTROL_CHARS.search(key):
        raise ShortcutError('Invalid application key for a desktop shortcut.')
    raw = record.get('raw') or {}
    launcher = raw.get('standalone_launcher') or ''
    if launcher:
        if not Path(launcher).is_file():
            raise ShortcutError(_NO_LAUNCH_TARGET)
        if _CONTROL_CHARS.search(launcher):
            raise ShortcutError(
                'The application launcher path contains control characters; it '
                'cannot be represented safely in a single Exec line.')
        if '=' in launcher:
            raise ShortcutError(
                'The Desktop Entry Spec forbids "=" in an Exec program path; the '
                'application launcher path must be changed.')
        return launcher
    appid = raw.get('appid') or (
        key.rsplit(':', 1)[-1] if key.startswith('flatpak:') else '')
    desktop = record.get('desktop') or ''
    if appid and desktop and Path(desktop).is_file():
        import launch_monitor
        value = launch_monitor.desktop_values(
            Path(desktop).read_text(), 'Desktop Entry').get('Exec', '')
        try:
            argv = launch_monitor.flatpak_exec_argv(value, appid)
        except ValueError as error:
            raise ShortcutError(str(error)) from error
        for token in argv:
            if _CONTROL_CHARS.search(token):
                raise ShortcutError(
                    'The Flatpak Exec line contains control characters; it '
                    'cannot be represented safely in a single Exec line.')
        return argv
    raise ShortcutError(_NO_LAUNCH_TARGET)


def can_add_shortcut(record):
    """Shortcut eligibility depends only on a safely launchable target —
    never on icon availability."""
    try:
        shortcut_launch_target(record)
    except ShortcutError:
        return False
    return True


def has_shortcut(key, state_home=None):
    """True when a desktop shortcut record exists for this key and its
    target file is still on disk (managed or customized). Drives the
    Remove Desktop Shortcut action independently of the launcher state."""
    if not isinstance(key, str) or not key:
        return False
    records = _load_records(state_home)
    return any(meta.get('key') == key and Path(path).is_file()
               for path, meta in records.items())


def add_shortcut(record, *, desktop=None, state_home=None, confirm=None):
    """Create (or refresh) the desktop shortcut for one app record.

    `confirm` is an optional callable(message)->bool gate for GUI use;
    it is never needed for ownership-safe operations here.
    Returns the created shortcut path.
    """
    exec_target = shortcut_launch_target(record)
    key = record['key']
    # The real icon when one validates; a theme icon name the desktop
    # environment can resolve; the generic icon only when nothing exists.
    import icon_resolver
    icon = icon_resolver.resolve_icon(record)
    if not icon:
        icon = record.get('icon_name') or ''
    icon = icon or 'package-x-generic'

    target_dir = Path(desktop) if desktop else desktop_dir()
    if not target_dir.is_dir():
        raise ShortcutError(f'Desktop directory not found: {target_dir}')
    name = _sanitize_name(record.get('name') or key)
    target = _safe_target(target_dir, name)
    content = _desktop_content(record, exec_target, icon)
    digest = hashlib.sha256(content.encode()).hexdigest()

    records = _load_records(state_home)
    # Avoid duplicates: retire our own older records for this key first.
    for path, meta in list(records.items()):
        if meta.get('key') == key and path != str(target):
            candidate = Path(path)
            try:
                _unlink_if_managed(candidate, meta.get('sha256'))
            except (ShortcutError, OSError):
                pass  # not (or no longer) ours: the record is retired regardless
            records.pop(path, None)
    # Never write through a symbolic link and never overwrite a
    # user-customized shortcut: the target is opened without following
    # symlinks and re-verified immediately before the atomic rename, so a
    # file swapped in concurrently is refused instead of clobbered.
    pinned = None
    try:
        descriptor, info = _open_no_follow(target)
    except FileNotFoundError:
        pass  # missing: this becomes a fresh create
    else:
        try:
            existing = _content_sha256(descriptor)
        finally:
            os.close(descriptor)
        meta = records.get(str(target))
        if not (meta and meta.get('key') == key
                and meta.get('sha256') == existing):
            raise ShortcutError(
                f'{target} already exists and is not an AppInstall-managed '
                'shortcut; it will not be overwritten.')
        pinned = info
    temporary = _write_temporary(target, content, _SHORTCUT_MODE)
    try:
        if pinned is not None:
            try:
                _require_unchanged(target, pinned, existing)
            except FileNotFoundError:
                pass  # target vanished; a fresh create is safe
        _atomic_replace(temporary, target)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    _verify_owned_regular(target)
    records[str(target)] = {'key': key, 'sha256': digest}
    _save_records(records, state_home)
    return target


def remove_shortcut(record, *, desktop=None, state_home=None):
    """Remove the shortcut only when its bytes still match our record."""
    records = _load_records(state_home)
    removed = []
    for path, meta in list(records.items()):
        if meta.get('key') != record.get('key'):
            continue
        candidate = Path(path)
        if candidate.is_symlink():
            records.pop(path, None)
            _save_records(records, state_home)
            raise ShortcutError(f'{path} is no longer a regular file; record cleared.')
        if not candidate.is_file():
            records.pop(path, None)
            continue
        try:
            _unlink_if_managed(candidate, meta.get('sha256'))
        except FileNotFoundError:
            records.pop(path, None)
            continue
        records.pop(path, None)
        removed.append(str(candidate))
    if not removed:
        raise ShortcutError('No AppInstall-managed desktop shortcut for this application.')
    _save_records(records, state_home)
    return removed


def remove_shortcut_on_uninstall(key, *, desktop=None, state_home=None):
    """Best-effort removal of the managed desktop shortcut during uninstall.

    A customized shortcut is never modified. Returns a short note when one was
    intentionally left behind, otherwise an empty string. The expected
    "nothing to remove" and "customized" outcomes never raise, so uninstall
    cleanup can call this safely after the application is already removed.
    """
    try:
        remove_shortcut({'key': key}, desktop=desktop, state_home=state_home)
        return ''
    except ShortcutError as error:
        if 'customized' in str(error):
            return (' Its customized desktop shortcut was left in place; the '
                    'application it launched is gone, so you can delete it.')
        return ''
    except OSError:
        return ''


def list_shortcuts(state_home=None):
    records = _load_records(state_home)
    result = []
    for path, meta in sorted(records.items()):
        candidate = Path(path)
        result.append({'path': path, 'key': meta.get('key'),
                       'exists': candidate.is_file(),
                       'managed': candidate.is_file() and _hash(candidate) == meta.get('sha256')})
    return result


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(description='AppInstall desktop shortcuts')
    parser.add_argument('--add', metavar='KEY')
    parser.add_argument('--remove', metavar='KEY')
    parser.add_argument('--list', action='store_true')
    parser.add_argument('--desktop-dir', action='store_true')
    args = parser.parse_args(argv)
    if args.desktop_dir:
        print(desktop_dir())
        return 0
    if args.list:
        for item in list_shortcuts():
            print(f"{item['key']}: {item['path']} "
                  f"({'managed' if item['managed'] else 'modified/missing'})")
        return 0
    if args.add or args.remove:
        import manager
        key = args.add or args.remove
        inventory = manager.load_inventory()
        match = next((a for a in inventory if a['key'] == key), None)
        if match is None:
            print(f'No managed application with key {key}', file=sys.stderr)
            return 1
        try:
            if args.add:
                path = add_shortcut(match)
                print(f'Shortcut added: {path}')
            else:
                for path in remove_shortcut(match):
                    print(f'Shortcut removed: {path}')
        except ShortcutError as error:
            print(str(error), file=sys.stderr)
            return 1
        return 0
    parser.print_help()
    return 2


if __name__ == '__main__':
    raise SystemExit(main())
