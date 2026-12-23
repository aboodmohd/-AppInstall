#!/usr/bin/env python3
"""One monitored entry point for AppInstall-owned launchers; never runs a shell."""
import argparse
import configparser
from contextlib import contextmanager
import datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from urllib.parse import unquote, urlparse

from package_meta import require_backend_tools

STARTUP_SECONDS = 12
LOG_BYTES = 128*1024
HISTORY = 8
MAX_OUTPUT_LINE = 16384


class UnsafeExportFile(RuntimeError):
    pass


def data_root():
    return Path(os.environ.get('XDG_DATA_HOME', Path.home()/'.local/share'))/'appinstall'


def application_runtime_root():
    """User-owned application runtime assets, independent of AppInstall removal."""
    override = os.environ.get('APPINSTALL_APP_RUNTIME')
    if override:
        return Path(override).absolute()
    return data_root().parent/'appinstall-apps'


def application_launchers_root():
    return application_runtime_root()/'launchers'


def _managed_generation(spec):
    """Return an AppInstall-managed AppImage generation, if safely recorded."""
    candidates = []
    runtime = spec.get('runtime') if isinstance(spec, dict) else None
    if isinstance(runtime, dict):
        candidates.append(runtime.get('generation'))
        candidates.append(runtime.get('generation_path'))
    manifest_name = spec.get('manifest') if isinstance(spec, dict) else None
    if isinstance(manifest_name, str):
        manifest = Path(manifest_name)
        if manifest.is_file() and not manifest.is_symlink():
            try:
                info = json.loads(manifest.read_text(encoding='utf-8'))
                if isinstance(info, dict):
                    candidates.append(info.get('generation'))
            except (OSError, ValueError, TypeError):
                pass
    for candidate in candidates:
        if not isinstance(candidate, str) or not candidate:
            continue
        generation = Path(candidate)
        if (generation.is_absolute() and not generation.is_symlink()
                and generation.name.startswith('.appinstall-')
                and generation.is_dir()):
            return generation
    return None


def standalone_launcher_path(spec, action=None):
    """Choose an application-owned destination for a standalone launcher."""
    digest_key = spec['key'] + (('\0' + action) if action else '')
    name = hashlib.sha256(digest_key.encode()).hexdigest() + '.sh'
    generation = _managed_generation(spec)
    if generation is not None:
        return generation / '.appinstall-launchers' / name
    return application_launchers_root() / name


def state_root():
    path = Path(os.environ.get('XDG_STATE_HOME', Path.home()/'.local/state'))/'appinstall'
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def _fsync_dir(path):
    """Best-effort directory fsync so a replace survives power loss."""
    try:
        fd = os.open(str(path), os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0))
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)

def atomic_json(path, value):
    path = Path(path)
    temporary = '.'+path.name+'.'+uuid.uuid4().hex+'.tmp'
    with export_directory(path.parent, create=True) as directory:
        fd = os.open(temporary, os.O_WRONLY|os.O_CREAT|os.O_EXCL, 0o600, dir_fd=directory)
        try:
            with os.fdopen(fd, 'w') as file:
                json.dump(value, file, indent=2)
                file.flush(); os.fsync(file.fileno())
            os.replace(temporary, path.name, src_dir_fd=directory, dst_dir_fd=directory)
            os.fsync(directory)
        finally:
            try:
                os.unlink(temporary, dir_fd=directory)
            except FileNotFoundError:
                pass


@contextmanager
def export_directory(path, create=False):
    path = Path(path).absolute()
    if '..' in path.parts:
        raise RuntimeError('Unsafe export destination directory: '+str(path))
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(path.anchor, flags)
    try:
        for part in path.parts[1:]:
            try:
                child = os.open(part, flags, dir_fd=fd)
            except FileNotFoundError:
                if not create:
                    raise
                try:
                    os.mkdir(part, 0o700, dir_fd=fd)
                    os.fsync(fd)
                except FileExistsError:
                    pass
                child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def sync_directory(path):
    with export_directory(path) as fd:
        os.fsync(fd)


def read_export_file(path):
    path = Path(path)
    with export_directory(path.parent) as directory:
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            os.close(fd)
            raise UnsafeExportFile('Invalid export file: '+str(path))
        with os.fdopen(fd, 'rb') as handle:
            return handle.read()


class CorruptRegistryError(ValueError):
    """E-F5: the launcher registry exists but cannot be decoded.

    Subclasses ValueError so the existing ``except (OSError, ValueError, ...)``
    guards around registry reads (e.g. launcher-existence checks) keep their
    graceful behaviour; the message carries the repair guidance instead of an
    opaque JSONDecodeError.
    """


def read_registry_records(path):
    """Read launchers.json into a dict, raising actionable guidance on corruption."""
    try:
        raw = read_export_file(path)
    except FileNotFoundError:
        return {}
    try:
        records = json.loads(raw)
    except (ValueError, UnicodeError) as error:
        raise CorruptRegistryError(
            'The AppInstall launcher registry is corrupt and was left untouched. '
            'Run "appinstall doctor" for repair guidance, or restore launchers.json '
            'from a backup before continuing. (' + str(error) + ')') from error
    if not isinstance(records, dict):
        raise CorruptRegistryError(
            'The AppInstall launcher registry is not a JSON object and was left '
            'untouched. Run "appinstall doctor" for repair guidance.')
    return records


def registry():
    return read_registry_records(data_root()/'launchers.json')


def _marked_standalone_entries():
    root = Path(os.environ.get('XDG_DATA_HOME',
                               Path.home()/'.local/share'))/'applications'
    for path in root.glob('*.desktop'):
        if path.is_symlink():
            continue
        try:
            values = desktop_values(path.read_text())
        except (OSError, UnicodeError, configparser.Error):
            continue
        key = values.get('X-AppInstall-LaunchID', '')
        if key and not key.startswith(('deb:', 'rpm:')):
            yield path, values, key


