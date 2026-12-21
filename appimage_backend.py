#!/usr/bin/env python3
"""Transactional AppImage integration and menu launch support."""
import configparser
import errno
import json
import os
import re
import struct
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import uuid
sys.path.insert(0,str(Path(__file__).resolve().parent))


def _launcher_interpreter():
    """Interpreter written into a generated desktop entry (E-F17).

    Pinning an absolute venv/temporary interpreter path into the Exec line
    breaks the launcher once that environment disappears. When the current
    interpreter is inside a virtualenv, prefer a durable system ``python3``;
    otherwise keep the current executable (the tested, stable case). Uses plain
    path checks (not shutil.which) so it stays independent of PATH lookups.
    """
    in_venv = sys.prefix != getattr(sys, 'base_prefix', sys.prefix)
    if in_venv:
        for candidate in ('/usr/bin/python3', '/usr/local/bin/python3', '/bin/python3'):
            path = Path(candidate)
            if path.is_file():
                return str(path)
    return sys.executable


class PreviewUnavailable(RuntimeError):
    """The image cannot be inspected without executing it; refused passively."""


def desktop(path):
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    parser.optionxform = str
    parser.read(path)
    return dict(parser['Desktop Entry'])


def safe_desktop(path):
    """Return Desktop Entry values, or None for unusable untrusted metadata."""
    try:
        parser = configparser.ConfigParser(interpolation=None, strict=False)
        parser.optionxform = str
        parser.read(path)
        return dict(parser['Desktop Entry'])
    except (configparser.Error, KeyError, OSError, UnicodeError):
        return None


def quote(value):
    # Desktop Exec needs two escaping layers; reuse the monitored helper's
    # tested implementation instead of hand-rolling a divergent variant.
    from launch_monitor import desktop_quote
    return desktop_quote(value)


def arguments(value):
    # Desktop Exec is never passed to a shell. Keep app options and file/URL fields.
    tokens = shlex.split(value)[1:]
    return [token for token in tokens if token not in ('%f', '%F', '%u', '%U', '%i', '%c', '%k')]


def app_name(value):
    return re.sub(r'\s*\(v?\d+(?:\.\d+)+(?:[^)]*)\)\s*$', '', value).strip()


def desktop_text(value):
    """One trusted desktop-entry line from potentially untrusted AppImage metadata.

    ConfigParser permits indented multiline values; copying those into a new
    desktop file can otherwise inject arbitrary keys such as Exec or Actions.
    """
    return ''.join(' ' if ord(char) < 32 or ord(char) == 127 else char
                   for char in str(value))


def safe_desktop_files(root):
    """Select metadata within the unpacked AppDir; ignore escaping symlinks."""
    base = root.resolve()
    def validated(candidates):
        result = []
        for entry in candidates:
            try:
                resolved = entry.resolve(strict=True)
                if resolved.is_relative_to(base) and resolved.is_file():
                    result.append(entry)
            except (OSError, RuntimeError):
                continue
        return result

    # A malicious top-level symlink must not prevent fallback to legitimate
    # metadata stored deeper in the image.
    return (validated(sorted(root.glob('*.desktop'))) or
            validated(sorted(root.rglob('*.desktop'))))


def categories(value):
    main = {'AudioVideo', 'Audio', 'Video', 'Development', 'Education', 'Game',
            'Graphics', 'Network', 'Office', 'Science', 'Settings', 'System', 'Utility'}
    items = [item for item in value.split(';') if re.fullmatch(r'[A-Za-z][A-Za-z0-9-]*', item)]
    # Entertainment is not a freedesktop menu category; use the media category.
    items = ['AudioVideo' if item == 'Entertainment' else item for item in items]
    if not any(item in main for item in items):
        items.insert(0, 'Utility')
    return ';'.join(dict.fromkeys(items)) + ';'


def run(manifest, files):
    info = json.loads(Path(manifest).read_text())
    env = dict(os.environ, APPIMAGELAUNCHER_DISABLE='1')
    target = info['target']
    argv = [target] + info['args'] + files
    if info.get('fallback'):
        root = info['fallback']
        env.update(APPDIR=root, APPIMAGE=target)
        argv[0] = str(Path(root)/'AppRun')
        os.chdir(root)
    os.execvpe(argv[0], argv, env)


