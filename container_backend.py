#!/usr/bin/env python3
"""Rootless Debian/Fedora package lifecycle for AppInstall. No host package writes."""
import configparser
import contextvars
from contextlib import contextmanager
import errno
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
import signal
import stat
import struct
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import uuid
from urllib.parse import urlparse
sys.path.insert(0,str(Path(__file__).resolve().parent))

from package_meta import require_backend_tools


class LauncherExportError(RuntimeError):
    """The package is installed; only launcher integration failed."""


@contextmanager
def private_package(info):
    # Keep the copy in the home tree shared with Distrobox, never host /tmp.
    source = Path(info['file'])
    with tempfile.TemporaryDirectory(dir=source.parent) as folder:
        package = Path(folder) / ('package.' + info['kind'])
        shutil.copyfile(source, package)
        with package.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != info['sha256']:
                raise RuntimeError('Package changed after preview. Select it again.')
        yield str(package)

SPECS = {'deb': ('debian-apps', 'docker.io/library/debian:13'),
         'rpm': ('fedora-apps', 'registry.fedoraproject.org/fedora:44')}
ENV = dict(os.environ, DBX_CONTAINER_MANAGER='podman', LC_ALL='C')
INSECURE_APT = re.compile(
    r'(?i)\b(?:trusted\s*[:=]\s*(?:yes|true|1|on|y|t)|allow[-_]?insecure|allow[-_]?weak|'
    r'allow[-_]?downgrade[-_]?to[-_]?insecure|check[-_]?date\s*[:=]\s*(?:no|false|0|off|n|f)|'
    r'check[-_]?valid[-_]?until\s*[:=]\s*(?:no|false|0|off|n|f))\b')
PROGRESS = contextvars.ContextVar('appinstall_progress',default=None)


def state_dir():
    return Path(os.environ.get('XDG_DATA_HOME', Path.home()/'.local/share'))/'appinstall/containers'


def registry_record(key):
    """Strictly read-only registry lookup for package-info display.

    Never constructs an Engine: no operation lock, no pending-export resume,
    no needs-repair marking. Returns the stored record dict, or None when
    the key, the registry file, or the record shape cannot be read.
    """
    try:
        registry = json.loads((state_dir()/'registry.json').read_text())
    except (OSError, ValueError):
        return None
    record = registry.get(key) if isinstance(registry, dict) else None
    return record if isinstance(record, dict) else None


def referenced_package_digests(registry=None):
    """Lower-cased sha256 digests referenced by any container registry record."""
    if registry is None:
        try:
            registry = json.loads((state_dir()/'registry.json').read_text())
        except (OSError, ValueError):
            registry = {}
    digests = set()
    if isinstance(registry, dict):
        for record in registry.values():
            if isinstance(record, dict) and isinstance(record.get('sha256'), str):
                digests.add(record['sha256'].lower())
    return digests


def prune_package_cache(grace_seconds=86400, now=None, registry=None):
    """E-F6: bound the content-addressed package cache.

    Passive previews stage a cache entry (``packages/<sha256>.<kind>``) that is
    never installed; without pruning this grows without bound. Remove entries
    that no registry record references and that are older than the grace
    window. Referenced entries are always kept, and nothing is deleted inside
    the grace window. Returns the removed file names.
    """
    packages = state_dir()/'packages'
    if not packages.is_dir() or packages.is_symlink():
        return []
    referenced = referenced_package_digests(registry)
    now = time.time() if now is None else now
    removed = []
    for entry in sorted(packages.iterdir()):
        if entry.is_symlink() or not entry.is_file():
            continue
        stem = entry.name.split('.', 1)[0].lower()
        if stem in referenced:
            continue
        try:
            if now - entry.stat().st_mtime < grace_seconds:
                continue
            entry.unlink()
            removed.append(entry.name)
        except OSError:
            continue
    return removed


# Bounded lifetime for streamed (PROGRESS) container commands. The non-stream
# path already relies on subprocess.run's timeout; the streaming path below
# enforces the same wall-clock bound so a silent child cannot hang the GUI.
PROGRESS_TIMEOUT = 600


def _terminate(process):
    """Best-effort kill + reap + pipe close; never raises."""
    try:
        process.kill()
    except OSError:
        pass
    try:
        process.wait(timeout=5)
    except Exception:
        pass
    try:
        process.stdout.close()
    except OSError:
        pass


_CANCEL_POLL = 0.05


def _kill_tree(process):
    """Kill the new-session child and all descendants that share its group."""
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except OSError:
        pass
    try:
        process.kill()
    except OSError:
        pass


def _run_cancellable(args, kwargs, cancelled):
    """Run a command to completion but kill it if ``cancelled()`` turns true or
    the timeout elapses. Used for the background repository-index refresh so a
    shutdown or superseding search is not blocked until the command's own
    timeout (the catalog-shutdown fix). The child starts a new session so a
    watchdog kill terminates its whole process group (distrobox/podman/apt/dnf
    descendants cannot hold the output pipes open). ``communicate`` drains the
    pipes, so a chatty child cannot deadlock. Only used when a caller supplies
    ``cancelled``; every other ``command`` caller keeps the plain
    ``subprocess.run`` path."""
    kwargs = dict(kwargs)
    timeout = kwargs.pop('timeout', 120)
    process = subprocess.Popen(args, env=ENV, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT,
                               start_new_session=True, **kwargs)
    stop = threading.Event()
    outcome = []

    def _watch():
        deadline = time.monotonic() + timeout
        while not stop.wait(_CANCEL_POLL):
            if cancelled():
                outcome.append('cancelled')
                break
            if time.monotonic() >= deadline:
                outcome.append('timeout')
                break
        if outcome:
            # Kill the whole group even when the session leader has already
            # exited: a background descendant may still hold the output pipe
            # open, and only a group kill releases it.
            _kill_tree(process)

    watcher = threading.Thread(target=_watch, daemon=True)
    watcher.start()
    try:
        content = process.communicate()[0] or b''
    finally:
        stop.set()
    if outcome and outcome[0] == 'cancelled':
        raise RuntimeError('Container command cancelled.')
    if outcome and outcome[0] == 'timeout':
        raise subprocess.TimeoutExpired(args, timeout)
    return process.returncode, content


def command(args, **kwargs):
    reporter = PROGRESS.get()
    cancelled = kwargs.pop('cancelled', None)
    if reporter and 'input' not in kwargs:
        timeout = kwargs.pop('timeout', PROGRESS_TIMEOUT)
        process = subprocess.Popen(args, env=ENV, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **kwargs)
        chunks = []
        # E-F2 / recheck: a streaming read blocks inside readline, so a
        # between-line deadline check cannot catch a child that produces no
        # output and hangs (or one that chatters past the limit). A watchdog
        # kills the child at the deadline; readline then sees EOF and the loop
        # unwinds into the timeout error, with full child/pipe cleanup either
        # way.
        timed_out = []

        def _fire():
            timed_out.append(True)
            try:
                process.kill()
            except OSError:
                pass

        watchdog = threading.Timer(timeout, _fire)
        watchdog.daemon = True
        watchdog.start()
        try:
            for line in iter(process.stdout.readline, b''):
                chunks.append(line); reporter(line.decode(errors='replace').rstrip())
            process.stdout.close()
            if timed_out:
                raise RuntimeError('Container command exceeded its time limit.')
            status = process.wait(timeout=5)
            content = b''.join(chunks)
        except BaseException:
            # Reporter or I/O failure (or timeout): never orphan the child,
            # its stdout pipe, or a zombie. E-F2 cleanup guarantee.
            watchdog.cancel()
            _terminate(process)
            raise
        else:
            watchdog.cancel()
    else:
        kwargs.setdefault('timeout', 120)
        if cancelled is not None:
            status, content = _run_cancellable(args, kwargs, cancelled)
        else:
            result = subprocess.run(args, env=ENV, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **kwargs)
            status, content = result.returncode, result.stdout
    if status:
        raise RuntimeError(content.decode(errors='replace')[-12000:])
    return content