def recover_registry_from_backups():
    """Rebuild lost records from preserved launcher metadata and backups.

    Detached launchers keep X-AppInstall-LaunchID and the original text is
    stored in the private backup at install time, so a missing registry need
    not abandon them. Only AppInstall-marked launchers are considered.
    """
    recovered = 0
    for path, values, key in _marked_standalone_entries():
        backup = state_root()/'launcher-backups'/hashlib.sha256(key.encode()).hexdigest()
        if backup.is_file():
            original = backup.read_text()
            command = desktop_values(original).get('Exec', '')
        else:
            # AppImage launchers retain the original command in the entry
            # itself, so a lost backup need not abandon a wrapped launcher.
            command = values.get('X-AppInstall-Exec', '')
            if not command:
                continue
            original = re.sub(r'^Exec=.*$', lambda _: 'Exec='+command,
                              path.read_text(), flags=re.MULTILINE)
        runtime = None
        if key.startswith('appimage:'):
            # The backup's Exec is AppInstall's own monitor command. Rebuild an
            # independent command from the launcher's verified AppImage fields
            # so the entry keeps working after the manager is removed.
            manifest = Path(values.get('X-AppInstall-Manifest', ''))
            try:
                if (manifest.is_file() and not manifest.is_symlink()
                        and manifest.resolve().is_relative_to(data_root().resolve())):
                    details = json.loads(manifest.read_text(encoding='utf-8'))
                    if isinstance(details, dict):
                        runtime = dict(target=str(details.get('target', '')),
                                       generation=str(details.get('generation', '')),
                                       appdir=str(details.get('fallback', '')),
                                       working_directory=str(details.get('working_directory', '')))
            except (OSError, ValueError, TypeError):
                runtime = None
            target = values.get('X-AppInstall-Exec', '')
            appdir = runtime.get('appdir') if runtime else ''
            if appdir and not Path(appdir).is_symlink() and (Path(appdir)/'AppRun').is_file():
                command = desktop_quote(str(Path(appdir)/'AppRun'))
            elif target and not Path(target).is_symlink() and Path(target).is_file():
                command = desktop_quote(target)
        spec = dict(key=key, name=values.get('Name', key), format='recovered',
                    desktop=str(path), original_text=original,
                    desktop_hash=hashlib.sha256(path.read_bytes()).hexdigest(),
                    command=command, cwd='',
                    icon=values.get('Icon', ''), terminal=False, actions={},
                    backup=str(backup), **({'runtime': runtime} if runtime else {}))
        update_registry(key, spec)
        recovered += 1
    return recovered