def squashfs_offset(path, limit=32 << 20):
    """Find a valid SquashFS header without executing the AppImage runtime.

    The ELF runtime can contain unrelated 'hsqs' or 'sqsh' byte sequences
    before the actual embedded filesystem. Validate the complete superblock
    instead of returning the first magic-byte match.
    """
    header_size = 96

    def valid(header, remaining):
        if len(header) < header_size:
            return False
        if header[:4] == b'hsqs':
            endian = '<'
        elif header[:4] == b'sqsh':
            endian = '>'
        else:
            return False
        inodes = struct.unpack_from(endian + 'I', header, 4)[0]
        block_size = struct.unpack_from(endian + 'I', header, 12)[0]
        compression = struct.unpack_from(endian + 'H', header, 20)[0]
        block_log = struct.unpack_from(endian + 'H', header, 22)[0]
        major, minor = struct.unpack_from(endian + 'HH', header, 28)
        bytes_used = struct.unpack_from(endian + 'Q', header, 40)[0]
        inode_table = struct.unpack_from(endian + 'Q', header, 64)[0]
        directory_table = struct.unpack_from(endian + 'Q', header, 72)[0]
        return (
            inodes > 0 and major == 4 and minor == 0 and
            1 <= compression <= 6 and
            4096 <= block_size <= 1048576 and
            block_size & (block_size - 1) == 0 and
            block_log == block_size.bit_length() - 1 and
            header_size <= bytes_used <= remaining and
            header_size <= inode_table <= bytes_used and
            header_size <= directory_table <= bytes_used
        )

    with open(path, 'rb') as file:
        size = os.fstat(file.fileno()).st_size
        scanned = 0
        overlap = b''
        while scanned < min(limit, size):
            chunk = file.read(min(65536, limit - scanned))
            if not chunk:
                break
            data = overlap + chunk
            base = scanned - len(overlap)
            for magic in (b'hsqs', b'sqsh'):
                start = 0
                while (index := data.find(magic, start)) != -1:
                    offset = base + index
                    if (offset + header_size <= size and
                            valid(data[index:index + header_size], size - offset)):
                        return offset
                    start = index + 1
            # Retain superblock candidates that cross chunk boundaries.
            overlap = data[-(header_size - 1):]
            scanned += len(chunk)
    return None


def preview_contents(executable, scratch):
    """Passive only: unpack via unsquashfs without running any code from the image.

    Raises PreviewUnavailable when the image cannot be inspected without
    executing its embedded runtime; callers decide how to proceed."""
    if not shutil.which('unsquashfs'):
        raise PreviewUnavailable('unsquashfs is not installed; the image can be reviewed passively only with squashfs-tools.')
    offset = squashfs_offset(executable)
    if offset is None:
        raise PreviewUnavailable('No squashfs payload was found in this AppImage.')
    root = scratch/'squashfs-root'
    result = subprocess.run(
        ['unsquashfs', '-no-progress', '-no-xattrs', '-d', str(root), '-o', str(offset), str(executable)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180)
    if result.returncode or not root.is_dir():
        raise RuntimeError('Passive AppImage preview failed: '+result.stdout.decode(errors='replace')[-1500:])
    return root


def _sync_dir(path):
    """Best-effort directory fsync after a publish replace (M4 durability)."""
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


def publish_themed_icon(source, target):
    """Publish an optional shared icon after commit, without clobbering."""
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=target.parent, prefix='.appinstall-icon-') as staged:
            with source.open('rb') as handle:
                shutil.copyfileobj(handle, staged)
            staged.flush()
            os.fchmod(staged.fileno(), 0o644)
            os.link(staged.name, target)
    except FileExistsError:
        pass
    except OSError as error:
        print(f'Shared icon not installed: {error}', file=sys.stderr)