def archive(data, option, member=None):
    # ``data`` is either raw bytes (piped to bsdtar via stdin) or a path to an
    # on-disk archive (E-F7: the streamed payload temp file, listed/extracted
    # directly so it is never buffered into RAM). Member names come from
    # untrusted packages: a leading-dash name would be parsed by bsdtar as an
    # option (e.g. --use-compress-program=... executes a command during passive
    # inspection). Reject those and terminate option parsing with -- regardless.
    if member is not None and member.startswith('-'):
        raise ValueError(f'Unsafe archive member name: {member!r}')
    file_mode = isinstance(data, (str, Path))
    target = str(data) if file_mode else '-'
    args = ['bsdtar', option, target] + (['--', member] if member else [])
    if option == '-tf':
        # Stream the listing with a hard entry cap instead of buffering an
        # attacker-sized listing in RAM. E-F14: the child, both pipes and the
        # zombie are cleaned up on every exit path (success, cap breach, or a
        # bsdtar/I/O failure), not just the cap-breach branch.
        process = subprocess.Popen(
            args, env=ENV,
            stdin=subprocess.DEVNULL if file_mode else subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        try:
            if not file_mode:
                try:
                    process.stdin.write(data)
                except BrokenPipeError:
                    pass
                # Signal EOF to bsdtar; without closing stdin it waits for more
                # input while we wait for its listing, deadlocking the pipe.
                try:
                    process.stdin.close()
                except OSError:
                    pass
            lines = []
            for line in process.stdout:
                lines.append(line)
                if len(lines) > 100000:
                    raise ValueError('Archive listing exceeds 100000 entries')
            status = process.wait()
            if status:
                raise RuntimeError(b''.join(lines).decode(errors='replace')[-12000:])
            return b''.join(lines)
        finally:
            if process.stdin is not None:
                try:
                    process.stdin.close()
                except OSError:
                    pass
            try:
                process.stdout.close()
            except OSError:
                pass
            if process.poll() is None:
                try:
                    process.kill()
                except OSError:
                    pass
            try:
                process.wait(timeout=5)
            except Exception:
                pass
    if file_mode:
        return command(args)
    return command(args, input=data)


def rpm_header(data, offset):
    if data[offset:offset+4] != b'\x8e\xad\xe8\x01':
        raise ValueError('Invalid RPM header')
    count, length = struct.unpack_from('>II', data, offset+8)
    start = offset+16+count*16
    end = start+length
    if count > 100000 or end > len(data):
        raise ValueError('Truncated RPM header')
    tags = {}
    for index in range(count):
        tag, kind, position, number = struct.unpack_from('>IIII', data, offset+16+index*16)
        if position >= length:
            raise ValueError('Invalid RPM offset')
        if kind in (6,8,9):
            strings = data[start+position:end].split(b'\0')
            tags[tag] = [value.decode(errors='replace') for value in strings[:number]]
    return tags, end


# E-F7: package inspection loads the file into memory; cap it so a hostile or
# accidentally huge package cannot exhaust RAM. A clean refusal beats an OOM.
MAX_PACKAGE_BYTES = 2 * 1024 * 1024 * 1024


def _read_package(path, limit):
    size = path.stat().st_size
    if size > limit:
        raise ValueError('Package is too large to inspect safely (' + str(size) +
                         ' bytes; limit ' + str(limit) + ').')
    with path.open('rb') as stream:
        data = stream.read()
    if len(data) > limit:
        raise ValueError('Package grew beyond the inspectable size limit while reading.')
    return data


# E-F7: genuine streaming inspection. The whole package is never held in RAM;
# only bounded metadata (the DEB control member / the RPM header region) and a
# 1 MiB chunk buffer live in memory. The (large) payload is streamed to a
# temporary file on disk and listed/extracted through bsdtar from there.

_STREAM_CHUNK = 1024 * 1024
_MAX_CONTROL_BYTES = 16 * 1024 * 1024  # a control.tar member is never huge


def _stream_deb(path, limit):
    """Walk a .deb ar archive incrementally.

    Buffers only the (small) control.tar.* member; streams data.tar.* to a
    temporary file; hashes every byte exactly once. Returns
    ``(sha256, size, debian_binary, control_bytes, payload_path)``. On success
    the caller owns ``payload_path`` and must unlink it; on any failure this
    function unlinks its own temp file before re-raising, so a malformed package
    never leaves one behind.
    """
    digest = hashlib.sha256()
    size = 0
    control = bytearray()
    debian_binary = b''
    payload_path = None
    payload_stream = None
    saw_payload = False
    success = False

    def feed(chunk):
        nonlocal size
        if not chunk:
            return
        size += len(chunk)
        if size > limit:
            raise ValueError('Package is too large to inspect safely '
                             '(exceeds ' + str(limit) + ' bytes).')
        digest.update(chunk)

    def read_exactly(stream, count):
        buf = bytearray()
        while len(buf) < count:
            chunk = stream.read(min(_STREAM_CHUNK, count - len(buf)))
            if not chunk:
                raise ValueError('Truncated DEB member')
            buf.extend(chunk)
        return bytes(buf)

    try:
        with path.open('rb') as stream:
            magic = stream.read(8)
            if magic != b'!<arch>\n':
                raise ValueError('Invalid DEB archive')
            feed(magic)
            while True:
                header = stream.read(60)
                if not header:
                    break  # clean end of archive
                feed(header)
                if len(header) < 60 or header[58:] != b'`\n':
                    raise ValueError('Corrupt DEB member')
                member_size = int(header[48:58])
                name = header[:16].decode().strip().rstrip('/')
                if member_size < 0:
                    raise ValueError('Invalid DEB member size')
                if name.startswith('control.tar'):
                    if member_size > _MAX_CONTROL_BYTES:
                        raise ValueError('DEB control member is implausibly large')
                    body = read_exactly(stream, member_size)
                    feed(body)
                    control.extend(body)
                elif name.startswith('data.tar'):
                    if saw_payload:
                        raise ValueError('Duplicate DEB payload member')
                    saw_payload = True
                    payload_stream = tempfile.NamedTemporaryFile(
                        prefix='.appinstall-deb-payload-', delete=False)
                    payload_path = payload_stream.name
                    remaining = member_size
                    while remaining > 0:
                        chunk = stream.read(min(_STREAM_CHUNK, remaining))
                        if not chunk:
                            raise ValueError('Truncated DEB payload member')
                        payload_stream.write(chunk)
                        feed(chunk)
                        remaining -= len(chunk)
                    payload_stream.flush()
                elif name == 'debian-binary':
                    debian_binary = read_exactly(stream, member_size)
                    feed(debian_binary)
                else:
                    remaining = member_size
                    while remaining > 0:
                        chunk = stream.read(min(_STREAM_CHUNK, remaining))
                        if not chunk:
                            raise ValueError('Truncated DEB member')
                        feed(chunk)
                        remaining -= len(chunk)
                if member_size % 2:
                    feed(stream.read(1))
        # Post-stream validation lives inside the protected region so a bad
        # version / missing control / missing payload unlinks any payload that
        # was already streamed instead of leaking it.
        if debian_binary != b'2.0\n':
            raise ValueError('Unsupported DEB version')
        if not control:
            raise ValueError('DEB has no control archive')
        if payload_path is None:
            raise ValueError('DEB has no payload archive')
        success = True
    finally:
        if payload_stream is not None:
            try:
                payload_stream.close()
            except OSError:
                pass
        if not success and payload_path is not None:
            # A malformed package must never leave the streamed payload behind.
            try:
                os.unlink(payload_path)
            except OSError:
                pass
    return digest.hexdigest(), size, debian_binary, bytes(control), payload_path


def _stream_rpm(path, limit):
    """Read the RPM lead + header region (bounded) and stream the payload to a
    temporary file. Returns ``(sha256, size, tags, payload_path)``; on success
    the caller owns ``payload_path`` and must unlink it, and on any failure this
    function unlinks its own temp file before re-raising.
    """
    digest = hashlib.sha256()
    size = 0
    payload_path = None
    payload_stream = None
    success = False
    try:
        with path.open('rb') as stream:
            lead = stream.read(96)
            if len(lead) < 96 or lead[:4] != b'\xed\xab\xee\xdb':
                raise ValueError('Invalid RPM magic')
            digest.update(lead)
            size += len(lead)
            # Parse the signature + main headers from a bounded prefix read.
            head = stream.read(4 * 1024 * 1024)  # headers are small; hard cap
            digest.update(head)
            size += len(head)
            prefix = lead + head
            try:
                # The signature header sits at 96; the main header follows at
                # the next 8-byte boundary. The payload begins at the END of
                # the main header — rpm_header returns each header's end.
                _, signature_end = rpm_header(prefix, 96)
                main_start = (signature_end + 7) // 8 * 8
                tags, payload_offset = rpm_header(prefix, main_start)
            except (ValueError, struct.error) as error:
                raise ValueError('Invalid RPM header: ' + str(error)) from error
            if payload_offset < 96:
                raise ValueError('Invalid RPM payload offset')
            # ``head`` holds file offsets [96, 96+len(head)); the payload starts
            # at file offset payload_offset. Write the payload bytes already
            # buffered in head to the temp file, then continue streaming from
            # 96+len(head) so every byte is hashed and written exactly once.
            payload_stream = tempfile.NamedTemporaryFile(
                prefix='.appinstall-rpm-payload-', delete=False)
            payload_path = payload_stream.name
            tail_in_head = head[payload_offset - 96:]
            if tail_in_head:
                payload_stream.write(tail_in_head)
            stream.seek(96 + len(head))
            while True:
                chunk = stream.read(_STREAM_CHUNK)
                if not chunk:
                    break
                size += len(chunk)
                if size > limit:
                    raise ValueError('Package is too large to inspect safely '
                                     '(exceeds ' + str(limit) + ' bytes).')
                digest.update(chunk)
                payload_stream.write(chunk)
            payload_stream.flush()
        success = True
    finally:
        if payload_stream is not None:
            try:
                payload_stream.close()
            except OSError:
                pass
        if not success and payload_path is not None:
            # A malformed package must never leave the streamed payload behind.
            try:
                os.unlink(payload_path)
            except OSError:
                pass
    if payload_path is None:
        raise ValueError('RPM payload is missing')
    return digest.hexdigest(), size, tags, payload_path


def inspect_package(file):
    path = Path(file).resolve(strict=True)
    kind = path.suffix.lower().lstrip('.')
    if kind not in SPECS:
        raise ValueError('Expected a .deb or .rpm file')
    require_backend_tools('bsdtar')
    # E-F7: reject an oversized package up front (before any format parsing) so
    # a huge file is refused with a clear message regardless of its magic, then
    # stream it; never load it whole into RAM.
    pre_size = path.stat().st_size
    if pre_size > MAX_PACKAGE_BYTES:
        raise ValueError('Package is too large to inspect safely (' + str(pre_size) +
                         ' bytes; limit ' + str(MAX_PACKAGE_BYTES) + ').')
    # The payload temp file is owned here from the moment a stream function
    # returns it. The whole post-stream section (member listing, metadata
    # extraction, _inspect_finish) is wrapped so the file is unlinked on EVERY
    # exit path — a bsdtar failure, the member-count cap, a metadata error or a
    # staging error must not leak it. The stream functions unlink their own file
    # if they raise before returning, so payload_path stays None there and there
    # is no double-unlink.
    payload_path = None
    try:
        if kind == 'deb':
            sha256, data_size, _debian, control, payload_path = _stream_deb(
                path, MAX_PACKAGE_BYTES)
            names = archive(control, '-tf').decode().splitlines()
            member = next((n for n in names if n.lstrip('./') == 'control'), None)
            if not member:
                raise ValueError('Missing DEB control metadata')
            fields = {}
            last = None
            for line in archive(control, '-xOf', member).decode().splitlines():
                if line.startswith(' ') and last:
                    fields[last] += '\n'+line[1:]
                elif ':' in line:
                    last,value = line.split(':',1); fields[last] = value.strip()
            name, version, arch = (fields.get(k,'') for k in ('Package','Version','Architecture'))
            description = fields.get('Description','')
            dependencies = fields.get('Pre-Depends','')+' '+fields.get('Depends','')
            maintainer = fields.get('Maintainer','')
            files = archive(payload_path, '-tf').decode().splitlines()
            payload_source = payload_path
        else:
            sha256, data_size, tags, payload_path = _stream_rpm(path, MAX_PACKAGE_BYTES)
            get = lambda tag: tags.get(tag,[''])[0]
            name, version, arch = get(1000), get(1001)+'-'+get(1002), get(1022)
            description = get(1004)+'\n'+get(1005)
            dependencies = ', '.join(tags.get(1049,[]))
            maintainer = get(1015)
            files = archive(payload_path, '-tf').decode().splitlines()
            payload_source = payload_path
        return _inspect_finish(path, kind, name, version, arch, description,
                               dependencies, maintainer, files, payload_source,
                               sha256, data_size)
    finally:
        if payload_path is not None:
            try:
                os.unlink(payload_path)
            except OSError:
                pass


def _inspect_finish(path, kind, name, version, arch, description, dependencies,
                    maintainer, files, payload_source, sha256, data_size):
    """Shared tail of inspect_package once metadata + file list are known.

    E-F7: ``payload_source`` is the on-disk temp file holding the streamed
    payload (member reads go through bsdtar from there, never from RAM);
    ``sha256``/``data_size`` were produced by the incremental streaming pass.
    Staging copies the SOURCE FILE to the cache (bounded memory) and verifies
    the copy by re-hashing.
    """
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9+_.-]*',name) or not version or not arch:
        raise ValueError('Missing or invalid package metadata')
    host = platform.machine()
    allowed = {'x86_64': {'amd64','x86_64'}, 'aarch64': {'arm64','aarch64'}}.get(host,set()) | {'all','noarch'}
    if arch not in allowed:
        raise ValueError('Unsupported package architecture: '+arch)
    # E-F17: match by path-component prefix, not substring (a substring match
    # false-positived on legitimate paths that merely contain the blocked text,
    # e.g. /usr/share/boot/... contains "/boot/"). The usr-merge variants are
    # listed explicitly so system services/modules under /usr/lib are still
    # caught. Every entry ends with "/", so startswith() means "under that dir".
    blocked = ('/lib/modules/', '/usr/lib/modules/', '/boot/',
               '/systemd/system/', '/usr/lib/systemd/system/',
               '/init.d/', '/etc/init.d/', '/usr/lib/init.d/',
               '/udev/rules.d/', '/usr/lib/udev/rules.d/', '/etc/udev/rules.d/')
    if any(('/'+file.lstrip('./')).startswith(part)
           for file in files for part in blocked):
        raise ValueError('System packages, kernel modules, drivers and services are unsupported.')
    application_name = name
    icon_name = ""
    desktopfiles = [item for item in files if item.endswith('.desktop') and '/applications/' in item]
    if desktopfiles:
        try:
            preview = configparser.ConfigParser(interpolation=None,strict=False)
            preview.read_string(archive(payload_source,'-xOf',desktopfiles[0]).decode())
            application_name = preview['Desktop Entry'].get('Name',name)
            icon_name = preview['Desktop Entry'].get('Icon','')
        except (configparser.Error,KeyError,UnicodeError):
            pass
    container,image = SPECS[kind]
    info = dict(file=str(path),kind=kind,name=name,version=version,architecture=arch,
                description=description,dependencies=dependencies.strip(),maintainer=maintainer,
                application_name=application_name,container=container,image=image,sha256=sha256)
    icons = [f for f in files if re.search(r'/(?:icons|pixmaps)/.*\.(?:png|svg|xpm)$','/'+f)]
    packages = state_dir()/'packages'; packages.mkdir(parents=True,exist_ok=True)
    staged = packages/(sha256+'.'+kind)
    # Existence alone is not proof: a killed earlier write can leave a
    # partial file, and a same-user planter can pre-place foreign bytes
    # under the computable sha256 name. Reuse only after re-hashing the
    # existing file against the inspected digest; otherwise publish
    # atomically (temp + fsync + replace + dir sync). E-F7 stages by copying
    # the source FILE (bounded memory), then re-hashes the copy.
    def _staged_valid():
        try:
            if staged.is_symlink() or not staged.is_file() or staged.stat().st_size != data_size:
                return False
            digest = hashlib.sha256()
            with open(staged, 'rb') as handle:
                for chunk in iter(lambda: handle.read(_STREAM_CHUNK), b''):
                    digest.update(chunk)
            return digest.hexdigest() == sha256
        except OSError:
            return False
    if not _staged_valid():
        import tempfile as _tf
        fd, tmpname = _tf.mkstemp(prefix='.stage-', dir=str(packages))
        try:
            with os.fdopen(fd, 'wb') as handle:
                with path.open('rb') as source:
                    for chunk in iter(lambda: source.read(_STREAM_CHUNK), b''):
                        handle.write(chunk)
                handle.flush(); os.fsync(handle.fileno())
            # Verify the streamed copy matches the inspected digest before
            # publishing it under the content-addressed name.
            digest = hashlib.sha256()
            with open(tmpname, 'rb') as handle:
                for chunk in iter(lambda: handle.read(_STREAM_CHUNK), b''):
                    digest.update(chunk)
            if digest.hexdigest() != sha256:
                raise ValueError('Staged package copy does not match the inspected digest.')
            os.replace(tmpname, staged)
            dir_fd = os.open(str(packages), os.O_RDONLY)
            try: os.fsync(dir_fd)
            finally: os.close(dir_fd)
        except BaseException:
            try: os.unlink(tmpname)
            except OSError: pass
            raise
    info['source'] = str(path); info['file'] = str(staged)
    info['icon'] = ''
    info['icon_name'] = icon_name
    if icons:
        cache = state_dir()/'previews'; cache.mkdir(parents=True,exist_ok=True)
        icon = cache/(sha256+Path(icons[0]).suffix)
        imagebytes = archive(payload_source,'-xOf',icons[0])
        import catalog_artwork
        if len(imagebytes) < 8*1024*1024 and catalog_artwork.valid_icon_bytes(imagebytes):
            if icon.is_symlink():
                pass  # never follow a planted link in the shared cache
            elif not icon.exists() or not catalog_artwork.valid_icon_file(icon):
                import tempfile as _tf
                fd, tmpname = _tf.mkstemp(prefix='.icon-', dir=str(cache))
                try:
                    with os.fdopen(fd, 'wb') as handle:
                        handle.write(imagebytes)
                        handle.flush(); os.fsync(handle.fileno())
                    os.replace(tmpname, icon)
                except BaseException:
                    try: os.unlink(tmpname)
                    except OSError: pass
                    raise
            if icon.is_file() and not icon.is_symlink():
                info['icon'] = str(icon)
    return info


