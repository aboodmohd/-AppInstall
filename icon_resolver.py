"""Shared, byte-validated icon resolution for installed app records.

The manager list, the desktop shortcuts and the widget details dialog all
need the same answer to "what is this app's real icon?". This module gives
it one safe implementation:

- Candidates come from the record itself — the recorded icon (a file path or
  a theme icon name), the theme icon name, and for Flatpak the application
  ID — in that priority order.
- A path candidate must be absolute, free of control characters, and must
  resolve (symbolic links included — Flatpak's export links are the common
  case) to a regular file inside an allowed metadata root whose bytes pass
  ``catalog_artwork.valid_icon_file``. Anything else is rejected, never
  rendered.
- A theme-name candidate is searched in the ``icons/<theme>/<size>/apps``
  trees of the XDG metadata roots, vector sizes first, bounded by the
  number of themes and sizes scanned.
- Custom install locations (an AppImage generation directory such as
  ``~/Applications/.appinstall-*``) are trusted only through the
  application's own recorded chain: a regular, non-symlink, user-owned
  manifest file naming an absolute, non-symlink, user-owned
  ``.appinstall-*`` generation directory (mirroring
  ``launch_monitor._managed_generation``, plus the ownership check). HOME
  and the install directory are never trusted broadly; byte validation and
  symlink containment apply inside a trusted generation exactly as
  everywhere else.
- Results (including misses) are cached in a bounded LRU keyed by candidate
  and root list, so repeated UI queries never re-scan the icon directories
  and the cache cannot grow without limit.

Nothing here executes packages or shells out; it only reads validated local
metadata.
"""
import json
import os
from collections import OrderedDict
from pathlib import Path
import re
import stat

import catalog_artwork
import package_meta
from package_meta import APPID_PATTERN

_CACHE_LIMIT = 256
_MAX_THEMES = 24
_IMAGE_SUFFIXES = ('.png', '.svg', '.xpm', '.webp')
_CONTROL_CHARS = re.compile(r'[\x00-\x1f\x7f]')
_SAFE_NAME = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.+-]*$')
_PREFERRED_SIZES = ('any', 'scalable')
_NUMERIC_SIZE = re.compile(r'^\d+x\d+$')
# AppInstall-managed AppImage generation directories carry this prefix
# (launch_monitor._managed_generation uses the same rule).
_GENERATION_PREFIX = '.appinstall-'
_MAX_MANIFEST_BYTES = 1024 * 1024

# Bounded LRU: candidate+roots -> resolved real path ('' on a miss).
_cache = OrderedDict()


def _roots():
    """Metadata roots searched for icons: the XDG data home, Flatpak's
    export trees, the system share trees, plus any XDG_DATA_DIRS entries."""
    roots = list(package_meta.metadata_roots())
    for entry in os.environ.get('XDG_DATA_DIRS', '').split(os.pathsep):
        if entry:
            path = Path(entry)
            if path not in roots:
                roots.append(path)
    return roots


def _allowed_targets():
    """Roots a resolved symbolic-link target may live in. The user data home
    contains ``~/.local/share/flatpak`` (user Flatpak app trees); the system
    Flatpak tree and share trees cover the rest."""
    candidates = [Path(os.environ.get('XDG_DATA_HOME',
                                      Path.home() / '.local/share')),
                  Path('/var/lib/flatpak'), Path('/usr/share'),
                  Path('/usr/local/share')]
    resolved = []
    for root in candidates:
        try:
            resolved.append(root.resolve())
        except OSError:
            continue
    return resolved


def _inside_any(path, roots):
    for root in roots:
        try:
            if path.is_relative_to(root):
                return True
        except (OSError, ValueError):
            continue
    return False


def _inside_allowed(path, extra_roots=()):
    if _inside_any(path, _allowed_targets()):
        return True
    return bool(extra_roots) and _inside_any(path, extra_roots)


def _resolve_file(value, extra_roots=()):
    """One absolute-path candidate -> its validated real path, or ''.

    Symbolic links are resolved to their real target first; the target must
    be a regular file inside an allowed root (or a generation root recorded
    for this very application) with valid icon bytes."""
    if not isinstance(value, str) or not value or _CONTROL_CHARS.search(value):
        return ''
    path = Path(value)
    if not path.is_absolute():
        return ''
    try:
        resolved = path.resolve(strict=True)
    except OSError:
        return ''
    if not resolved.is_file() or not _inside_allowed(resolved, extra_roots):
        return ''
    if not catalog_artwork.valid_icon_file(resolved):
        return ''
    return str(resolved)


def _raw_of(record):
    """The registry spec behind a record: the built record's ``raw``, or the
    spec itself when a caller passes one directly."""
    if not isinstance(record, dict):
        return {}
    raw = record.get('raw')
    return raw if isinstance(raw, dict) else record


def _verified_generation(value):
    """One recorded generation candidate -> its resolved real directory, or
    None.

    Mirrors launch_monitor._managed_generation and adds the ownership check
    this resolver requires: absolute, final component not a symbolic link,
    AppInstall generation naming, and a regular user-owned directory."""
    if not isinstance(value, str) or not value or _CONTROL_CHARS.search(value):
        return None
    try:
        path = Path(value)
        if (not path.is_absolute() or path.is_symlink()
                or not path.name.startswith(_GENERATION_PREFIX)):
            return None
        info = os.lstat(path)
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
            return None
        return path.resolve()
    except OSError:
        return None