def extracted_size(executable, offset):
    """Conservative uncompressed size from unsquashfs metadata, or None.

    The squashfs superblock does not record a total uncompressed size, so the
    metadata listing is summed. This never executes code from the image.
    """
    try:
        result = subprocess.run(
            ['unsquashfs', '-no-progress', '-ll', '-o', str(offset), str(executable)],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode:
        return None
    total = 0
    for line in result.stdout.decode(errors='replace').splitlines():
        parts = line.split()
        if len(parts) < 3 or not parts[0] or parts[0][0] == 'd':
            continue
        try:
            total += int(parts[2])
        except (ValueError, IndexError):
            continue
    return total or None


def install(source, destination, fallback=False):
    from launch_monitor import appimage_operation_lock
    with appimage_operation_lock():
        return _install(source, destination, fallback)


def _install(source, destination, fallback=False):
    source, destination = Path(source), Path(destination)
    data = Path(os.environ.get('XDG_DATA_HOME', Path.home()/'.local/share'))
    apps = data/'applications'
    state = data/'appinstall'
    destination.mkdir(parents=True, exist_ok=True)
    apps.mkdir(parents=True, exist_ok=True)
    state.mkdir(parents=True, exist_ok=True)
    # The image is stored and its contents are extracted during installation.
    # Checking only the compressed size cannot detect a highly compressible
    # (or malicious) image that expands far beyond the free space.
    required = source.stat().st_size
    offset = squashfs_offset(source)
    estimate = (extracted_size(source, offset)
                if offset is not None and shutil.which('unsquashfs') else None)
    if estimate is not None:
        required += estimate + (16 << 20)  # extracted tree, stored image, metadata
    free = shutil.disk_usage(destination).free
    if required > free:
        raise OSError(errno.ENOSPC,
                      f'Not enough free space: need about {required} bytes, {free} available',
                      str(destination))
    # Stage one copy on the destination filesystem, not a second full copy in /tmp.
    generation = Path(tempfile.mkdtemp(prefix='.appinstall-', dir=destination))
    ident = uuid.uuid4().hex
    entry = apps/f'appinstall-{ident}.desktop'
    manifest = state/f'{ident}.json'
    try:
        target = generation/source.name
        shutil.copyfile(source, target)
        target.chmod(0o755)
        scratch = generation/'.preview'
        scratch.mkdir()
        if fallback and not shutil.which('unsquashfs'):
            raise RuntimeError('Extracted launches require unsquashfs (squashfs-tools).')
        try:
            root = preview_contents(target, scratch)
        except (RuntimeError, subprocess.TimeoutExpired) as limitation:
            root = None
            print('Detailed preview unavailable: '+str(limitation), file=sys.stderr)
        entries = safe_desktop_files(root) if root else []
        original = next((p for p in entries
                     if (values := safe_desktop(p)) is not None and
                     values.get('Type') == 'Application'), None)
        meta = safe_desktop(original) if original else {}
        name = app_name(desktop_text(meta.get('Name', source.stem)))
        icon = 'package-x-generic'
        iconname = meta.get('Icon', '')
        if root is None:
            candidates = []
        elif iconname:
            candidates = [root/'.DirIcon'] + list(root.rglob(Path(iconname).name + '.*'))
        else:
            candidates = [root/'.DirIcon']
        themed_icon = None
        for candidate in candidates:
            try:
                resolved = candidate.resolve(strict=True)
                if not resolved.is_relative_to(root.resolve()) or not resolved.is_file():
                    continue
                suffix = resolved.suffix.lower()
                if suffix not in ('.png', '.svg', '.xpm'):
                    continue
                # Never publish unvalidated icon bytes from an untrusted image.
                import catalog_artwork
                if not catalog_artwork.valid_icon_file(resolved):
                    continue
                installed_icon = generation/('icon' + suffix)
                shutil.copyfile(resolved, installed_icon)
                icon = str(installed_icon)
                # Self-registering apps often restore Icon=<themed name>.
                # Publish the icon there as well as keeping our absolute path.
                if re.fullmatch(r'[A-Za-z0-9_.-]+', iconname):
                    themed = data/'icons/hicolor'/('scalable' if suffix == '.svg' else '256x256')/'apps'
                    themed_icon = (installed_icon, themed/(iconname+suffix))
                break
            except OSError:
                continue
        extracted = ''
        if fallback:
            if root is None:
                raise RuntimeError('Extracted launches require the image contents; unsquashfs could not read this AppImage.')
            extracted = str(generation/'appdir')
            shutil.move(str(root), extracted)
            if not (Path(extracted)/'AppRun').exists():
                raise RuntimeError('Extracted AppImage has no AppRun launcher.')
        shutil.rmtree(scratch)
        info = dict(target=str(target), desktop_exec=meta.get('Exec','AppRun'), working_directory=meta.get('Path',''), desktop_args=shlex.split(meta.get('Exec','AppRun'))[1:], args=arguments(meta.get('Exec','AppRun')), fallback=extracted, generation=str(generation), runtime_strategy='extracted' if fallback else 'fuse')
        helper = Path(__file__).resolve()
        comment = desktop_text(meta.get('Comment', 'AppImage application' if root else 'AppImage application. Detailed preview unavailable; the image was not executed.'))
        lines = ['[Desktop Entry]', 'Type=Application', 'Name='+name,
                 'Comment='+comment,
                 'Icon='+icon, 'Terminal=false', 'Categories='+categories(meta.get('Categories', '')),
                 'Exec='+quote(_launcher_interpreter())+' '+quote(helper)+' --run '+quote(manifest)+' %U',
                 'X-AppInstall-Exec='+str(target), 'X-AppInstall-Manifest='+str(manifest)]
        startup_wm_class = meta.get('StartupWMClass', '')
        if startup_wm_class:
            lines.append('StartupWMClass='+desktop_text(startup_wm_class))
        lines.append('TryExec='+str(target))
        text = '\n'.join(lines)+'\n'
        # Only validated, fully staged artifacts are made visible.
        fd, staged_name = tempfile.mkstemp(dir=manifest.parent,
                                           prefix='.manifest-', suffix='.tmp')
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            json.dump(info, handle)
            handle.flush(); os.fsync(handle.fileno())
        staged_manifest = Path(staged_name)
        fd, staged_name = tempfile.mkstemp(dir=entry.parent,
                                           prefix='.entry-', suffix='.tmp')
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            handle.write(text)
            handle.flush(); os.fsync(handle.fileno())
        staged_entry = Path(staged_name)
        old_entry = entry.read_bytes() if entry.exists() else None
        old_manifest = manifest.read_bytes() if manifest.exists() else None
        staged_manifest.replace(manifest)
        _sync_dir(manifest.parent)
        staged_entry.replace(entry)
        _sync_dir(entry.parent)
        import launch_monitor
        registry_key = 'appimage:' + ident
        previous_record = None
        try:
            previous_record = launch_monitor.registry().get(registry_key)
            launch_monitor.wrap_appimage(entry, manifest)
        except Exception:
            if old_entry is None:
                entry.unlink(missing_ok=True)
            else:
                entry.write_bytes(old_entry)
            if old_manifest is None:
                manifest.unlink(missing_ok=True)
            else:
                manifest.write_bytes(old_manifest)
            try:
                try:
                    current = launch_monitor.registry()
                except (OSError, ValueError):
                    current = None
                if previous_record is not None or (current is not None and registry_key in current):
                    launch_monitor.update_registry(registry_key, previous_record)
            except (OSError, ValueError) as registry_error:
                print('Could not restore the launcher registry: ' +
                      str(registry_error), file=sys.stderr)
            raise
    except Exception:
        shutil.rmtree(generation, ignore_errors=True)
        if 'staged_manifest' in locals() and staged_manifest is not None:
            staged_manifest.unlink(missing_ok=True)
        if 'staged_entry' in locals() and staged_entry is not None:
            staged_entry.unlink(missing_ok=True)
        raise
    # The desktop already references the generation-owned icon. Publish the
    # optional themed alias only after a successful install, so rollback never
    # has to unlink a pathname that another application could have changed.
    if themed_icon:
        publish_themed_icon(*themed_icon)
    return entry

if __name__ == '__main__':
    try:
        if sys.argv[1] == '--run':
            import launch_monitor
            key='appimage:'+Path(sys.argv[2]).stem
            spec=launch_monitor.registry().get(key)
            if spec:launch_monitor.monitor(spec,sys.argv[3:])
            else:run(sys.argv[2], sys.argv[3:])
        else:
            print(install(sys.argv[1], sys.argv[2], '--extract' in sys.argv[3:]))
    except Exception as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