def validate_apt_sources(sources):
    """Accept only official Debian sources with apt-secure verification enabled."""
    from urllib.parse import urlparse
    if INSECURE_APT.search(sources):
        raise RuntimeError('Container APT sources disable signature or date verification; review them manually before continuing.')
    urls=[];continuation=False
    for raw in sources.splitlines():
        line=raw.split('#',1)[0].rstrip()
        if not line:
            continuation=False;continue
        stripped=line.strip()
        if stripped.lower().startswith('uris:'):
            urls.extend(stripped.split(':',1)[1].split());continuation=True
        elif raw[:1].isspace() and continuation:
            urls.extend(stripped.split())
        else:
            continuation=False
            if re.match(r'^deb(?:-src)?\s',stripped):
                bracket=re.search(r'\[[^]]*\]',stripped)
                if bracket and INSECURE_APT.search(bracket.group(0)):
                    raise RuntimeError('Container APT sources disable signature verification; review them manually before continuing.')
                fields = re.sub(r'\[[^]]*\]','',stripped).split()
                if len(fields) > 1:
                    urls.append(fields[1])
    if any(urlparse(url).scheme not in ('http','https') or
           urlparse(url).hostname not in ('deb.debian.org','security.debian.org') or
           urlparse(url).path not in ('', '/', '/debian', '/debian-security')
           and not urlparse(url).path.startswith('/debian/')
           for url in urls):
        raise RuntimeError('Container contains an unknown APT repository; review it manually before continuing.')


