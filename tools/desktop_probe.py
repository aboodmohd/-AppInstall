#!/usr/bin/env python3
"""Inspect the running desktop: AT-SPI controls or structured KDE evidence.

AT-SPI mode (original interface, used by kde_search.py and others):

    desktop_probe.py [appfilter] [needle] [action] [role]

Evidence mode (read-only; never changes settings or installs anything):

    desktop_probe.py --evidence [--output FILE]

Every fact is collected by reading files or querying local services. Items
that need a human to look at the screen are listed under
``requires_owner_confirmation`` instead of being reported as automated passes.
"""
import datetime
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

try:
    import gi
    gi.require_version('Atspi', '2.0')
    from gi.repository import Atspi
except (ImportError, ValueError, AttributeError):
    # Some systems ship a ``gi`` module without the introspection API.
    Atspi = None

ROOT = Path(__file__).resolve().parents[1]
MIME_TYPES = (
    'application/vnd.debian.binary-package', 'application/x-deb',
    'application/x-rpm', 'application/vnd.flatpak',
    'application/vnd.flatpak.ref', 'application/vnd.flatpak.repo',
    'application/vnd.appimage', 'application/x-iso9660-appimage',
    'application/x-quickdrop-appimage',
    'application/x-compressed-tar',
    'application/x-xz-compressed-tar',
    'application/x-bzip2-compressed-tar',
    'application/x-zstd-compressed-tar',
    'application/zip',
)
OWNER_CHECKS = (
    'KRunner shows each managed app and opens it',
    'taskbar groups each running app under its own icon',
    'notification appears for a failed launch',
    'keyboard navigation reaches every control',
    'Breeze Light and Dark render correctly',
    '100/125/150/200% scaling stays readable',
    'suspend/resume, logout/login and reboot keep launchers working',
)


def command(args, timeout=10):
    """Run a read-only command; return stripped text or '' on failure."""
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return ''
    return result.stdout.strip() if result.returncode == 0 else ''


def kde_config(file, group, key, default=''):
    for reader in ('kreadconfig6', 'kreadconfig5'):
        if shutil.which(reader):
            value = command([reader, '--file', file, '--group', group, '--key', key])
            return value or default
    return default


def session_environment():
    return {
        'session_type': os.environ.get('XDG_SESSION_TYPE', ''),
        'desktop': os.environ.get('XDG_CURRENT_DESKTOP', ''),
        'wayland_display': bool(os.environ.get('WAYLAND_DISPLAY')),
        'x11_display': bool(os.environ.get('DISPLAY')),
        'xwayland_socket': Path('/tmp/.X11-unix/X0').exists(),
    }


def kde_versions():
    return {
        'plasmashell': command(['plasmashell', '--version']),
        'kwin': command(['kwin_wayland', '--version']) or command(['kwin_x11', '--version']),
        'krunner': command(['krunner', '--version']),
        'dolphin': command(['dolphin', '--version']),
    }


def parse_scale(kscreen_output):
    """Return [(output, scale)] from kscreen-doctor -o text (ANSI stripped)."""
    found = []
    name = ''
    for line in kscreen_output.splitlines():
        line = re.sub(r'\x1b\[[0-9;]*m', '', line)
        match = re.search(r'Output:\s*\d+\s+(\S+)', line)
        if match:
            name = match.group(1)
        scale = re.search(r'Scale:\s*([0-9.]+)', line)
        if scale and name:
            try:
                found.append((name, float(scale.group(1))))
            except ValueError:
                continue
    return found


def display_state():
    text = command(['kscreen-doctor', '-o'])
    return {
        'outputs': parse_scale(text),
        'modes': re.findall(r'Modes:\s*(.+)', text),
        'raw_ok': bool(text),
    }


def theme_state():
    icon_theme = kde_config('kdeglobals', 'Icons', 'Theme', 'breeze')
    scheme = kde_config('kdeglobals', 'General', 'ColorScheme', '')
    font = kde_config('kdeglobals', 'General', 'font', '')
    inherits = []
    index = Path('/usr/share/icons') / icon_theme / 'index.theme'
    try:
        for line in index.read_text(errors='replace').splitlines():
            if line.startswith('Inherits='):
                inherits = [name.strip() for name in line.split('=', 1)[1].split(',') if name.strip()]
    except OSError:
        pass
    return {'icon_theme': icon_theme, 'icon_inherits': inherits,
            'color_scheme': scheme, 'font': font}


def appinstall_identity():
    for binary, query in (('pacman', ['pacman', '-Q', 'abood-appinstall']),
                          ('dpkg-query', ['dpkg-query', '-W', 'abood-appinstall']),
                          ('rpm', ['rpm', '-q', 'abood-appinstall'])):
        if shutil.which(binary):
            found = command(query)
            if found:
                return {'manager': binary, 'record': found}
    return {'manager': '', 'record': ''}


def mime_defaults():
    result = {}
    for mime in MIME_TYPES:
        result[mime] = command(['xdg-mime', 'query', 'default', mime])
    return result


def icon_state():
    installed = sorted(Path('/usr/share/icons/hicolor').glob(
        '*/apps/io.github.aboodmohd.AppInstall.png'))
    return {'hicolor_icons': len(installed),
            'sizes': sorted(path.parent.parent.name for path in installed)}