def _manifest_generation(raw):
    """The generation recorded by the application's own manifest file.

    The manifest must be an absolute, regular, non-symlink, user-owned JSON
    file — ownership-verified evidence, never an arbitrary path."""
    manifest = raw.get('manifest')
    if not isinstance(manifest, str) or not manifest or _CONTROL_CHARS.search(manifest):
        return []
    try:
        path = Path(manifest)
        if not path.is_absolute() or path.is_symlink() or not path.is_file():
            return []
        info = os.lstat(path)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
            return []
        if info.st_size > _MAX_MANIFEST_BYTES:
            return []
        value = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError, TypeError):
        return []
    if not isinstance(value, dict):
        return []
    generation = value.get('generation')
    return [generation] if isinstance(generation, str) and generation else []


def record_generation_roots(record):
    """Resolved, ownership-verified AppInstall generation directories
    recorded for this application — the only custom-install-location trust
    this resolver grants (owner physical-test regression ed23c59: AppImages
    installed into ~/Applications/.appinstall-* lost their real icons).

    Candidates come from the record's own runtime fields or its manifest
    file; each must be an absolute, non-symlink, user-owned
    ``.appinstall-*`` directory. HOME and the install directory are never
    trusted broadly."""
    raw = _raw_of(record)
    candidates = []
    runtime = raw.get('runtime')
    if isinstance(runtime, dict):
        for key in ('generation', 'generation_path'):
            value = runtime.get(key)
            if isinstance(value, str) and value:
                candidates.append(value)
    candidates.extend(_manifest_generation(raw))
    roots = []
    for candidate in candidates:
        resolved = _verified_generation(candidate)
        if resolved is not None and resolved not in roots:
            roots.append(resolved)
    return roots


def _theme_sizes(theme_dir):
    """Preferred (vector) size directories first, then numeric sizes
    descending, so a scalable icon wins over a tiny bitmap."""
    try:
        entries = sorted(p.name for p in theme_dir.iterdir() if p.is_dir())
    except OSError:
        return []
    sizes = [name for name in _PREFERRED_SIZES if name in entries]
    sizes.extend(sorted(
        (name for name in entries if _NUMERIC_SIZE.match(name)),
        key=lambda name: tuple(int(part) for part in name.split('x')),
        reverse=True))
    return sizes


def _search_theme(name, extra_roots=()):
    if not _SAFE_NAME.fullmatch(name):
        return ''
    for root in _roots():
        icons = root / 'icons'
        try:
            themes = sorted(p.name for p in icons.iterdir() if p.is_dir())
        except OSError:
            continue
        for theme in themes[:_MAX_THEMES]:
            theme_dir = icons / theme
            for size in _theme_sizes(theme_dir):
                apps = theme_dir / size / 'apps'
                for suffix in _IMAGE_SUFFIXES:
                    resolved = _resolve_file(str(apps / (name + suffix)),
                                             extra_roots)
                    if resolved:
                        return resolved
    return ''


def _candidate(candidate, extra_roots=()):
    if '/' in candidate or candidate.lower().endswith(_IMAGE_SUFFIXES):
        return _resolve_file(candidate, extra_roots)
    return _search_theme(candidate, extra_roots)


def _cached(candidate, extra_roots=()):
    key = (candidate + '\0' + '|'.join(str(root) for root in _roots())
           + '\0' + '|'.join(str(root) for root in extra_roots))
    if key in _cache:
        _cache.move_to_end(key)
        return _cache[key]
    result = _candidate(candidate, extra_roots)
    _cache[key] = result
    while len(_cache) > _CACHE_LIMIT:
        _cache.popitem(last=False)
    return result


def resolve_icon(record):
    """The first valid icon for an app record, as an absolute real path.

    Priority: the recorded icon (path or theme name), the theme icon name,
    then — for Flatpak records — the application ID as an export/theme icon
    name. Returns '' when no valid icon exists; callers decide the fallback
    (letter avatar, themed generic, ...).
    """
    if not isinstance(record, dict):
        return ''
    candidates = []
    for field in ('icon', 'icon_name'):
        value = record.get(field) or ''
        if isinstance(value, str) and value and value not in candidates:
            candidates.append(value)
    if record.get('format') == 'flatpak':
        raw = record.get('raw') or {}
        key = record.get('key') or ''
        appid = raw.get('appid') or (
            key.rsplit(':', 1)[-1] if key.startswith('flatpak:') else '')
        if (isinstance(appid, str) and appid and APPID_PATTERN.fullmatch(appid)
                and appid not in candidates):
            candidates.append(appid)
    # Generation directories recorded by this application's own manifest are
    # the only trusted custom install locations.
    extra_roots = record_generation_roots(record)
    for candidate in candidates:
        resolved = _cached(candidate, extra_roots)
        if resolved:
            return resolved
    return ''


def valid_icon_source(value, record=None):
    """True when ``value`` is a recorded icon path with allowed, byte-valid
    content. Used to flag a genuinely broken icon path; theme icon names are
    not paths and are simply not valid sources here. ``record`` supplies the
    application's manifest-verified generation directories, the only trusted
    custom install locations."""
    if not isinstance(value, str) or not value:
        return False
    extra_roots = record_generation_roots(record) if record is not None else []
    return _resolve_file(value, extra_roots) != ''
