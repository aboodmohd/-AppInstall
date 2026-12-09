#!/usr/bin/env python3
"""Bounded, passive AppImage FUSE compatibility detection.

This module never executes an AppImage and never mounts anything. Presence of
/dev/fuse or libfuse alone is not treated as proof that FUSE works: the verdict
is always marked passive and unverified by execution. Genuine execution is
verified only in tests with trusted fixtures or when the user launches an
application they chose.

Verdicts:
  fuse2-compatible        all passive prerequisites for a type-2 runtime found
  fuse3-only              FUSE3 present, but the type-2 runtime needs FUSE2
  fuse2-library-missing   libfuse.so.2 not found
  fuse-device-missing     /dev/fuse does not exist
  fuse-device-inaccessible  /dev/fuse exists but cannot be opened read/write
  fuse-kernel-unsupported kernel has no fuse filesystem
  fusermount-missing      neither fusermount nor a usable helper found
  unsupported-runtime     the file is not a supported type-2 AppImage
  unknown                 detection was inconclusive

Strategies: fuse | extract | refuse.
"""
import argparse
import errno
import json
import os
from pathlib import Path
import re
import shutil
import sys

SCHEMA = 1
VERDICTS = (
    'fuse2-compatible', 'fuse3-only', 'fuse2-library-missing',
    'fuse-device-missing', 'fuse-device-inaccessible',
    'fuse-kernel-unsupported', 'fusermount-missing',
    'unsupported-runtime', 'unknown',
)
EXPLANATIONS = {
    'fuse2-compatible': 'FUSE 2 prerequisites are present. This is passive detection, '
                        'not proof that mounting works; a launch is still required.',
    'fuse3-only': 'Only FUSE 3 was found. Older type-2 runtimes need FUSE 2; a runtime '
                  'that bundles its own FUSE may still work. An extracted copy is the conservative choice.',
    'fuse2-library-missing': 'libfuse.so.2 was not found. Older type-2 runtimes need FUSE 2; '
                             'a runtime that bundles its own FUSE may still work. Install FUSE 2 '
                             '(fuse2 / libfuse2) or use an extracted copy.',
    'fuse-device-missing': '/dev/fuse is missing. FUSE mounting is unavailable; '
                           'an extracted copy can still run.',
    'fuse-device-inaccessible': '/dev/fuse exists but cannot be opened read/write. '
                                'Check permissions or group membership; an extracted copy can still run.',
    'fuse-kernel-unsupported': 'The kernel does not provide the fuse filesystem. '
                               'An extracted copy can still run.',
    'fusermount-missing': 'No fusermount helper was found. Install FUSE 2 or use an extracted copy.',
    'unsupported-runtime': 'This is not a supported type-2 AppImage; no execution strategy is offered.',
    'unknown': 'FUSE compatibility could not be determined. Try an extracted copy if extraction succeeds.',
}
EXTRACT_VERDICTS = {
    'fuse3-only', 'fuse2-library-missing', 'fuse-device-missing',
    'fuse-device-inaccessible', 'fuse-kernel-unsupported', 'fusermount-missing',
    'unknown',
}


def runtime_type(path):
    """Classify the AppImage runtime from its ELF header without executing it."""
    try:
        with open(path, 'rb') as stream:
            header = stream.read(12)
    except OSError:
        return 'unreadable'
    if header[:4] != b'\x7fELF':
        return 'not-elf'
    if header[8:10] != b'AI':
        return 'not-appimage'
    return {1: 'type1', 2: 'type2'}.get(header[10], 'unknown')


def _library_found(name):
    """Look for a shared library via ldconfig output or standard directories."""
    ldconfig = shutil.which('ldconfig')
    if ldconfig:
        try:
            import subprocess
            result = subprocess.run([ldconfig, '-p'], capture_output=True, text=True,
                                    timeout=10, check=False)
            if re.search(r'\b' + re.escape(name) + r'\b', result.stdout):
                return True
        except (OSError, subprocess.SubprocessError):
            pass
    patterns = ('usr/lib*/' + name + '*', 'usr/lib/*/' + name + '*',
                'lib*/' + name + '*', 'usr/local/lib*/' + name + '*')
    for pattern in patterns:
        try:
            if any(Path('/').glob(pattern)):
                return True
        except OSError:
            continue
    return False


def _device_state(path):
    try:
        fd = os.open(str(path), os.O_RDWR | getattr(os, 'O_CLOEXEC', 0))
    except PermissionError:
        return 'inaccessible'
    except OSError as error:
        if error.errno in (errno.EACCES, errno.EPERM):
            return 'inaccessible'
        return 'unusable'
    else:
        os.close(fd)
        return 'ok'