class ExportConflict(RuntimeError):
    def __init__(self, message, key=None, record=None, transaction=None):
        super().__init__(message)
        self.key = key
        self.record = record
        self.transaction = transaction


class ContainerBusyError(BlockingIOError):
    """Raised when another AppInstall container operation holds the lock.

    GUI-F4: callers (health checks, status reads) must surface this as a clear
    "busy" state instead of an opaque BlockingIOError traceback. It subclasses
    BlockingIOError so existing ``except BlockingIOError`` busy handlers
    (launch_monitor, integration) keep working unchanged.
    """


class Engine:
    def __init__(self, repair_interrupted=True):
        if os.geteuid() == 0:
            raise RuntimeError('Run AppInstall as your normal user; containers must be rootless.')
        from launch_monitor import export_directory, read_export_file
        self.root = state_dir()
        self.file = self.root/'registry.json'
        with export_directory(self.root, create=True) as directory:
            lock_fd = os.open('operation.lock', os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW,
                              0o600, dir_fd=directory)
        self.lock = os.fdopen(lock_fd, 'w')
        try:
            try:
                fcntl.flock(self.lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise ContainerBusyError(
                    'Another AppInstall container operation is active. Close it and '
                    'retry; no registry state was changed.') from error
            try:
                self.registry = json.loads(read_export_file(self.file))
            except FileNotFoundError:
                self.registry = {}
            try:
                self._resume_export()
            except ExportConflict as conflict:
                self._quarantine_export(conflict)
        except BaseException:
            self.close()
            raise
        # GUI-F4: rewriting interrupted statuses is a mutating repair step. It
        # runs only for callers that intend to mutate; read-only opens (health,
        # status reads) pass repair_interrupted=False and never touch the disk.
        if repair_interrupted:
            changed = False
            for record in self.registry.values():
                if not isinstance(record, dict):
                    continue
                if record.get('status') in ('installing','removing','updating'):
                    record['status']='needs-repair'
                    changed = True
            if changed:
                self.save()

    def close(self):
        self.lock.close()

    def save(self):
        from launch_monitor import atomic_json
        atomic_json(self.file, self.registry)

    def enter(self, info, args, cancelled=None):
        extra = {} if cancelled is None else {'cancelled': cancelled}
        return command(['distrobox','enter','--name',info['container'],'--no-tty','--',*args],
                       **extra)

    def ensure(self, info, cancelled=None):
        require_backend_tools('podman', 'distrobox', 'bsdtar')
        extra = {} if cancelled is None else {'cancelled': cancelled}
        if command(['podman','info','--format','{{.Host.Security.Rootless}}'],
                   **extra).strip() != b'true':
            raise RuntimeError('Podman must run rootless.')
        found = subprocess.run(['podman','container','exists',info['container']],env=ENV).returncode
        ownership = self.root/(info['container']+'.json')
        if found not in (0,1):
            raise RuntimeError('Cannot query Podman containers.')
        if not found and not ownership.exists():
            raise RuntimeError('A container with the reserved AppInstall name already exists and is not managed by AppInstall.')
        if found:
            home = self.root/'homes'/info['container']; home.mkdir(parents=True,exist_ok=True)
            packages = self.root/'packages'; packages.mkdir(exist_ok=True)
            command(['distrobox','create','--yes','--no-entry','--name',info['container'],
                     '--image',info['image'],'--home',str(home),
                     '--volume',str(packages)+':'+str(packages)+':ro'], **extra)
            ownership.write_text(json.dumps(dict(image=info['image'])))
        # Initialize Distrobox without a host root prompt.
        self.enter(info,['true'], cancelled=cancelled)
        if info['kind'] == 'deb' and info.get('install_method') == 'repository':
            paths = self.enter(info, ['find', '/etc/apt', '-maxdepth', '2', '-type', 'f'],
                               cancelled=cancelled).decode().splitlines()
            for path in paths:
                if path.endswith(('.list', '.sources')):
                    validate_apt_sources(self.enter(info, ['cat', path],
                                                    cancelled=cancelled).decode())
        elif info['kind'] != 'deb':
            repos = self.enter(info,['dnf','repolist','--enabled'],
                               cancelled=cancelled).decode()
            # E-F8: dnf4 prints a "repo id" header while dnf5 prints "Repo-id"
            # (and casing varies). Normalise the first token — drop case and
            # non-alphanumerics — so any header variant is skipped instead of
            # being mistaken for a repository id and failing the allowlist.
            header_markers = {'repoid', 'updating', 'repositories'}
            ids = []
            for line in repos.splitlines():
                line = line.strip()
                if not line:
                    continue
                first = line.split()[0]
                if re.sub(r'[^a-z0-9]', '', first.lower()) in header_markers:
                    continue
                ids.append(first)
            if any(repo not in ('fedora','updates','fedora-cisco-openh264') for repo in ids):
                raise RuntimeError('Container contains unrecognized repositories. Review enabled repositories before continuing.\n'+repos)

    def key(self, info):
        return info['kind']+':'+info['name']

    def write_container_file(self, info, path, content):
        """Write a private file inside the Distrobox container via tee."""
        result = subprocess.run(
            ['distrobox', 'enter', '--name', info['container'], '--no-tty',
             '--', 'tee', path],
            input=content.encode(), env=ENV, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, timeout=60)
        if result.returncode:
            raise RuntimeError('Could not stage APT sources in container: ' +
                               result.stdout.decode(errors='replace')[-1200:])

    def apt_sources(self, info):
        """Build a private APT source tree inside the container.

        Only authenticated sources are copied. Vendor packages may add their
        own signed repositories; those remain usable for dependency resolution,
        while unsigned or malformed fragments cannot break local transactions.
        Host APT configuration is never disabled.
        """
        trusted = self.enter(
            info, ['mktemp', '-d', '/tmp/appinstall-apt-sources.XXXXXX']).decode().strip()
        if not trusted.startswith('/tmp/appinstall-apt-sources.'):
            raise RuntimeError('Could not create a private APT source directory.')
        candidates = [Path('/etc/apt/sources.list'),
                      Path('/etc/apt/sources.list.d/debian.sources'),
                      Path('/etc/apt/sources.list.d/ubuntu.sources')]
        candidates += sorted(Path('/etc/apt/sources.list.d').glob('*.list'))
        candidates += sorted(Path('/etc/apt/sources.list.d').glob('*.sources'))
        candidates = list(dict.fromkeys(candidates))
        written = 0
        for path in candidates:
            try:
                self.enter(info, ['test', '-f', str(path)])
                text = self.enter(info, ['cat', str(path)]).decode()
            except RuntimeError:
                continue
            safe = self.safe_apt_source(info, text)
            if not safe:
                continue
            name = path.name if written == 0 else f'{path.stem}-{written}{path.suffix}'
            self.write_container_file(info, trusted+'/'+name, safe)
            written += 1
        if not written:
            raise RuntimeError('No authenticated APT source found in the container. Restore its package repositories before installing.')
        return (['-o', 'Dir::Etc::sourceparts='+trusted,
                 '-o', 'Dir::Etc::sourcelist=-',
                 '-o', 'DPkg::Lock::Timeout=30'], trusted)

    def safe_apt_source(self, info, text):
        """Return source stanzas that are signed or from official Debian mirrors."""
        def official_debian(uri):
            parsed = urlparse(uri)
            allowed_paths = ('/debian', '/debian-security')
            return (parsed.hostname in ('deb.debian.org', 'security.debian.org')
                    and parsed.scheme in ('http', 'https')
                    and (parsed.path in allowed_paths
                         or parsed.path.startswith('/debian/')))

        def trusted_uri(uri):
            return urlparse(uri).scheme == 'https' or official_debian(uri)

        def has_keyring(value):
            value = '\n'.join(line for line in value.splitlines()
                              if not line.lstrip().startswith('#'))
            match = re.search(r'(?:Signed-By|signed-by)\s*[:=]\s*([^\s,\]]+)', value)
            if not match:
                return False
            path = match.group(1).strip().strip('"\'')
            if not path.startswith('/') or not re.search(r'(keyring|\.(gpg|asc)$)', path):
                return False
            try:
                self.enter(info, ['test', '-r', path])
                return True
            except RuntimeError:
                return False

        def uri_values(block):
            values, collecting = [], False
            for line in block.splitlines():
                match = re.match(r'^\s*URIs?:\s*(.*)$', line)
                if match:
                    values.extend(match.group(1).split())
                    collecting = True
                    continue
                if collecting and line[:1].isspace() and not re.match(r'^\s*\w+:', line):
                    values.extend(line.split())
                    continue
                collecting = False
            if not values and re.search(r'(?m)^\s*deb(?:\s|\[)', block):
                values = re.findall(r'https?://\S+', block)
            return values

        def trust(block):
            if not any(line.strip() and not line.lstrip().startswith('#')
                       for line in block):
                return False
            if INSECURE_APT.search(block):
                return False
            uris = uri_values(block)
            if not uris or not all(trusted_uri(uri) for uri in uris):
                return False
            return has_keyring(block) or all(official_debian(uri) for uri in uris)

        if '\n\n' in text or re.search(r'(?m)^\s*(Types|URIs|Suites|Components):', text):
            blocks = re.split(r'\n\s*\n', text)
            kept = '\n\n'.join(block for block in blocks if trust(block)).strip()
            return kept+'\n' if kept else ''
        kept = [line for line in text.splitlines()
                if line.lstrip().startswith('#') or trust(line)]
        if not any(line.strip() and not line.lstrip().startswith('#') for line in kept):
            return ''
        return '\n'.join(kept)+'\n'

    def apt(self, info, options, *args, source_dir=None):
        try:
            return self.enter(info, ['sudo', 'env', 'DEBIAN_FRONTEND=noninteractive',
                                     'apt-get', *options, *args])
        except RuntimeError as error:
            if 'dpkg was interrupted' in str(error).lower():
                raise RuntimeError(str(error) + '\nReview and complete dpkg configuration inside '
                                   + info['container'] + ' before retrying. Do not delete lock files.') from error
            raise

    def transaction(self, info):
        self.ensure(info)
        if info['kind'] == 'deb':
            options, source_dir = self.apt_sources(info)
            try:
                self.apt(info, options, 'update')
                return self.apt(info, options, '--simulate', '--no-remove', '--reinstall',
                                'install', info['file']).decode()
            finally:
                self.enter(info, ['rm', '-rf', '--', source_dir])
        previous = self.registry.get(self.key(info),{})
        operation = 'reinstall' if previous.get('version') == info['version'] else 'install'
        result = subprocess.run(['distrobox','enter','--name',info['container'],'--no-tty','--','sudo','dnf','--assumeno',operation,info['file']],env=ENV,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        text = result.stdout.decode(errors='replace')
        if result.returncode and 'Operation aborted' not in text and 'Is this ok' not in text:
            raise RuntimeError(text)
        return text

    def install(self, info, choose):
        with private_package(info) as package:
            return self._install_local(info, choose, package)

    def _install_local(self, info, choose, package):
        key = self.key(info)
        previous = self.registry.get(key)
        self.registry[key] = dict(info,status='installing',exports=(previous or {}).get('exports',[]),icons=(previous or {}).get('icons',[]))
        self.save()
        try:
            already_installed = self._installed_version(info) == info['version']
            if not already_installed:
                if info['kind'] == 'deb':
                    options, source_dir = self.apt_sources(info)
                    try:
                        self.apt(info, options, '--assume-yes', '--no-remove',
                                 '--reinstall', 'install', package)
                    finally:
                        self.enter(info, ['rm', '-rf', '--', source_dir])
                else:
                    self.enter(info,['sudo','dnf','--assumeyes',
                                     'reinstall' if previous and previous.get('version') == info['version'] else 'install',
                                     package])
                if self._installed_version(info) != info['version']:
                    raise RuntimeError('Could not verify the installed container package version.')
            if info['kind'] == 'deb':
                files = self.enter(info,['dpkg-query','-L',info['name']]).decode().splitlines()
            else:
                files = self.enter(info,['rpm','-ql',info['name']]).decode().splitlines()
            info['installed_files'] = files
            entries = self.visible_entries(info, files)
            selected = choose(entries) if entries else None
            exports = self._export_installed(info, selected)
            self.registry[key] = dict(info,status='installed',desktop=selected,candidates=entries,exports=exports,launch_verified=False, already_installed=already_installed)
            self.save()
            return self.registry[key]
        except BaseException:
            self.registry[key]['status'] = 'needs-repair'
            self.save()
            raise

    def _export_installed(self, info, selected):
        if not selected:
            return []
        try:
            return self.export(info, selected)
        except Exception as error:
            raise LauncherExportError(str(error)) from error

    # ── Signed-distribution repository installs discovered by APT/DNF ──
    def _checked_repository_info(self, info):
        """Refresh the exact package identity immediately before a transaction."""
        import repository_catalog
        kind = info.get("kind")
        name = repository_catalog.validate_name(info.get("name"))
        if kind not in SPECS or info.get("install_method") != "repository":
            raise RuntimeError("Not a repository-backed DEB/RPM package.")
        container, image = SPECS[kind]
        if info.get("container") != container or info.get("image") != image:
            raise RuntimeError("Package container identity changed.")
        actual = repository_catalog.package_info(kind, name)
        if actual["version"] != info.get("version") or \
                actual["architecture"] != info.get("architecture"):
            raise RuntimeError("Repository package version or architecture changed. "
                               "Search again and review the updated package.")
        return actual

    def transaction_repository(self, info):
        """Set up and display the actual APT/DNF transaction before installation."""
        self.ensure(info)
        self._checked_repository_info(info)
        name = info["name"]
        if info["kind"] == "deb":
            return self.enter(info, ["sudo", "apt-get", "--simulate",
                                    "--no-remove", "install", name]).decode()
        result = subprocess.run(
            ["distrobox", "enter", "--name", info["container"], "--no-tty",
             "--", "sudo", "dnf", "--assumeno", "install", name],
            env=ENV, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
        preview = result.stdout.decode(errors="replace")
        if result.returncode and not any(x in preview.lower()
                                           for x in ("operation aborted", "is this ok",
                                                     "operation cancelled", "transaction summary")):
            raise RuntimeError(preview[-12000:])
        return preview

    def install_repository(self, info, choose):
        """Install the reviewed repository name, never a shell command or a URL."""
        self.ensure(info)
        self._checked_repository_info(info)
        key = self.key(info)
        previous = self.registry.get(key)
        if previous and previous.get("status") == "installed":
            raise RuntimeError("This package is already managed by AppInstall.")
        self.registry[key] = dict(info, status="installing",
                                  exports=(previous or {}).get("exports", []),
                                  icons=(previous or {}).get("icons", []))
        self.save()
        try:
            if info["kind"] == "deb":
                self.enter(info, ["sudo", "env", "DEBIAN_FRONTEND=noninteractive",
                                  "apt-get", "--assume-yes", "--no-remove",
                                  "install", info["name"]])
                files = self.enter(info, ["dpkg-query", "-L", info["name"]]).decode().splitlines()
            else:
                self.enter(info, ["sudo", "dnf", "--assumeyes",
                                  "install", info["name"]])
                files = self.enter(info, ["rpm", "-ql", info["name"]]).decode().splitlines()
            entries = self.visible_entries(info, files)
            selected = choose(entries) if entries else None
            if self._installed_version(info) != info['version']:
                raise RuntimeError('Could not verify the installed repository version.')
            exports = self._export_installed(info, selected)
            record = dict(info, status="installed", desktop=selected, candidates=entries,
                          exports=exports, launch_verified=False)
            self.registry[key] = record
            self.save()
            return record
        except BaseException:
            self.registry[key]["status"] = "needs-repair"
            self.save()
            raise

    def visible_entries(self, info, files):
        entries = []
        for path in files:
            if not (path.startswith('/') and path.endswith('.desktop') and '/applications/' in path):
                continue
            parser = configparser.ConfigParser(interpolation=None,strict=False)
            try:
                parser.read_string(self.enter(info,['cat',path]).decode())
                meta = parser['Desktop Entry']
                if (meta.get('Type','Application') == 'Application' and
                    meta.get('NoDisplay','false').lower() != 'true' and
                    meta.get('Hidden','false').lower() != 'true' and meta.get('Exec')):
                    entries.append(path)
            except (configparser.Error,KeyError,UnicodeError):
                continue
        return entries

    def export(self, info, desktop):
        try:
            return self._export(info, desktop)
        except BaseException:
            key = self.key(info)
            if key in self.registry:
                record = self.registry[key]
                record['status'] = 'needs-repair'
                self.save()
            raise

    def _installed_version(self, info):
        try:
            if info['kind'] == 'rpm':
                value = self.enter(info, ['rpm', '-q', '--qf',
                                          '%{VERSION}-%{RELEASE}', info['name']])
            else:
                # Do not send a shell-expandable dpkg format through old
                # Distrobox versions. Verify that dpkg considers it installed.
                value = self.enter(info, ['dpkg-query', '-s', '--', info['name']])
        except (OSError, ValueError, IndexError, AttributeError, TypeError, RuntimeError):
            return ''
        lines = [line for line in value.decode(errors='replace').splitlines() if line.strip()]
        if info['kind'] == 'deb':
            statuses = [line for line in lines if line.startswith('Status:')]
            # The first field is dpkg's desired selection: a held package is
            # still installed. The second and third fields report the actual
            # state and must both be "ok installed".
            if len(statuses) != 1 or not re.fullmatch(
                    r'Status: (?:install|hold) ok installed', statuses[0]):
                return ''
            lines = [line.removeprefix('Version: ').strip()
                     for line in lines if line.startswith('Version: ')]
        if len(lines) != 1 or not re.fullmatch(r'[0-9][A-Za-z0-9._+~:^:-]{0,159}', lines[0].strip()):
            return ''
        return lines[0].strip()

    @staticmethod
    def _export_plan(info, desktop, source, transaction='', *, legacy=False):
        import launch_monitor as monitor
        kind = info['kind']
        package = info['name']
        container = info['container']
        if (kind not in SPECS or container != SPECS[kind][0]
                or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.+_-]*', package)
                or not re.fullmatch(r'/usr/(?:local/)?share/applications/[A-Za-z0-9_.+-]+\.desktop', desktop)):
            raise RuntimeError('Invalid package or desktop identity.')
        parser = configparser.ConfigParser(interpolation=None, delimiters=('=',))
        parser.optionxform = str
        parser.read_string(source)
        meta = parser['Desktop Entry']
        if parser.defaults() or meta.get('Type', 'Application') != 'Application' or not meta.get('Exec'):
            raise RuntimeError('Invalid application desktop entry.')
        if any('\n' in value for section in parser.values() for value in section.values()):
            raise RuntimeError('Multiline desktop values are unsupported.')
        actions = meta.get('Actions', '').rstrip(';').split(';') if meta.get('Actions') else []
        if (len(actions) != len(set(actions)) or
                set(parser.sections()) != {'Desktop Entry', *('Desktop Action '+action for action in actions)} or
                any(not re.fullmatch(r'[A-Za-z0-9_-]+', action) for action in actions)):
            raise RuntimeError('Invalid desktop actions.')
        key = kind+':'+package
        path = monitor.data_root().parent/'applications'/(container+'-'+Path(desktop).name)
        prefix = ['/usr/bin/distrobox-enter', '-n', container]
        cwd = monitor.decode_value(meta.pop('Path', ''))
        if cwd and (not cwd.startswith('/') or any(ord(char) < 32 for char in cwd)):
            raise RuntimeError('Invalid container desktop working directory.')
        prefix += ['--']
        meta.pop('TryExec', None)
        supported = {'Type', 'Name', 'GenericName', 'Comment', 'Exec', 'Icon',
                     'Terminal', 'Actions', 'Categories', 'Keywords', 'MimeType',
                     'StartupNotify', 'StartupWMClass', 'NoDisplay', 'Hidden',
                     'OnlyShowIn', 'NotShowIn', 'Version'}
        for section in parser.values():
            for option in list(section):
                if option.split('[', 1)[0] not in supported:
                    section.pop(option)
        meta['DBusActivatable'] = 'false'
        meta['X-AppInstall-LaunchID'] = key
        if transaction:
            meta['X-AppInstall-ExportTransaction'] = transaction
        commands, scripts, executables = {}, {}, []
        for action in ['', *actions]:
            section = parser['Desktop Action '+action if action else 'Desktop Entry']
            value = section.get('Exec', '').strip()
            first = re.match(r'(?:"([^"]+)"|([^\s"]+))(?=\s|$)', value)
            executable = (first[1] or first[2]) if first else ''
            if re.fullmatch(r'[A-Za-z0-9_.+-]+', executable):
                executable = '/usr/bin/'+executable
            if (not re.fullmatch(r'/[A-Za-z0-9_./+ -]+', executable)
                    or '..' in Path(executable).parts or not shlex.split(monitor.decode_value(value))):
                raise RuntimeError('Invalid desktop command.')
            executables.append(executable)
            command = prefix + [executable]
            # Distrobox has no --workdir option; GNU env changes directory after entry.
            standalone = prefix + (['/usr/bin/env', '--chdir='+cwd, '--'] if cwd else []) + [executable]
            script = '#!/bin/sh\nexec '+shlex.join(standalone)+' "$@"\n'
            script_id = hashlib.sha256((key+'\0'+action+'\0'+script).encode()).hexdigest()
            launcher_root = (monitor.data_root()/'launchers' if legacy
                             else monitor.application_launchers_root())
            script_path = launcher_root/(script_id+'.sh')
            scripts[script_path] = script
            args = value[first.end():]
            if re.search(r'%(?![%fFuUidDnNickvm])', args.replace('%%', '')):
                raise RuntimeError('Unsupported desktop command field code.')
            desktop_args = re.sub(r'(?<!\S)%k(?!\S)', lambda _: monitor.desktop_quote(desktop), args)
            section['Exec'] = monitor.desktop_quote(script_path)+desktop_args
            commands[action] = ' '.join(monitor.desktop_quote(token) for token in command)+args
            if 'Icon' in section and not re.fullmatch(r'[A-Za-z0-9_.+-]+', section['Icon']):
                section.pop('Icon')
        stream = io.StringIO()
        parser.write(stream, space_around_delimiters=False)
        output = stream.getvalue()
        spec = dict(key=key, name=meta.get('Name', package), format=kind,
                    desktop=str(path), source_desktop=desktop, container=container,
                    package=package, original_text=output, command=commands.pop(''),
                    actions=commands, cwd=cwd, icon=meta.get('Icon', ''),
                    export_transaction=transaction,
                    terminal=meta.get('Terminal', '').lower() == 'true',
                    standalone_launcher=str(next(iter(scripts))),
                    desktop_hash=hashlib.sha256(output.encode()).hexdigest())
        return path, output, scripts, spec, executables

    def _verify_export_source(self, info, desktop, executables):
        for path in dict.fromkeys([desktop, *executables]):
            if self.enter(info, ['readlink', '-e', '--', path]).decode().rstrip('\n') != path:
                raise RuntimeError('Cannot verify package ownership of a redirected path: '+path)
            if info['kind'] == 'rpm':
                owners = self.enter(info, ['rpm', '-qf', '--qf', '%{NAME}\n', '--', path])
                matches = owners.splitlines() == [info['name'].encode()]
            else:
                owners = self.enter(info, ['dpkg-query', '-S', '--', path]).decode().splitlines()
                matches = len(owners) == 1 and owners[0].endswith(': '+path) and \
                    owners[0].split(':', 1)[0] == info['name']
            if not matches:
                raise RuntimeError('Cannot verify installed package ownership of '+path)
            if path != desktop:
                self.enter(info, ['test', '-x', path])

    def _export_container_id(self, info):
        value = command(['podman', 'inspect', '--type', 'container', '--format',
                         '{{.Id}}', info['container']]).decode().strip()
        if not re.fullmatch(r'[0-9a-f]{64}', value):
            raise RuntimeError('Cannot verify export container identity.')
        return value

    @staticmethod
    def _export_digest(path):
        from launch_monitor import UnsafeExportFile, read_export_file
        if any(parent.is_symlink() for parent in path.parents) or path.is_symlink():
            raise UnsafeExportFile('Symbolic link in export destination: '+str(path))
        try:
            return hashlib.sha256(read_export_file(path)).hexdigest()
        except FileNotFoundError:
            return None
        except OSError as error:
            if error.errno in (errno.ELOOP, errno.ENOTDIR):
                raise UnsafeExportFile('Unsafe export destination: '+str(path)) from error
            raise

    @staticmethod
    def _publish_export(path, text, previous, mode):
        from launch_monitor import export_directory, read_export_file
        with export_directory(path.parent, create=True) as directory:
            staging = '.export-'+uuid.uuid4().hex
            fd = os.open(staging, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode, dir_fd=directory)
            try:
                with os.fdopen(fd, 'wb') as handle:
                    handle.write(text.encode())
                    handle.flush()
                    os.fsync(handle.fileno())
                if previous is None:
                    os.link(staging, path.name, src_dir_fd=directory, dst_dir_fd=directory,
                            follow_symlinks=False)
                else:
                    if hashlib.sha256(read_export_file(path)).hexdigest() != previous:
                        raise RuntimeError('Export destination changed: '+str(path))
                    os.replace(staging, path.name, src_dir_fd=directory, dst_dir_fd=directory)
                os.fsync(directory)
            finally:
                try:
                    os.unlink(staging, dir_fd=directory)
                except FileNotFoundError:
                    pass

    @property
    def _export_journal(self):
        return self.root/'pending-export.json'

    def _quarantine_export(self, conflict):
        from launch_monitor import export_directory, update_registry
        name = 'export-quarantine-'+uuid.uuid4().hex
        with export_directory(self.root) as directory:
            pending = self._export_journal.name
            mode = os.stat(pending, dir_fd=directory, follow_symlinks=False).st_mode
            if stat.S_ISDIR(mode):
                os.mkdir(name, 0o700, dir_fd=directory)
                with export_directory(self.root/name) as quarantine:
                    os.rename(pending, pending, src_dir_fd=directory, dst_dir_fd=quarantine)
                    os.fsync(quarantine)
                os.fsync(directory)
                return
            name += '.json'
            os.link(self._export_journal.name, name, src_dir_fd=directory,
                    dst_dir_fd=directory, follow_symlinks=False)
            os.fsync(directory)
            if conflict.key:
                record = self.registry.setdefault(conflict.key, conflict.record or {})
                if not record.get('desktop') and conflict.record:
                    record['desktop'] = conflict.record['desktop']
                record.update(status='needs-repair', export_quarantine=str(self.root/name),
                              export_error=str(conflict))
                self.save()
                if conflict.transaction:
                    update_registry(conflict.key, expected_transaction=conflict.transaction)
            os.unlink(self._export_journal.name, dir_fd=directory)
            os.fsync(directory)

    def _resume_export(self, source_verified=False):
        import launch_monitor as monitor
        journal = self._export_journal
        try:
            if self._export_digest(journal) is None:
                return
        except monitor.UnsafeExportFile as error:
            raise ExportConflict(str(error)) from error
        try:
            tx = json.loads(monitor.read_export_file(journal))
            info, desktop = tx['identity'], tx['desktop']
            uuid.UUID(tx['id'])
            uuid.UUID(tx['desktop_marker'])
            path, output, scripts, spec, executables = self._export_plan(
                info, desktop, tx['source'], tx['desktop_marker'])
            spec['export_attempt'] = tx['id']
            expected = {str(p): hashlib.sha256(s.encode()).hexdigest() for p, s in scripts.items()}
            expected[str(path)] = spec['desktop_hash']
            previous = tx['previous']
            if tx['expected'] != expected and 'migration' not in tx:
                path, output, scripts, spec, executables = self._export_plan(
                    info, desktop, tx['source'], tx['desktop_marker'], legacy=True)
                spec['export_attempt'] = tx['id']
                expected = {str(p): hashlib.sha256(s.encode()).hexdigest() for p, s in scripts.items()}
                expected[str(path)] = spec['desktop_hash']
            if (tx['state'] != 'prepared' or tx['expected'] != expected or
                    not re.fullmatch(r'[0-9a-f]{64}', tx['container_id']) or
                    (previous is not None and not re.fullmatch(r'[0-9a-f]{64}', previous))):
                raise ValueError('invalid export journal')
            if tx.get('migration') is True:
                _, _, _, old, _ = self._export_plan(
                    info, desktop, tx['source'], tx['desktop_marker'], legacy=True)
                if previous != old['desktop_hash']:
                    raise ValueError('invalid legacy ownership hash')
            elif previous is not None and previous != spec['desktop_hash']:
                raise ValueError('invalid replacement hash')
        except (ValueError, TypeError, KeyError, AttributeError, configparser.Error, RuntimeError) as error:
            raise ExportConflict('Malformed export journal; launcher files were left untouched.') from error
        key = spec['key']
        repair_record = dict(info, desktop=desktop, exports=[])
        def conflict(message):
            return ExportConflict(message, key, repair_record, tx['id'])

        def destination_digest(destination):
            try:
                return self._export_digest(destination)
            except monitor.UnsafeExportFile as error:
                raise conflict(str(error)) from error

        if not source_verified:
            try:
                if self._export_container_id(info) != tx['container_id']:
                    raise RuntimeError('Pending export container changed.')
                if self._installed_version(info) != info.get('version'):
                    raise RuntimeError('Pending export package version could not be verified.')
                self._verify_export_source(info, desktop, executables)
                if self.enter(info, ['cat', '--', desktop]).decode() != tx['source']:
                    raise RuntimeError('Pending export package desktop changed.')
            except (OSError, ValueError, RuntimeError) as error:
                raise conflict(str(error)) from error
        current = destination_digest(path)
        record = self.registry.get(key, {})
        if current not in (previous, spec['desktop_hash']) or (
                previous is not None and current == previous and
                dict(path=str(path), sha256=previous) not in record.get('exports', [])):
            raise conflict('Launcher changed during recovery; back up and move it aside before retrying: '+str(path))
        for script, text in scripts.items():
            digest = destination_digest(script)
            if digest not in (None, expected[str(script)]) or (
                    digest is not None and not script.stat().st_mode & 0o100):
                raise conflict('Standalone launcher changed during recovery: '+str(script))
        for script, text in scripts.items():
            if destination_digest(script) is None:
                self._publish_export(script, text, None, 0o700)
        if current != spec['desktop_hash']:
            self._publish_export(path, output, current, 0o644)
        monitor.update_registry(key, spec)
        exports = [entry for entry in record.get('exports', []) if entry['path'] != str(path)]
        exports.append(dict(path=str(path), sha256=spec['desktop_hash']))
        self.registry[key] = dict(info, **{k: v for k, v in record.items() if k not in info})
        self.registry[key].update(status='installed', desktop=desktop, exports=exports)
        self.save()
        with monitor.export_directory(journal.parent) as directory:
            os.unlink(journal.name, dir_fd=directory)
            os.fsync(directory)
        return exports

    def _export(self, info, desktop):
        from launch_monitor import atomic_json
        self._resume_export()
        # Validate the identity before passing any arguments to the container.
        path, _, _, initial, _ = self._export_plan(info, desktop, '[Desktop Entry]\nExec=/placeholder\n')
        previous = self._export_digest(path)
        record = self.registry.get(initial['key'], {})
        previous_record = dict(path=str(path), sha256=previous)
        if previous is not None and previous_record not in record.get('exports', []):
            raise RuntimeError('An unrelated or modified launcher exists; back up and move it aside before retrying: '+str(path))
        container_id = self._export_container_id(info)
        self._verify_export_source(info, desktop, [])
        source = self.enter(info, ['cat', '--', desktop]).decode()
        if len(source) > 1048576:
            raise RuntimeError('Desktop entry is too large.')
        transaction = str(uuid.uuid4())
        if previous is not None:
            from launch_monitor import desktop_values, read_export_file
            transaction = desktop_values(read_export_file(path).decode()).get('X-AppInstall-ExportTransaction', '')
        path, output, scripts, spec, executables = self._export_plan(info, desktop, source, transaction)
        self._verify_export_source(info, desktop, executables)
        installed = self._installed_version(info)
        if installed != info.get('version'):
            raise RuntimeError(
                f"Installed package version could not be verified for export "
                f"(expected {info.get('version')!r}, read {installed or 'unavailable'!r}).")
        if self._export_container_id(info) != container_id:
            raise RuntimeError('Export container changed during verification.')
        migration = previous is not None and previous != spec['desktop_hash']
        if previous is not None and (not transaction or migration):
            _, _, legacy_scripts, legacy, _ = self._export_plan(
                info, desktop, source, transaction, legacy=True)
            if (not transaction or previous != legacy['desktop_hash']
                    or any(self._export_digest(script) != hashlib.sha256(text.encode()).hexdigest()
                           for script, text in legacy_scripts.items())):
                raise RuntimeError('Launcher needs replacement; back up and move it aside before retrying: '+str(path))
        expected = {str(p): hashlib.sha256(s.encode()).hexdigest() for p, s in scripts.items()}
        expected[str(path)] = spec['desktop_hash']
        extra = {'migration': True} if migration else {}
        atomic_json(self._export_journal, dict(id=str(uuid.uuid4()), state='prepared',
                    desktop_marker=transaction,
                    identity=info, container_id=container_id,
                    desktop=desktop, source=source, previous=previous,
                    expected=expected, **extra))
        return self._resume_export(source_verified=True)

    def uninstall(self,key, cleanup=()):
        import diagnostics_core
        cleanup = diagnostics_core.validate_cleanup(key, cleanup)
        info = self.registry[key]; info['status']='removing'; self.save()
        try:
            if info['kind'] == 'deb':
                self.enter(info,['sudo','apt-get','--assume-yes','remove',info['name']])
            else:
                self.enter(info,['sudo','dnf','--assumeyes','--setopt=clean_requirements_on_remove=False','remove',info['name']])
            # Legacy exports did not record reliable provenance for shared icons.
            for item in info.get('exports',[]):
                path = item['path']
                if any(path==other['path'] for otherkey,record in self.registry.items()
                       if otherkey!=key and isinstance(record, dict)
                       for other in record.get('icons',[])+record.get('exports',[])
                       if isinstance(other, dict) and 'path' in other):
                    continue
                p = Path(path)
                apps = Path(os.environ.get('XDG_DATA_HOME', Path.home()/'.local/share'))/'applications'
                if p.parent == apps and self._export_digest(p) == item['sha256']:
                    p.unlink()
            # Only verified per-app AppInstall launch history can be cleaned.
            # Containers can host multiple apps, and are never deleted here.
            for path in cleanup:
                if path not in diagnostics_core.allowed_cleanup_paths(key):
                    raise RuntimeError('Managed cleanup path changed during uninstall.')
                p = Path(path)
                if p.is_dir() and not p.is_symlink():
                    import shutil; shutil.rmtree(p)
            del self.registry[key]; self.save()
            import launch_monitor
            launch_monitor.update_registry(key,None)
            import desktop_shortcuts
            desktop_shortcuts.remove_shortcut_on_uninstall(key)
        except BaseException:
            info['status']='needs-repair'; self.save(); raise

    def launch(self,key):
        info = self.registry[key]
        if not info.get('exports'):
            raise RuntimeError('This package has no exported graphical application.')
        import diagnostics_core
        return diagnostics_core.open_application(key)

    def container_health(self, key):
        """Health report for one registered container app (deb/rpm).

        Returns a dict with per-check booleans, an issues list and a healthy
        flag. Every check degrades gracefully when podman/distrobox are
        unavailable — a missing binary never crashes the report.
        """
        info = self.registry[key]
        checks = {
            'container_exists': False,
            'container_responsive': False,
            'exports_intact': True,
        }
        issues = []

        found = subprocess.run(['podman','container','exists',info['container']],
                               env=ENV).returncode
        checks['container_exists'] = (found == 0)
        if not checks['container_exists']:
            issues.append('Container '+info['container']+' does not exist')

        if checks['container_exists']:
            try:
                result = subprocess.run(['distrobox','enter','--name',info['container'],
                                         '--no-tty','--','true'],
                                        env=ENV, capture_output=True, timeout=30)
                checks['container_responsive'] = (result.returncode == 0)
            except (subprocess.TimeoutExpired, OSError):
                checks['container_responsive'] = False
            if not checks['container_responsive']:
                issues.append('Container '+info['container']+' is not responding')

        # Exports intact: every recorded launcher still exists and matches hash.
        for entry in info.get('exports', []):
            path = Path(entry['path'])
            if not path.is_file():
                checks['exports_intact'] = False
                issues.append('Exported launcher missing: '+entry['path'])
                continue
            if hashlib.sha256(path.read_bytes()).hexdigest() != entry['sha256']:
                checks['exports_intact'] = False
                issues.append('Exported launcher modified: '+entry['path'])

        return dict(key=key, checks=checks, issues=issues, healthy=not issues)
