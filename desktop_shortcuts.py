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
- The shortcut keeps the real application icon, name and the standalone
  launcher, so it launches exactly like the menu entry and works without
  AppInstall running.
- Ownership is recorded by content hash in
  $XDG_STATE_HOME/appinstall/desktop-shortcuts.json. A shortcut is only
  rewritten or removed when its current bytes match our record;
  user-customized shortcuts are never overwritten.
- Duplicate shortcuts for the same application are avoided: a previous
  record for the same key is retired first when it still matches.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys

SHORTCUT_TAG = 'X-AppInstall-Shortcut='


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
    tmp = path.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(records, indent=2, sort_keys=True))
    tmp.chmod(0o600)
    os.replace(tmp, path)


def _hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _sanitize_name(name):
    cleaned = re.sub(r'[/\x00-\x1f]', '-', str(name)).strip()
    return cleaned or 'Application'


def _desktop_content(record, exec_target, icon):
    description = (record.get('description') or '').strip()
    comment = description.splitlines()[0] if description else 'Installed with AppInstall'
    lines = ['[Desktop Entry]',
             'Type=Application',
             'Version=1.0',
             'Name=' + _sanitize_name(record.get('name') or record['key']),
             'Comment=' + comment,
             'Exec=' + exec_target + ' %U',
             'Icon=' + icon,
             'Terminal=false',
             'Categories=Utility;',
             SHORTCUT_TAG + record['key']]
    return '\n'.join(lines) + '\n'


def add_shortcut(record, *, desktop=None, state_home=None, confirm=None):
    """Create (or refresh) the desktop shortcut for one app record.

    `confirm` is an optional callable(message)->bool gate for GUI use;
    it is never needed for ownership-safe operations here.
    Returns the created shortcut path.
    """
    if not isinstance(record, dict) or 'key' not in record:
        raise ShortcutError('Invalid application record.')
    raw = record.get('raw') or {}
    launcher = raw.get('standalone_launcher') or ''
    if not launcher or not Path(launcher).is_file():
        raise ShortcutError(
            'This application has no standalone launcher; repair or reinstall it '
            'before adding a desktop shortcut.')
    icon = record.get('icon') or ''
    if icon and not (Path(icon).is_file() and not Path(icon).is_symlink()):
        icon = ''
    icon_name = record.get('icon_name') or ''
    icon = icon or icon_name or 'package-x-generic'

    target_dir = Path(desktop) if desktop else desktop_dir()
    if not target_dir.is_dir():
        raise ShortcutError(f'Desktop directory not found: {target_dir}')
    name = _sanitize_name(record.get('name') or record['key'])
    target = target_dir / f'{name}.desktop'
    content = _desktop_content(record, launcher, icon)
    digest = hashlib.sha256(content.encode()).hexdigest()

    records = _load_records(state_home)
    # Avoid duplicates: retire our own older records for this key first.
    for path, meta in list(records.items()):
        if meta.get('key') == record['key'] and path != str(target):
            candidate = Path(path)
            if candidate.is_file() and _hash(candidate) == meta.get('sha256'):
                candidate.unlink(missing_ok=True)
            records.pop(path, None)
    # Never overwrite a user-customized shortcut.
    if target.exists():
        meta = records.get(str(target))
        ours = meta and meta.get('key') == record['key'] and meta.get('sha256') == _hash(target)
        if not ours:
            raise ShortcutError(
                f'{target} already exists and is not an AppInstall-managed '
                'shortcut; it will not be overwritten.')
    target.write_text(content)
    target.chmod(stat.S_IRWXU | stat.S_IRGRP | stat.S_IXGRP | stat.S_IROTH | stat.S_IXOTH)  # 0o755
    records[str(target)] = {'key': record['key'], 'sha256': digest}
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
        if _hash(candidate) != meta.get('sha256'):
            raise ShortcutError(
                f'{path} was customized after installation; it will not be removed.')
        candidate.unlink()
        records.pop(path, None)
        removed.append(str(candidate))
    if not removed:
        raise ShortcutError('No AppInstall-managed desktop shortcut for this application.')
    _save_records(records, state_home)
    return removed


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