def service_state():
    caps = ''
    if shutil.which('gdbus'):
        caps = command(['gdbus', 'call', '--session', '--dest', 'org.freedesktop.Notifications',
                        '--object-path', '/org/freedesktop/Notifications',
                        '--method', 'org.freedesktop.Notifications.GetCapabilities'])
    runner = command(['busctl', '--user', 'list', '--no-pager']) if shutil.which('busctl') else ''
    return {
        'notifications_available': bool(caps),
        'notification_capabilities': caps[:300],
        'krunner_service_present': 'org.kde.krunner' in runner,
        'krunner_query_requires_ui': True,
    }


def fuse_state():
    fusermount = shutil.which('fusermount') or shutil.which('fusermount3') or ''
    filesystems = Path('/proc/filesystems').read_text() if Path('/proc/filesystems').is_file() else ''
    return {
        'fuse_device': Path('/dev/fuse').exists(),
        'fusermount': fusermount,
        'kernel_fuse_registered': bool(re.search(r'\bfuse\b', filesystems)),
        # Detection only: never executes an AppImage to test compatibility.
        'genuine_execution_tested': False,
    }


def launcher_state():
    data = Path(os.environ.get('XDG_DATA_HOME', Path.home() / '.local/share'))
    registry = data / 'appinstall/launchers.json'
    records = {}
    if registry.is_file() and not registry.is_symlink():
        try:
            loaded = json.loads(registry.read_text())
            if isinstance(loaded, dict):
                records = loaded
        except (OSError, ValueError):
            pass
    managed = []
    for entry in sorted((data / 'applications').glob('*.desktop')):
        try:
            if 'X-AppInstall' in entry.read_text(errors='replace'):
                managed.append(entry.name)
        except OSError:
            continue
    return {
        'registry_entries': len(records),
        'formats': sorted({str(record.get('format', '')) for record in records.values()
                           if isinstance(record, dict)}),
        'managed_desktop_entries': len(managed),
        'managed_names': managed[:20],
    }


def collect():
    try:
        os_lines = Path('/etc/os-release').read_text().splitlines()
    except OSError:
        os_lines = []
    return {
        'schema': 1,
        'timestamp': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds'),
        'hostname': os.uname().nodename,
        'os_release': next((line.removeprefix('PRETTY_NAME=')
                            for line in os_lines
                            if line.startswith('PRETTY_NAME=')), ''),
        'session': session_environment(),
        'kde': kde_versions(),
        'display': display_state(),
        'theme': theme_state(),
        'appinstall': appinstall_identity(),
        'mime': mime_defaults(),
        'icons': icon_state(),
        'services': service_state(),
        'fuse': fuse_state(),
        'launchers': launcher_state(),
        'qt_platform': os.environ.get('QT_QPA_PLATFORM', '(default)'),
        'python': sys.version.split()[0],
        'requires_owner_confirmation': list(OWNER_CHECKS),
        'limitations': [
            'A headless or Xvfb session is not equivalent to a real Plasma desktop.',
            'KRunner results are visual; only service presence is automated here.',
            'Taskbar grouping, notifications, scaling and suspend/resume need a human.',
        ],
    }


def walk(node, depth=0):
    if node is None or depth > 22:
        return
    yield node
    if node.get_role_name() in ('menu bar', 'popup menu'):
        return
    for index in range(min(node.get_child_count(), 200)):
        try:
            yield from walk(node.get_child_at_index(index), depth + 1)
        except Exception:
            continue


def atspi_mode(argv):
    if Atspi is None:
        raise SystemExit('AT-SPI inspection needs python-gobject with the Atspi typelib.')
    root = Atspi.get_desktop(0)
    appfilter = argv[0] if len(argv) > 0 else ''
    needle = argv[1] if len(argv) > 1 else ''
    for index in range(root.get_child_count()):
        app = root.get_child_at_index(index)
        if appfilter and appfilter.lower() not in app.get_name().lower():
            continue
        for node in walk(app):
            name = node.get_name()
            if needle.lower() not in name.lower():
                continue
            actions = node.get_action_iface()
            actionnames = ([actions.get_action_name(i)
                            for i in range(actions.get_n_actions())] if actions else [])
            print(repr(name), node.get_role_name(), actionnames, flush=True)
            if (len(argv) > 2 and name == needle and actions
                    and (len(argv) < 4 or node.get_role_name() == argv[3])):
                action = argv[2]
                for i, actionname in enumerate(actionnames):
                    if actionname == action:
                        print('Invoked', actionname, actions.do_action(i), flush=True)
                        return


def evidence_mode(argv):
    output = ''
    if '--output' in argv:
        index = argv.index('--output')
        if index + 1 >= len(argv):
            raise SystemExit('--output needs a file path')
        output = argv[index + 1]
    evidence = collect()
    text = json.dumps(evidence, indent=2, sort_keys=True)
    if output:
        Path(output).parent.mkdir(parents=True, exist_ok=True)
        Path(output).write_text(text + '\n')
        print('Evidence written to ' + output)
    else:
        print(text)


def main():
    argv = sys.argv[1:]
    if '--evidence' in argv:
        evidence_mode([arg for arg in argv if arg != '--evidence'])
    else:
        atspi_mode(argv)


if __name__ == '__main__':
    main()