def _kernel_fuse():
    try:
        for line in Path('/proc/filesystems').read_text().splitlines():
            if line.split()[-1:] == ['fuse']:
                return True
    except OSError:
        pass
    return False


def facts():
    """Collect passive facts only. Every lookup degrades instead of raising."""
    device = Path('/dev/fuse')
    try:
        device_exists = device.exists()
    except OSError:
        device_exists = False
    state = _device_state(device) if device_exists else 'missing'
    fusermount = shutil.which('fusermount') or ''
    fusermount3 = shutil.which('fusermount3') or ''
    return {
        'device_path': str(device),
        'device_exists': device_exists,
        'device_state': state,
        'kernel_fuse': _kernel_fuse(),
        'fusermount': fusermount,
        'fusermount3': fusermount3,
        'helper_setuid': _setuid_helper(fusermount, fusermount3),
        'libfuse2': _library_found('libfuse.so.2'),
        # FUSE3 is libfuse3.so.3/.4; libfuse.so.3 does not exist.
        'libfuse3': _library_found('libfuse3.so'),
        'unprivileged_userns': _userns_fact(),
    }


def _setuid_helper(*paths):
    """True when a fusermount helper can open /dev/fuse for the user."""
    for path in paths:
        try:
            if path and os.stat(path).st_mode & 0o4000:
                return True
        except OSError:
            continue
    return False


def _userns_fact():
    value = ''
    for name in ('/proc/sys/kernel/unprivileged_userns_clone',
                 '/proc/sys/user/max_user_namespaces'):
        try:
            value = Path(name).read_text().strip() or value
        except OSError:
            continue
    return value


def _can_extract(path):
    if not shutil.which('unsquashfs'):
        return False
    try:
        from appimage_backend import squashfs_offset
        return squashfs_offset(path) is not None
    except (OSError, ValueError, ImportError):
        return False


def assess(path=None):
    """Return a passive compatibility assessment. Never executes the image."""
    info = facts()
    verdict = 'unknown'
    runtime = runtime_type(path) if path else ''
    if path and runtime != 'type2':
        verdict = 'unsupported-runtime'
    elif not info['device_exists']:
        verdict = 'fuse-device-missing'
    elif info['device_state'] != 'ok' and not (
            info['device_state'] == 'inaccessible' and info['helper_setuid']):
        # A setuid fusermount helper can open /dev/fuse on the user's behalf.
        verdict = 'fuse-device-inaccessible'
    elif not info['kernel_fuse']:
        verdict = 'fuse-kernel-unsupported'
    elif not info['libfuse2']:
        verdict = 'fuse3-only' if info['libfuse3'] and info['fusermount3'] else 'fuse2-library-missing'
    elif not (info['fusermount'] or info['fusermount3']):
        verdict = 'fusermount-missing'
    else:
        verdict = 'fuse2-compatible'

    strategy = 'fuse' if verdict == 'fuse2-compatible' else 'refuse'
    if strategy == 'refuse' and verdict in EXTRACT_VERDICTS and path and _can_extract(path):
        strategy = 'extract'
    return {
        'schema': SCHEMA,
        'verdict': verdict,
        'strategy': strategy,
        'compatible': verdict == 'fuse2-compatible',
        'passive': True,
        'verified_by_execution': False,
        'reason': EXPLANATIONS[verdict],
        'runtime_type': runtime,
        'appimage': str(path) if path else '',
        'facts': info,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('appimage', nargs='?', help='optional AppImage to inspect (never executed)')
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--json', action='store_true', help='machine-readable assessment')
    group.add_argument('--report', action='store_true', help='human-readable assessment')
    group.add_argument('--strategy', action='store_true', help='print fuse, extract or refuse')
    group.add_argument('--reason', action='store_true', help='print the explanation only')
    args = parser.parse_args(argv)
    path = Path(args.appimage) if args.appimage else None
    if path is not None and (path.is_symlink() or not path.is_file()):
        print('Not a regular AppImage file: ' + str(path), file=sys.stderr)
        return 3
    result = assess(path)
    if args.strategy:
        print(result['strategy'])
    elif args.reason:
        print(result['reason'])
    elif args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        print(f"FUSE verdict: {result['verdict']} (passive; execution not verified)")
        print(result['reason'])
        print('Recommended strategy: ' + result['strategy'])
        facts_text = result['facts']
        print('Device: {device_path} present={device_exists} state={device_state}; '
              'kernel={kernel_fuse}; libfuse2={libfuse2}; libfuse3={libfuse3}; '
              'fusermount={fusermount!r}'.format(**facts_text))
    return {'fuse': 0, 'extract': 2, 'refuse': 3}[result['strategy']]


if __name__ == '__main__':
    raise SystemExit(main())