def update_registry(key, value=None, *, expected_transaction=None):
    root = data_root()
    with export_directory(root, create=True) as directory:
        fd = os.open('launchers.lock', os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW,
                     0o600, dir_fd=directory)
    with os.fdopen(fd, 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        records = read_registry_records(root/'launchers.json')
        if expected_transaction is not None and (
                not isinstance(records.get(key), dict) or
                records[key].get('export_attempt') != expected_transaction):
            return
        if value is None:
            records.pop(key, None)
        else:
            records[key] = value
        atomic_json(root/'launchers.json', records)


@contextmanager
def appimage_operation_lock():
    with export_directory(data_root(), create=True) as directory:
        fd = os.open('appimage-updates.lock', os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW,
                     0o600, dir_fd=directory)
    with os.fdopen(fd, 'w') as guard:
        try:
            fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError('An AppImage operation is active. Wait for it to finish and retry.') from None
        yield


def container_operation_lock():
    root = data_root()/'containers'
    with export_directory(root, create=True) as directory:
        fd = os.open('operation.lock', os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW,
                     0o600, dir_fd=directory)
    lock = os.fdopen(fd, 'w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BaseException:
        lock.close()
        raise
    return lock


def desktop_values(text, section='Desktop Entry'):
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    parser.optionxform = str; parser.read_string(text)
    return dict(parser[section])


def desktop_quote(value, fields=False):
    # Two escaping layers: desktop-value escaping, then quoted Exec argument.
    result = str(value).replace('\\','\\\\')
    for char in ('"','`','$'):
        result = result.replace(char,'\\'+char)
    result=result.replace('\n',r'\n').replace('\t',r'\t').replace('\r',r'\r')
    return '"'+(result if fields else result.replace('%','%%'))+'"'


def decode_value(value):
    return re.sub(r'\\([sntr\\])', lambda match: {'s':' ','n':'\n','t':'\t','r':'\r','\\':'\\'}[match[1]], value)


def expand_exec(value, files, spec, action=None):
    tokens = [re.sub(r'\\([$`])',r'\1',token) for token in shlex.split(decode_value(value), posix=True)]
    result = []
    for token in tokens:
        if token in ('%U','%F','%u','%f'):
            values = list(files)
            if token in ('%F','%f'):
                values = [unquote(urlparse(item).path) if item.startswith('file://') else item for item in values]
            result.extend(values[:1] if token in ('%u','%f') else values)
        elif token == '%i':
            if spec.get('icon'): result.extend(['--icon',spec['icon']])
        elif token in ('%d','%D','%n','%N','%v','%m'):
            continue
        else:
            def field(match):
                code = match[1]
                if code == '%': return '%'
                if code == 'c': return spec['name']
                if code == 'k': return spec.get('source_desktop', spec['desktop'])
                raise ValueError('Unsupported or embedded desktop field code: %'+code)
            result.append(re.sub(r'%(.)', field, token))
    if not result or not result[0] or result[0].startswith('-'):
        raise ValueError('The launcher does not contain a valid command.')
    return result


def user_desktop_directory():
    """Read the XDG desktop location without interpreting user-dirs shell code."""
    home = Path.home()
    value = os.environ.get('XDG_DESKTOP_DIR')
    if value is None:
        config = Path(os.environ.get('XDG_CONFIG_HOME', home / '.config')) / 'user-dirs.dirs'
        try:
            for line in config.read_text().splitlines():
                match = re.fullmatch(r'\s*XDG_DESKTOP_DIR\s*=\s*"([^"\n]*)"\s*', line)
                if match:
                    value = match.group(1)
                    break
        except OSError:
            pass
    if value == '$HOME':
        return home
    if value and value.startswith('$HOME/'):
        return home / value[len('$HOME/'):]
    if value and value.startswith('/') and '$' not in value:
        return Path(value)
    return home / 'Desktop'


def relocated_desktop_launcher(spec):
    """Find a byte-identical AppInstall launcher moved to the user's desktop.

    Do not search arbitrary filesystem locations, trust modified launchers, or
    silently recreate a menu entry the user deliberately moved.
    """
    key, expected = spec.get('key'), spec.get('desktop_hash')
    if not isinstance(key, str) or not key or not isinstance(expected, str) or not re.fullmatch(r'[0-9a-f]{64}', expected):
        return None
    try:
        candidates = user_desktop_directory().glob('*.desktop')
        for path in candidates:
            try:
                if path.is_symlink() or not path.is_file() or path.stat().st_size > 1048576:
                    continue
                if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
                    continue
                if desktop_values(path.read_text()).get('X-AppInstall-LaunchID') == key:
                    return path
            except (OSError, UnicodeError, configparser.Error):
                continue
    except OSError:
        pass
    return None


def wrap_desktop(key, path, format, **extra):
    path = Path(path)
    original = path.read_text()
    meta = desktop_values(original)
    old = registry().get(key)
    if meta.get('X-AppInstall-LaunchID') == key:
        if not old: raise RuntimeError('The monitored launcher has lost its registry record.')
        script = old.get('standalone_launcher', '')
        if old.get('export_transaction'):
            if not script or not Path(script).is_file():
                raise RuntimeError('Use container re-export to repair the missing standalone launcher.')
            return old
        expected = standalone_launcher_path(old)
        if script and not Path(script).is_file():
            standalone_launcher(old)
            rewrite_launcher(old)
        elif script and str(script) != str(expected):
            # Migrate a legacy launcher without ever overwriting a customized
            # desktop entry: rewrite_launcher refuses modified files.
            try:
                standalone_launcher(old)
                rewrite_launcher(old)
            except (OSError, ValueError, RuntimeError, AttributeError,
                    TypeError, configparser.Error):
                pass
        return old
    actions = {}
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    parser.optionxform = str; parser.read_string(original)
    for section in parser.sections():
        if section.startswith('Desktop Action ') and parser.has_option(section,'Exec'):
            actions[section[15:]] = parser.get(section,'Exec')
    override=extra.pop('command_override',None)
    cwd_override=extra.pop('cwd_override',None)
    native = extra.get('native_flatpak', False)
    spec = dict(key=key, name=meta.get('Name',key), format=format, desktop=str(path),
                original_text=original, command=meta.get('Exec',''), cwd=decode_value(meta.get('Path','')),
                icon=meta.get('Icon',''), terminal=meta.get('Terminal','false').lower()=='true', actions=actions, **extra)
    if override is not None: spec['command']=override
    if cwd_override is not None:spec['cwd']=cwd_override
    # Registration is metadata-only; invalid commands are diagnosed at launch.
    backup = state_root()/'launcher-backups'/hashlib.sha256(key.encode()).hexdigest()
    backup.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not backup.exists():
        fd = os.open(backup, os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'w') as file: file.write(original)
    spec['backup'] = str(backup)
    if native:
        update_registry(key, spec)
    else:
        update_registry(key,spec)
        rewrite_launcher(spec)
    return registry()[key]



def standalone_launcher(spec, action=None):
    """Write a self-contained launcher that works without AppInstall files.

    The script prefers the monitored helper while it exists and otherwise
    executes the originally recorded command directly. Application runtime
    assets live in an application-owned directory or AppImage generation, never
    inside the manager-owned AppInstall data tree.
    """
    path = standalone_launcher_path(spec, action)
    root = path.parent
    if root.is_symlink():
        raise RuntimeError('The launcher directory is a symbolic link and cannot be used safely.')
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(root, 0o700)
    command = spec.get('command') or desktop_values(spec['original_text']).get('Exec', '')
    try:
        tokens = shlex.split(command)
    except ValueError as error:
        raise RuntimeError('Cannot preserve an invalid launcher command: '+str(error)) from error
    tokens = [re.sub(r'%(?:[fFuUdDnNickvm])', '', token) for token in tokens]
    tokens = [token for token in tokens if token]
    if not tokens:
        raise RuntimeError('The managed launcher has no command to preserve.')
    env_lines = []
    runtime = spec.get('runtime') if isinstance(spec, dict) else None
    if not isinstance(runtime, dict) or not runtime.get('target'):
        manifest = Path(spec.get('manifest', ''))
        if manifest.is_file() and not manifest.is_symlink():
            try:
                runtime = json.loads(manifest.read_text(encoding='utf-8'))
            except (OSError, ValueError, TypeError):
                runtime = None
    if isinstance(runtime, dict):
        appdir = runtime.get('fallback') or runtime.get('appdir') or ''
        target = runtime.get('target') or ''
        if appdir and target and (Path(appdir) / 'AppRun').is_file():
            env_lines = ['export APPIMAGELAUNCHER_DISABLE=1',
                         'export APPDIR=' + shlex.quote(str(appdir)),
                         'export APPIMAGE=' + shlex.quote(str(target)),
                         'cd ' + shlex.quote(str(appdir))]
    fuse_guard = []
    if (not env_lines and isinstance(runtime, dict) and runtime.get('target')
            and spec.get('format') in ('appimage', 'recovered')):
        # Explain an unavailable FUSE instead of failing inside the runtime.
        # Never retry the application through extraction: that could execute
        # it twice after an ambiguous failure.
        fuse_guard = [
            'fuse_helper=""',
            'for name in fusermount fusermount3; do',
            '  if command -v "$name" >/dev/null 2>&1; then fuse_helper=1; break; fi',
            'done',
            'if [ -z "${APPIMAGE_EXTRACT_AND_RUN:-}" ] && '
            '{ [ ! -e /dev/fuse ] || [ ! -r /dev/fuse ] || [ ! -w /dev/fuse ] || [ -z "$fuse_helper" ]; }; then',
            '  echo "This application was installed for FUSE execution, but FUSE is unavailable." >&2',
            '  echo "Reinstall it as an extracted copy, or set APPIMAGE_EXTRACT_AND_RUN=1 to try extraction." >&2',
            '  exit 1',
            'fi',
        ]
    monitor = str(Path(__file__).resolve())
    lines = ['#!/bin/sh'] + env_lines + fuse_guard + [
             'monitor='+shlex.quote(monitor),
             'registry="${XDG_DATA_HOME:-$HOME/.local/share}/appinstall/launchers.json"',
             'if [ -f "$monitor" ] && [ -f "$registry" ] && '
             'grep -Fq '+shlex.quote(spec['key'])+' "$registry"; then',
             '  exec '+shlex.quote(sys.executable)+' "$monitor" --launch '+
             shlex.quote(spec['key'])+
             ((' --action '+shlex.quote(action)) if action else '')+' -- "$@"',
             'fi',
             'exec '+' '.join(shlex.quote(token) for token in tokens)+' "$@"']
    fd, name = tempfile.mkstemp(dir=root, prefix='.launch-', suffix='.tmp')
    try:
        os.chmod(name, 0o700)
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            handle.write('\n'.join(lines)+'\n')
            handle.flush(); os.fsync(handle.fileno())
        os.replace(name, path)
    except BaseException:
        try: os.unlink(name)
        except OSError: pass
        raise
    _fsync_dir(root)
    return path


def rewrite_launcher(spec):
    if spec.get('export_transaction'):
        raise RuntimeError('Use container re-export to repair a transactional launcher.')
    path = Path(spec['desktop'])
    if path.is_symlink():
        raise RuntimeError('This launcher is a symbolic link and cannot be repaired safely.')
    if path.exists():
        current_hash = hashlib.sha256(path.read_bytes()).hexdigest()
        if current_hash not in (spec.get('desktop_hash'),hashlib.sha256(spec['original_text'].encode()).hexdigest()):
            raise RuntimeError('This launcher was modified outside AppInstall. It has not been overwritten.')
    lines, section = [], ''
    for line in spec['original_text'].splitlines():
        if line.startswith('['): section = line[1:-1]
        if section == 'Desktop Entry' and line.startswith(('Path=','DBusActivatable=','X-AppInstall-LaunchID=')):
            continue
        if line.startswith('Exec=') and (section=='Desktop Entry' or section.startswith('Desktop Action ')):
            action = ' --action '+desktop_quote(section[15:]) if section.startswith('Desktop Action ') else ''
            if section == 'Desktop Entry':
                launcher = standalone_launcher(spec)
                line = 'Exec='+desktop_quote(launcher)+' %U'
                spec['standalone_launcher'] = str(launcher)
            else:
                name = section[15:]
                action_spec = dict(spec)
                action_spec['command'] = spec.get('actions', {}).get(name, '')
                launcher = standalone_launcher(action_spec, action=name)
                line = 'Exec='+desktop_quote(launcher)+' %U'
        lines.append(line)
        if line == '[Desktop Entry]':
            lines.extend(['X-AppInstall-LaunchID='+spec['key'],'DBusActivatable=false'])
    path.parent.mkdir(parents=True,exist_ok=True)
    temporary = path.with_name('.'+path.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        with open(temporary, 'w', encoding='utf-8') as handle:
            handle.write('\n'.join(lines)+'\n')
            handle.flush(); os.fsync(handle.fileno())
        temporary.replace(path)
    except BaseException:
        try: temporary.unlink(missing_ok=True)
        except OSError: pass
        raise
    _fsync_dir(path.parent)
    spec['desktop_hash']=hashlib.sha256(path.read_bytes()).hexdigest()
    update_registry(spec['key'],spec)


def redact(text, secrets=()):
    text = re.sub(r'\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*(?:\x07|\x1b\\))','',str(text))
    for secret in sorted(set(secrets),key=len,reverse=True):
        if len(secret)>=4: text=text.replace(secret,'[REDACTED]')
    text=re.sub(r'(?i)\b(?:ghp_[A-Za-z0-9]+|github_pat_[A-Za-z0-9_]+|sk-[A-Za-z0-9_-]{12,}|eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)\b','[REDACTED]',text)
    text=re.sub(r'(?i)(bearer\s+)[A-Za-z0-9_.+/=-]+',r'\1[REDACTED]',text)
    text=re.sub(r'''(?i)((?:api[_-]?key|access[_-]?token|refresh[_-]?token|password|secret|credential|token)["']?\s*[:=]\s*)(["']).*?\2''',r'\1[REDACTED]',text)
    text=re.sub(r'(?i)((?:api[_-]?key|access[_-]?token|refresh[_-]?token|password|authorization|secret|credential|token)["\x27]?\s*[:=]\s*["\x27]?)[^\s,"\x27;&]+',r'\1[REDACTED]',text)
    text=re.sub(r'(https?://)[^/@\s]+:[^/@\s]+@',r'\1[REDACTED]@',text)
    text=re.sub(r'(https?://[^\s?#]+)\?[^\s#]*',r'\1?[REDACTED]',text)
    return text


def private_values(argv=()):
    values=[value for key,value in os.environ.items() if re.search(r'(?i)token|secret|password|credential|api.?key|authorization',key)]
    for i,token in enumerate(argv):
        if re.search(r'(?i)(?:token|secret|password|api.?key|authorization)',token):
            if '=' in token: values.append(token.split('=',1)[1])
            elif i+1<len(argv): values.append(argv[i+1])
    return values


class SafeLog:
    def __init__(self,path,secrets=()):
        self.path=Path(path); self.path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        self.secrets=secrets; self.content=''
        fd=os.open(self.path,os.O_CREAT|os.O_TRUNC|os.O_WRONLY,0o600);os.close(fd)
        self.last=time.monotonic()
    def _persist(self):
        self.path.write_text(self.content)
        self.last=time.monotonic()
    def add(self,text):
        if not self.path.exists(): return
        self.content += redact(text,self.secrets)+'\n'
        content=self.content.encode()[-LOG_BYTES:]
        self.content=content.decode(errors='ignore')
        if time.monotonic()-self.last>=0.5: self._persist()
    def flush(self):
        if not self.path.exists(): return
        self._persist()


def failure(category,detail,**extra):
    return dict(category=category,detail=detail,**extra)


def classify(output, code=None, phase='application'):
    if phase=='container': return failure('container','The container could not start. Review the container output and retry startup.')
    match=re.search(r'error while loading shared libraries:\s*([^\s:]+)',output,re.I)
    if match:
        if re.search(r'permission denied',output,re.I):return failure('permission','A required library could not be accessed because permission was denied.')
        if re.search(r'wrong ELF class|ELFCLASS|invalid ELF',output,re.I):return failure('architecture','A required library has an incompatible binary format.')
        return failure('dependency','A required shared library is missing: '+match[1],libraries=[match[1]])
    match=re.search(r'(?:port\s+|address[^\n]*?:)(\d{2,5})[^\n]{0,180}(?:already in use|EADDRINUSE)',output,re.I)
    if not match: match=re.search(r'EADDRINUSE[^\n]*?[: ](\d{2,5})',output,re.I)
    if match: return failure('port','Port '+match[1]+' is already in use.',port=int(match[1]))
    if code in (126,127): return failure('executable','The executable could not be started. Review the command and permissions.')
    if code is not None and code!=0: return failure('crash','The application exited unexpectedly during startup.')
    return None


def checked(args, timeout=60):
    result=subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=timeout,env=dict(os.environ,DBX_CONTAINER_MANAGER='podman'))
    if result.returncode: raise RuntimeError(result.stdout.decode(errors='replace')[-8192:])
    return result.stdout.decode(errors='replace')


def port_observations(spec):
    ports=list(spec.get('documented_ports',[]))
    file=data_root()/'containers/registry.json'
    if spec.get('container') and file.exists():
        try:
            info=json.loads(file.read_text()).get(spec['key'],{})
            for repair in info.get('runtime_repairs',[]):
                if 'port' in str(repair.get('setting','')).lower():ports.append(repair.get('value'))
        except (OSError,ValueError,AttributeError):pass
    notes=[]
    if not shutil.which('ss'):return notes
    for port in sorted({value for value in ports if isinstance(value,int) and 1<=value<=65535}):
        try:
            output=checked(['ss','-ltn','sport = :'+str(port)],5)
            occupied=len(output.strip().splitlines())>1
            notes.append('Configured port '+str(port)+(' is already listening. It may be the application’s own reusable service; no conflict is assumed.' if occupied else ' has no listener at this check.'))
        except (OSError,RuntimeError,subprocess.SubprocessError):notes.append('Configured port could not be inspected.')
    return notes


def preflight(spec, argv):
    environment=dict(os.environ)
    cwd=spec.get('cwd') or None
    if spec['format']=='appimage':
        environment['APPIMAGELAUNCHER_DISABLE']='1'
        manifest=json.loads(Path(spec['manifest']).read_text())
        if manifest.get('fallback'):
            environment.update(APPDIR=manifest['fallback'],APPIMAGE=manifest['target'])
            cwd=cwd or manifest['fallback']
    container=spec.get('container')
    if container:
        try:
            require_backend_tools('podman', 'distrobox')
        except RuntimeError as error:
            return failure('container', str(error)), None
        try:
            result=subprocess.run(['podman','container','exists',container],capture_output=True,timeout=15)
            if result.returncode:
                return failure('container','The '+container+' container is missing or cannot be accessed.'),None
            checked(['distrobox','enter','--name',container,'--no-tty','--','true'],120)
        except (OSError,RuntimeError,subprocess.TimeoutExpired) as error:
            return failure('container','The '+container+' container could not start.',technical=str(error)),None
    probe=Path(__file__).with_name('runtime_probe.py')
    request=dict(argv=argv,cwd=cwd,required_env=spec.get('required_env',[]),format=spec['format'],package=spec.get('package'))
    if container:
        try:
            text=checked(['distrobox','enter','--name',container,'--no-tty','--','python3','-c',probe.read_text(),json.dumps(request)],30)
            result=json.loads(text.splitlines()[-1])
        except (OSError,RuntimeError,ValueError,subprocess.TimeoutExpired):
            result=dict(notes=['Static checks unavailable; application output will be monitored.'])
        if result.get('category'): return result,None
        prefix=['distrobox','enter','--name',container,'--no-tty','--']
        if cwd: prefix += ['env','--chdir='+cwd]
        return None,(prefix+argv,None,dict(environment,DBX_CONTAINER_MANAGER='podman'),result.get('notes',[])+port_observations(spec))
    # Flatpak exports invoke flatpak itself; check runtime errors from flatpak output.
    import runtime_probe
    result=runtime_probe.inspect_runtime(request)
    if result.get('category'): return result,None
    return None,(argv,cwd,environment,result.get('notes',[])+port_observations(spec))


def new_attempt(spec):
    directory=state_root()/'launches'/hashlib.sha256(spec['key'].encode()).hexdigest()[:20]
    directory.mkdir(parents=True,exist_ok=True,mode=0o700)
    now=datetime.datetime.now(datetime.timezone.utc).isoformat()
    attempt=dict(id=uuid.uuid4().hex,key=spec['key'],name=spec['name'],format=spec['format'],container=spec.get('container'),started=now,status='checking',error=None,exit_code=None)
    path=directory/(attempt['id']+'.json'); attempt['log']=str(path.with_suffix('.log'));attempt['file']=str(path)
    previous=history(spec['key'])
    for item in previous[HISTORY-1:]:
        old=Path(item['file']);old.with_suffix('.log').unlink(missing_ok=True);old.unlink(missing_ok=True)
    atomic_json(path,attempt)
    return attempt


def error_text(spec,error):
    tips={'dependency':'Review the missing library. A known official-repository repair may be available in Application Diagnostics.',
          'port':'Use Application Diagnostics to inspect the port owner. Do not stop other processes without checking them.',
          'container':'Check rootless Podman and the named container. Retry startup or review its logs.',
          'launcher':'Repair the managed launcher from Application Diagnostics.',
          'executable':'Check whether the application is still installed; repair its launcher or reinstall it.',
          'permission':'Check executable permissions or reinstall the package.',
          'architecture':'Install a package built for this computer’s architecture.',
          'environment':'Review the required environment setting for this application.',
          'crash':'View Logs for startup output. The exact cause may require application-specific troubleshooting.'}
    return spec['name']+' — '+error['category']+'\n'+error['detail']+'\n'+tips.get(error['category'],'View Logs for more information.')


def deliver_error(spec,attempt):
    text=error_text(spec,attempt['error'])
    delivered=False
    if shutil.which('notify-send'):
        try:
            result=subprocess.run(['notify-send','--print-id','--app-name=AppInstall','--urgency=critical','AppInstall launch failed',text],capture_output=True,timeout=5)
            delivered=result.returncode==0
            if result.stdout and result.stdout.strip().isdigit():attempt['notification_id']=int(result.stdout.strip())
        except (OSError,subprocess.TimeoutExpired): pass
    ui=Path(__file__).with_name('diagnostics_ui.py')
    import importlib.util
    if ui.exists() and (importlib.util.find_spec('PySide6') or importlib.util.find_spec('PyQt6')):
        try:
            subprocess.Popen([sys.executable,str(ui),'--error',attempt['file']],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
            delivered=True
        except OSError: pass
    if not delivered:
        for tool,args in [('kdialog',['--error']),('zenity',['--error','--text'])]:
            if shutil.which(tool):
                try: subprocess.Popen([tool,*args,text]);delivered=True;break
                except OSError: pass
    if not delivered:print(text+'\nLog: '+attempt['log'],file=sys.stderr)
    return delivered


def flatpak_exec_argv(value, appid):
    """Validate a native Flatpak Exec line and return its exact argv."""
    from package_meta import APPID_PATTERN
    argv = shlex.split(decode_value(value))
    if not argv or Path(argv[0]).name != 'flatpak':
        raise ValueError('The Flatpak launcher does not use the flatpak binary.')
    known = shutil.which('flatpak')
    if not known:
        raise ValueError('The flatpak binary is unavailable; launch it from the terminal instead.')
    actual = argv[0] if Path(argv[0]).is_absolute() else (shutil.which(argv[0]) or argv[0])
    if Path(actual).resolve() != Path(known).resolve():
        raise ValueError('The Flatpak launcher uses an unexpected binary.')
    if len(argv) < 2 or argv[1] != 'run':
        raise ValueError('The Flatpak launcher does not use flatpak run.')
    if not APPID_PATTERN.fullmatch(appid):
        raise ValueError('Invalid Flatpak application ID.')
    index = 2
    value_options = ('--branch', '--arch', '--command', '--installation')
    while index < len(argv):
        token = argv[index]
        if token in value_options:
            index += 2
            continue
        if token.startswith('-'):
            index += 1
            continue
        break
    if index >= len(argv) or argv[index] != appid:
        raise ValueError('The Flatpak launcher does not match its application ID.')
    return argv


def monitor(spec, files=(), action=None, notify=True, startup=STARTUP_SECONDS):
    attempt=new_attempt(spec); log=SafeLog(attempt['log'])
    start=time.monotonic()
    def record():
        if Path(attempt['file']).exists():atomic_json(attempt['file'],attempt)
    def fail(error,technical=''):
        cleaned={key:redact(value,log.secrets) if isinstance(value,str) else value for key,value in error.items()}
        attempt.update(status='failed',error=cleaned,technical=redact(technical,log.secrets)[-8192:])
        log.add(error_text(spec,cleaned));log.flush();record()
        if notify:
            attempt['notification_requested']=deliver_error(spec,attempt);record()
        return attempt
    try:
        if spec.get('launch_error'):return fail(spec['launch_error'])
        if not Path(spec['desktop']).is_file() and relocated_desktop_launcher(spec) is None:
            return fail(failure('launcher','The managed desktop entry is missing.'))
        if spec.get('native_flatpak'):
            section = 'Desktop Action '+action if action else 'Desktop Entry'
            value = desktop_values(Path(spec['desktop']).read_text(), section).get('Exec')
            native_argv = flatpak_exec_argv(value, spec.get('appid', ''))
            value = ' '.join(desktop_quote(token, fields=True) for token in native_argv)
        else:
            value=spec.get('actions',{}).get(action) if action else spec['command']
        if value is None: raise ValueError('The requested desktop action does not exist.')
        argv=expand_exec(value,files,spec,action)
        # Container records retain the Distrobox-exported command. The wrapper
        # supplies that same backend itself after verifying container startup.
        if spec.get('container'):
            marker=argv.index('--') if '--' in argv else -1
            if Path(argv[0]).name not in ('distrobox-enter','distrobox') or marker<0:
                return fail(failure('launcher','The container launcher does not contain a valid Distrobox command.'))
            argv=argv[marker+1:]
        log.secrets=private_values(argv)
        error,prepared=preflight(spec,argv)
        if error: return fail(error,error.get('technical',''))
        command,cwd,environment,notes=prepared
        attempt['checks']=[redact(note,log.secrets) for note in notes]
        for note in attempt['checks']:log.add(note)
        log.add('Runtime checks completed. Starting the application; window availability is not inferred.')
        terminal=spec.get('terminal',False)
        process=subprocess.Popen(command,cwd=cwd,env=environment,stdout=None if terminal else subprocess.PIPE,stderr=subprocess.PIPE if terminal else subprocess.STDOUT,stdin=None if terminal else subprocess.DEVNULL)
        start=time.monotonic()
        attempt.update(status='starting',pid=process.pid);record()
        lines=queue.Queue(maxsize=256)
        def reader():
            truncated=False
            stream=process.stderr if terminal else process.stdout
            for raw in iter(lambda:stream.readline(MAX_OUTPUT_LINE+1),b''):
                if len(raw)>MAX_OUTPUT_LINE or truncated:
                    truncated=not raw.endswith(b'\n')
                    if not truncated:
                        try: lines.put_nowait('[Long output line omitted for privacy]')
                        except queue.Full: pass
                    continue
                try: lines.put_nowait(raw.decode(errors='replace').rstrip())
                except queue.Full: pass
            stream.close()
        thread=threading.Thread(target=reader,daemon=True);thread.start()
        evidence='';reported=False;exit_seen=None
        while True:
            try:
                line=lines.get(timeout=.1);safe=redact(line,log.secrets);log.add(safe)
                if time.monotonic()-start <= startup:
                    evidence=(evidence+'\n'+safe)[-LOG_BYTES:]
            except queue.Empty: pass
            code=process.poll()
            elapsed=time.monotonic()-start
            if code is not None and exit_seen is None: exit_seen=time.monotonic()
            if code is not None and ((not thread.is_alive() and lines.empty()) or time.monotonic()-exit_seen>1.5):
                attempt['exit_code']=code
                error=classify(evidence,code if elapsed<=startup else None)
                if error: return fail(error,'Exit status: '+str(code)+'\n'+evidence)
                attempt['status']='detached_or_exited_unverified' if code==0 else 'exited_after_startup_unverified'
                log.flush();record();return attempt
            if elapsed>startup and not reported:
                attempt['status']='running_unverified';log.flush();record();reported=True
    except PermissionError as error:
        return fail(failure('permission','A file or executable could not be accessed.'),str(error))
    except (OSError,ValueError,KeyError,TypeError,ImportError,configparser.Error,subprocess.SubprocessError) as error:
        return fail(failure('launcher','The application launcher could not be started.'),str(error))


def history(key):
    directory=state_root()/'launches'/hashlib.sha256(key.encode()).hexdigest()[:20]
    attempts=[]
    for path in directory.glob('*.json'):
        try:attempts.append(json.loads(path.read_text()))
        except (OSError,ValueError):continue
    return sorted(attempts,key=lambda item:item.get('started',''),reverse=True)


def latest(key):
    attempts=history(key)
    return attempts[0] if attempts else None


def wrap_appimage(path, manifest):
    info=json.loads(Path(manifest).read_text())
    ident=Path(manifest).stem
    target=str(Path(info.get('fallback',''))/'AppRun') if info.get('fallback') else info['target']
    if info.get('desktop_exec'):
        tokens=shlex.split(decode_value(info['desktop_exec']))
        index=0
        if tokens and Path(tokens[0]).name=='env':
            index=1
            while index<len(tokens):
                token=tokens[index]
                if token=='--':index+=1;break
                if token in ('-u','-C','--unset','--chdir'):index+=2;continue
                if token.startswith('-') or re.match(r'^[A-Za-z_][A-Za-z0-9_]*=',token):index+=1;continue
                break
        if index>=len(tokens):raise ValueError('The AppImage desktop command has no executable.')
        tokens[index]=target
        command=' '.join(desktop_quote(token,fields=(position!=index)) for position,token in enumerate(tokens))
    else:
        tokens=info.get('desktop_args',info['args']+['%U'])
        command=desktop_quote(target)+' '+ ' '.join(desktop_quote(token,fields=True) for token in tokens)
    return wrap_desktop('appimage:'+ident,path,'appimage',manifest=str(manifest),
                        command_override=command,cwd_override=info.get('working_directory',''),
                        runtime=dict(target=str(info.get('target','')),
                                     generation=str(info.get('generation','')),
                                     appdir=str(info.get('fallback','')),
                                     working_directory=info.get('working_directory','')))



def migrate_standalone_launchers():
    """Move legacy monitored launchers to standalone launchers.

    Only entries whose bytes still match our recorded hash are rewritten;
    user-customized entries are reported and left untouched.
    """
    # A fresh package install must not create container state just to lock a
    # no-op. Recheck any migration candidates under the normal operation lock.
    root = data_root()
    if (not any(os.path.lexists(root / name) for name in ('containers', 'launchers.json'))
            and next(_marked_standalone_entries(), None) is None):
        return dict(migrated=[], skipped=[])
    try:
        with container_operation_lock():
            return _migrate_standalone_launchers()
    except BlockingIOError:
        return dict(migrated=[], skipped=['another AppInstall container operation is active'])


def _migrate_standalone_launchers():
    migrated, skipped = [], []
    if not registry():
        recover_registry_from_backups()
    for key, spec in list(registry().items()):
        try:
            if not isinstance(spec, dict) or 'original_text' not in spec:
                continue
            if spec.get('native_flatpak') or spec.get('export_transaction'):
                continue
            path = Path(spec.get('desktop', ''))
            if not path.is_file() or path.is_symlink():
                continue
            name = spec.get('name', key)
            if hashlib.sha256(path.read_bytes()).hexdigest() != spec.get('desktop_hash'):
                skipped.append(name)
                continue
            current = desktop_values(path.read_text())
            original = desktop_values(spec['original_text'])
            for field in ('Name', 'Icon', 'Comment', 'Categories',
                          'TryExec', 'StartupWMClass'):
                if current.get(field) != original.get(field):
                    skipped.append(name)
                    break
            else:
                script = spec.get('standalone_launcher', '')
                expected = standalone_launcher_path(spec)
                if (script and Path(script).is_file() and str(script) == str(expected)
                        and str(script) in current.get('Exec', '')):
                    continue
                rewrite_launcher(spec)
                migrated.append(name)
        except (OSError, ValueError, RuntimeError, AttributeError, TypeError,
                configparser.Error):
            skipped.append(spec.get('name', key) if isinstance(spec, dict) else key)
    return dict(migrated=migrated, skipped=skipped)


def migrate_export_launchers():
    from container_backend import Engine
    migrated, skipped = [], []
    if not (data_root()/'containers/registry.json').is_file():
        return dict(migrated=migrated, skipped=skipped)
    try:
        engine = Engine()
    except BlockingIOError:
        return dict(migrated=[],
                    skipped=['another AppInstall container operation is active'])
    except (OSError, RuntimeError, ValueError) as error:
        return dict(migrated=[], skipped=[str(error)])
    try:
        legacy = str(data_root()/'launchers') + '/'
        for key, record in list(engine.registry.items()):
            if not isinstance(record, dict) or not isinstance(record.get('desktop'), str):
                continue
            try:
                path, _, _, _, _ = engine._export_plan(
                    record, record['desktop'], '[Desktop Entry]\nExec=/placeholder\n')
                if not any(entry.get('path') == str(path) for entry in record.get('exports', [])
                           if isinstance(entry, dict)):
                    continue
                if legacy.encode() not in read_export_file(path):
                    continue
                engine._export(record, record['desktop'])
                migrated.append(key)
            except (OSError, RuntimeError, ValueError, TypeError, KeyError, configparser.Error) as error:
                skipped.append(f'{key}: {error}')
                if engine._export_journal.exists():
                    break
    finally:
        engine.close()
    return dict(migrated=migrated, skipped=skipped)


def synchronize():
    """Adopt only launchers backed by existing AppInstall ownership evidence."""
    errors=[]
    migration = migrate_standalone_launchers()
    errors.extend('Skipped customized launcher: '+name for name in migration['skipped'])
    container_file=data_root()/'containers/registry.json'
    if container_file.exists():
        lock=None
        try:
            lock=container_operation_lock()
            records=json.loads(read_export_file(container_file))
            changed = False
            for key,info in records.items():
                for entry in info.get('exports',[]):
                    path=Path(entry['path'])
                    try:
                        content=read_export_file(path)
                        if hashlib.sha256(content).hexdigest()!=entry['sha256']:continue
                        if desktop_values(content.decode()).get('X-AppInstall-ExportTransaction'):
                            continue
                        spec=wrap_desktop(key,path,info['kind'],container=info['container'],source_desktop=info.get('desktop',''),package=info['name'])
                        changed |= entry['sha256'] != spec['desktop_hash']
                        entry['sha256']=spec['desktop_hash']
                    except Exception as error:errors.append(str(error))
            if changed:
                atomic_json(container_file,records)
        except BlockingIOError:
            errors.append('Container launchers were not migrated because another package operation is active. Close it and run the user installer again.')
        finally:
            if lock:
                lock.close()
    apps=data_root().parent/'applications'
    for path in apps.glob('*.desktop'):
        try:
            meta=desktop_values(path.read_text())
            if meta.get('X-AppInstall-Manifest'):
                manifest = Path(meta['X-AppInstall-Manifest'])
                if not manifest.is_file():
                    # A legacy desktop entry may outlive its manifest.
                    # Ownership/recovery is uncertain: never delete it here.
                    errors.append(
                        'Skipped stale AppInstall launcher '+str(path)+
                        ': missing manifest '+str(manifest)+
                        '. No files were removed; review it in My Applications.'
                    )
                    continue
                wrap_appimage(path,manifest)
        except (OSError,ValueError,KeyError,configparser.Error) as error:errors.append(str(error))
    return errors


def restore_launchers(preserve_records=False, *, container_guard=None):
    """Explicit rollback: restore only files still matching our managed hash."""
    restored=[];skipped=[]
    container_file=data_root()/'containers/registry.json'
    lock=None
    try:
        if container_guard is None:
            lock=container_operation_lock()
    except BlockingIOError:
        return dict(restored=restored,
                    skipped_modified=['another AppInstall container operation is active'])
    try:
        if not registry():
            recover_registry_from_backups()
        containers=json.loads(read_export_file(container_file)) if container_file.exists() else {}
        changed_container_exports = False
        candidates = []
        for key,spec in registry().items():
            if not isinstance(spec, dict) or 'original_text' not in spec:
                skipped.append(spec.get('name', key) if isinstance(spec, dict) else key)
                continue
            path=Path(spec.get('desktop',''))
            if preserve_records and not path.exists():
                path = relocated_desktop_launcher(spec) or path
            if (spec.get('native_flatpak') or spec.get('export_transaction')
                    or not path.is_file() or path.is_symlink()):
                continue
            if path.exists() and hashlib.sha256(path.read_bytes()).hexdigest()!=spec.get('desktop_hash'):
                # An already-detached launcher is the desired end state; a
                # retry after a failed package removal must not deadlock.
                try:
                    if desktop_values(path.read_text()).get('Exec','')==spec.get('command',''):
                        continue
                except (OSError, UnicodeError, configparser.Error):
                    pass
                skipped.append(spec['name']);continue
            if preserve_records and spec.get('format') == 'appimage' and _managed_generation(spec):
                launcher = standalone_launcher_path(spec)
                if (str(launcher) != spec.get('standalone_launcher')
                        or not launcher.is_file() or launcher.is_symlink()
                        or not os.access(launcher, os.X_OK)
                        or launcher.resolve().is_relative_to(data_root().resolve())):
                    skipped.append('Repair missing or unsafe AppImage wrapper: '+spec['name'])
                else:
                    candidates.append((key, spec, path, True))
                continue
            candidates.append((key, spec, path, False))
        if preserve_records and skipped:
            return dict(restored=[], skipped_modified=skipped)
        for key, spec, path, independent in candidates:
            if independent:
                restored.append(spec['name'])
                continue
            text = spec['original_text']
            if preserve_records and spec['format'] == 'appimage':
                text = re.sub(r'^Exec=.*$', lambda _: 'Exec='+spec['command'], text,
                              flags=re.MULTILINE)
                cwd = spec.get('cwd', '')
                if cwd and not any(char in cwd for char in '\r\n'):
                    text = text.replace('[Desktop Entry]\n',
                                        '[Desktop Entry]\nPath='+cwd.replace('\\', '\\\\')+'\n', 1)
                # Extracted AppImages need the environment their runner sets.
                manifest = Path(spec.get('manifest', ''))
                if manifest.is_file():
                    try:
                        details = json.loads(manifest.read_text())
                        root = details.get('fallback', '')
                        if root and (Path(root)/'AppRun').is_file():
                            env = ('Env=APPIMAGELAUNCHER_DISABLE=1\n'
                                   'Env=APPDIR='+root+'\n'
                                   'Env=APPIMAGE='+str(details.get('target',''))+'\n'
                                   'Path='+root+'\n')
                            if 'Env=APPDIR=' not in text:
                                text = text.replace('[Desktop Entry]\n',
                                                    '[Desktop Entry]\n'+env, 1)
                    except (OSError, ValueError):
                        pass
            if preserve_records and spec['format'] == 'flatpak':
                appid = spec.get('appid', '')
                from package_meta import APPID_PATTERN
                export = data_root().parent/'flatpak/exports/share/applications'/path.name
                if (APPID_PATTERN.fullmatch(appid) and path.name == appid+'.desktop'
                        and export.is_file()):
                    temp = path.with_name('.'+path.name+'.'+uuid.uuid4().hex+'.tmp')
                    temp.symlink_to(export)
                    temp.replace(path)
                    restored.append(spec['name'])
                    continue
            path.parent.mkdir(parents=True,exist_ok=True)
            temp=path.with_name('.'+path.name+'.'+uuid.uuid4().hex+'.tmp')
            temp.write_text(text);temp.replace(path)
            for record in containers.values():
                if not isinstance(record, dict):
                    continue
                for entry in record.get('exports',[]):
                    if isinstance(entry, dict) and entry.get('path')==str(path):
                        entry['sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
                        changed_container_exports = True
            if preserve_records:
                # Keep the record stable across retries and package removal.
                spec['desktop_hash']=hashlib.sha256(path.read_bytes()).hexdigest()
                update_registry(key,spec)
            else:
                update_registry(key,None)
            restored.append(spec['name'])
        if changed_container_exports:
            atomic_json(container_file, containers)
    finally:
        if lock:lock.close()
    return dict(restored=restored,skipped_modified=skipped)


def native_flatpak_export(appid):
    """Find Flatpak's maintained desktop entry for a validated application ID."""
    from package_meta import APPID_PATTERN
    if not APPID_PATTERN.fullmatch(appid):
        return None
    name = appid+'.desktop'
    for root in (data_root().parent/'flatpak',
                 Path('/var/lib/flatpak')):
        entry = root/'exports/share/applications'/name
        if not entry.is_file():
            continue
        try:
            resolved = entry.resolve(strict=True)
        except OSError:
            continue
        # Flatpak legitimately exports desktop files as symlinks into its app
        # directory. Accept them only when they stay inside that installation.
        if resolved.is_file() and resolved.is_relative_to(root.resolve()):
            return entry
    return None


def migrate_flatpak_launchers(appid=None):
    """Replace AppInstall-wrapped Flatpak launchers with live native exports.

    Only a launcher that is byte-identical to the recorded AppInstall wrapper is
    migrated. User-edited or relocated launchers are always skipped so their
    changes are never overwritten.
    """
    migrated, skipped = [], []
    for key, spec in list(registry().items()):
        if not isinstance(spec, dict) or spec.get('format') != 'flatpak':
            continue
        if spec.get('native_flatpak'):
            continue
        current_appid = spec.get('appid', '')
        if not current_appid or (appid and current_appid != appid):
            continue
        path = Path(spec.get('desktop', ''))
        export = native_flatpak_export(current_appid)
        if (not export or path.name != current_appid+'.desktop' or not path.is_file()
                or path.is_symlink()):
            skipped.append(spec.get('name', key))
            continue
        if hashlib.sha256(path.read_bytes()).hexdigest() != spec.get('desktop_hash'):
            skipped.append(spec.get('name', key))
            continue
        validated = export.read_bytes()
        text = validated.decode('utf-8')
        meta = desktop_values(text)
        try:
            flatpak_exec_argv(meta.get('Exec', ''), current_appid)
        except ValueError:
            skipped.append(spec.get('name', key))
            continue
        temp = path.with_name('.'+path.name+'.'+uuid.uuid4().hex+'.tmp')
        temp.symlink_to(export)
        temp.replace(path)
        spec.update(native_flatpak=True, command=meta['Exec'], original_text=text,
                    desktop_hash=hashlib.sha256(validated).hexdigest())
        update_registry(key, spec)
        migrated.append(spec.get('name', key))
    return dict(migrated=migrated, skipped=skipped)


def adopt_flatpak(appid):
    from package_meta import APPID_PATTERN
    if not APPID_PATTERN.fullmatch(appid):
        raise ValueError('Invalid Flatpak application ID.')
    apps=data_root().parent/'applications'
    path=apps/(appid+'.desktop')
    if not path.exists(): return
    key = 'flatpak:'+appid
    meta=desktop_values(path.read_text())
    export = native_flatpak_export(appid)
    if meta.get('X-AppInstall-LaunchID'):
        spec = registry().get(key)
        if (not spec or path.is_symlink() or export is None or
                hashlib.sha256(path.read_bytes()).hexdigest() != spec.get('desktop_hash')):
            return
        meta = desktop_values(export.read_text())
    flatpak_exec_argv(meta.get('Exec', ''), appid)
    if export is not None:
        temporary = path.with_name('.'+path.name+'.'+uuid.uuid4().hex+'.tmp')
        temporary.symlink_to(export)
        temporary.replace(path)
    wrap_desktop(key,path,'flatpak',appid=appid,native_flatpak=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--restore-launchers',action='store_true');parser.add_argument('--forget');parser.add_argument('--launch');parser.add_argument('--action');parser.add_argument('--adopt-flatpak')
    parser.add_argument('--detach-launchers', action='store_true')
    parser.add_argument('--migrate-flatpak', action='store_true')
    parser.add_argument('--migrate-standalone', action='store_true')
    parser.add_argument('files',nargs='*');args=parser.parse_args()
    if args.migrate_standalone:
        result = migrate_standalone_launchers()
        print(json.dumps(result, indent=2))
    elif args.migrate_flatpak:
        result = migrate_flatpak_launchers()
        for name in result['migrated']:
            print('Migrated Flatpak launcher: '+name)
    elif args.detach_launchers:
        result = restore_launchers(preserve_records=True)
        if result['skipped_modified']:
            raise SystemExit('Some managed launchers were edited; review them before uninstalling.')
    elif args.restore_launchers:
        if not sys.stdin.isatty() or input('Restore AppInstall-managed launchers to their original commands? [y/N] ').lower()!='y':raise SystemExit('No launchers were changed.')
        print(json.dumps(restore_launchers(),indent=2))
    elif args.forget:update_registry(args.forget,None)
    elif args.adopt_flatpak: adopt_flatpak(args.adopt_flatpak)
    else:
        try:
            records=registry();spec=records.get(args.launch)
        except (OSError,ValueError):
            spec=None
        if spec is None:
            spec=dict(key=args.launch or 'unknown',name='Application',format='unknown',desktop='',command='',launch_error=failure('launcher','The launcher registry entry is missing or unreadable. Restore or reinstall this managed launcher.'))
        monitor(spec,args.files,args.action)
