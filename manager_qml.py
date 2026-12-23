#!/usr/bin/env python3
"""QML prototype of the My Applications manager screen.

Prototype only — the widgets manager window (manager.py ManagerWindow) stays
the shipping UI until this design is accepted. This entry point rebuilds the
same screen in Qt Quick on top of the existing backend: every action routes
through the normal manager entry points (load_inventory, open_app,
uninstall_app, reinstall_app, update_app, settings, BatchQueueDialog,
UninstallDialog, AppDetailsDialog, HealthDialog), never through a copy.

Run with:  python3 manager_qml.py
"""
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path

from qt_compat import QtCore, QtGui, QtWidgets

try:
    from PySide6 import QtQml, QtQuick
except ModuleNotFoundError as error:
    if error.name != "PySide6":
        raise
    from PyQt6 import QtQml, QtQuick  # type: ignore
    # Keep the QML declarations compatible with the distro's PyQt6 binding.
    QtCore.Signal = QtCore.pyqtSignal
    QtCore.Slot = QtCore.pyqtSlot
    QtCore.Property = QtCore.pyqtProperty

import manager
import settings
import install_mode
from lazy_imports import lazy as _lazy

# Deferred until first catalog/update use: keeps --smoke and early-exit paths
# from paying the full backend import chain.
flathub_catalog = _lazy('flathub_catalog', globals())
repository_catalog = _lazy('repository_catalog', globals())
catalog_metadata = _lazy('catalog_metadata', globals())
catalog_artwork = _lazy('catalog_artwork', globals())
catalog_browse = _lazy('catalog_browse', globals())
update_engine = _lazy('update_engine', globals())
repository_upgrades = _lazy('repository_upgrades', globals())
appimage_updates = _lazy('appimage_updates', globals())

QML_DIR = Path(__file__).resolve().with_name('manager_ui')


def _free_on_close(dialog):
    """GUI-F10: a modeless dialog parented to the anchor is otherwise kept
    alive for the whole window lifetime, leaking one widget tree per open.
    Free it as soon as the user closes it."""
    dialog.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose, True)
    return dialog


def update_process_command(helper, args):
    """Run helper in its own process group on POSIX so timeout can kill children."""
    helper = Path(helper)
    if os.name == 'posix' and shutil.which('setsid'):
        setsid = shutil.which('setsid')
        if helper.suffix == '.py':
            return setsid, [sys.executable, str(helper), *args]
        return setsid, ['/usr/bin/bash', str(helper), *args]
    if helper.suffix == '.py':
        return sys.executable, [str(helper), *args]
    return '/usr/bin/bash', [str(helper), *args]


def terminate_update_tree(process):
    """Kill the helper and its descendants, never the desktop process group."""
    pid = getattr(process, 'processId', lambda: 0)()
    if os.name == 'posix' and pid:
        try:
            pgid = os.getpgid(pid)
            if pgid and pgid != os.getpgrp():
                os.killpg(pgid, signal.SIGKILL)
                return
        except (OSError, AttributeError):
            pass
    process.kill()


def isolated_command(executable, args):
    """GUI-F21: hand QProcess a command that runs in its own session/process
    group when ``setsid`` is available. The child then leads a process group
    distinct from the AppInstall desktop group, so cancellation or shutdown can
    terminate the whole subtree (flatpak and any helpers it spawns) without ever
    signalling the desktop process group. Returns ``(executable, args)``."""
    args = list(args)
    if os.name == 'posix':
        setsid = shutil.which('setsid')
        if setsid:
            return setsid, [executable, *args]
    return executable, args


def terminate_process_tree(process, *, grace_ms=1500, term=signal.SIGTERM):
    """GUI-F21: terminate a subprocess and its descendants gracefully.

    Signals the process's OWN process group with ``term`` (SIGTERM by default)
    so a package-manager transaction gets a chance to clean up, then escalates
    to SIGKILL if it is still running after ``grace_ms``. The escalation is
    scheduled on the event loop, so the GUI is never blocked. The desktop
    process group is never signalled; when the group cannot be determined the
    process itself is killed directly. Returns True when a group was signalled.
    """
    pid = getattr(process, 'processId', lambda: 0)()
    if os.name == 'posix' and pid:
        try:
            pgid = os.getpgid(pid)
        except OSError:
            pgid = 0
        if pgid and pgid != os.getpgrp():
            try:
                os.killpg(pgid, term)
            except OSError:
                return False

            def escalate():
                try:
                    running = (process.state() !=
                               QtCore.QProcess.ProcessState.NotRunning)
                except (AttributeError, RuntimeError):
                    running = False
                if running:
                    try:
                        os.killpg(pgid, signal.SIGKILL)
                    except OSError:
                        pass

            QtCore.QTimer.singleShot(grace_ms, escalate)
            return True
    process.kill()
    return False


def _reap_process(process, *, grace_ms=700):
    """GUI-F21 (shutdown path): blocking SIGTERM→SIGKILL of a process's own
    group. Used when the app is exiting, so there is no event loop to run an
    async escalation; a bounded wait gives the transaction a moment to wind down
    before the hard kill. Never signals the desktop process group."""
    pid = getattr(process, 'processId', lambda: 0)()
    if os.name == 'posix' and pid:
        try:
            pgid = os.getpgid(pid)
        except OSError:
            pgid = 0
        if pgid and pgid != os.getpgrp():
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try:
                    os.killpg(pgid, sig)
                except OSError:
                    return
                if process.waitForFinished(grace_ms):
                    return
            return
    process.kill()
    process.waitForFinished(grace_ms)


def classify_self_update_error(output):
    return update_engine.classify_update_failure(output)

def find_update_helper():
    """Locate the AppInstall self-updater for this kind of checkout.

    Native packages ship appinstall-installer next to this module; a source
    checkout only has install.sh (same --desktop-check/--desktop-update
    protocol). Never resolve an updater from PATH. Return the adjacent
    candidate even when missing so callers can disable update UI.
    """
    here = Path(__file__).resolve().parent
    # A verified native package always owns its updater, even when a stale
    # user-level launcher or source modules are still present.
    if install_mode.native_installation():
        native = install_mode.packaged_helper()
        if native is not None:
            return native
    adjacent = here / 'appinstall-installer'
    if adjacent.is_file():
        return adjacent
    portable = here / 'portable_update.py'
    user_data = Path(os.environ.get(
        'XDG_DATA_HOME', Path.home() / '.local/share')) / 'appinstall'
    if here.resolve() == user_data.resolve() and portable.is_file():
        return portable
    local = here / 'install.sh'
    if local.is_file():
        return local
    return adjacent


RELEASE_NOTES_PATH = Path('/usr/share/abood-appinstall/RELEASE_NOTES.md')


def release_notes(tag):
    """What's new text for a freshly installed tag: the packaged release
    notes when present, otherwise the GitHub release URL."""
    try:
        return RELEASE_NOTES_PATH.read_text(encoding='utf-8')
    except (OSError, UnicodeError):
        return 'https://github.com/aboodmohd/-AppInstall/releases/tag/' + tag



# ── status presentation ────────────────────────────────────────────────────

STATUS_LABELS = {
    manager.STATUS_INSTALLED: 'Installed',
    manager.STATUS_NEEDS_REPAIR: 'Needs repair',
    manager.STATUS_MISSING: 'Files missing',
    manager.STATUS_STALE: 'Stale record',
    manager.STATUS_CORRUPTED: 'Corrupted',
    manager.STATUS_UNKNOWN: 'Unknown',
}

STATUS_TONES = {
    manager.STATUS_INSTALLED: 'success',
    manager.STATUS_NEEDS_REPAIR: 'warning',
    manager.STATUS_MISSING: 'danger',
    manager.STATUS_STALE: 'neutral',
    manager.STATUS_CORRUPTED: 'danger',
    manager.STATUS_UNKNOWN: 'neutral',
}


class AppModel(QtCore.QAbstractListModel):
    """Installed apps for the QML list, reusing manager's record shape."""

    KeyRole = QtCore.Qt.ItemDataRole.UserRole + 1
    NameRole = QtCore.Qt.ItemDataRole.UserRole + 2
    FormatRole = QtCore.Qt.ItemDataRole.UserRole + 3
    FormatLabelRole = QtCore.Qt.ItemDataRole.UserRole + 4
    VersionRole = QtCore.Qt.ItemDataRole.UserRole + 5
    ContainerRole = QtCore.Qt.ItemDataRole.UserRole + 6
    SizeTextRole = QtCore.Qt.ItemDataRole.UserRole + 7
    StatusRole = QtCore.Qt.ItemDataRole.UserRole + 8
    StatusLabelRole = QtCore.Qt.ItemDataRole.UserRole + 9
    StatusToneRole = QtCore.Qt.ItemDataRole.UserRole + 10
    ProblemsRole = QtCore.Qt.ItemDataRole.UserRole + 11
    PinnedRole = QtCore.Qt.ItemDataRole.UserRole + 12
    IconUrlRole = QtCore.Qt.ItemDataRole.UserRole + 13
    InitialRole = QtCore.Qt.ItemDataRole.UserRole + 14
    CanOpenRole = QtCore.Qt.ItemDataRole.UserRole + 15
    CanUninstallRole = QtCore.Qt.ItemDataRole.UserRole + 16
    CanUpdateRole = QtCore.Qt.ItemDataRole.UserRole + 17
    IsContainerRole = QtCore.Qt.ItemDataRole.UserRole + 18
    LastLaunchRole = QtCore.Qt.ItemDataRole.UserRole + 19
    DescriptionRole = QtCore.Qt.ItemDataRole.UserRole + 20
    LibrarySectionRole = QtCore.Qt.ItemDataRole.UserRole + 21
    HasStandaloneLauncherRole = QtCore.Qt.ItemDataRole.UserRole + 22
    CanForgetRole = QtCore.Qt.ItemDataRole.UserRole + 23
    CanAddShortcutRole = QtCore.Qt.ItemDataRole.UserRole + 24
    HasDesktopShortcutRole = QtCore.Qt.ItemDataRole.UserRole + 25

    def __init__(self, parent=None):
        super().__init__(parent)
        self._inventory = []
        self._rows = []
        self._favorites = set(settings.read().get('favorites', []))
        self._search = ''
        self._format = None
        self._status = None
        self._sort_key = 'name-asc'
        self._group_library = False
        self._attention_keys = set()
        # GUI-F6/F7: per-app derived facts that require disk I/O (icon
        # resolution, size scan, launcher/shortcut existence). Computed lazily
        # and memoised per app key; cleared only when the inventory changes, so
        # keystroke-driven refilters never touch the filesystem again.
        self._derived_cache = {}

    countChanged = QtCore.Signal()

    @QtCore.Property(int, notify=countChanged)
    def count(self):
        return len(self._rows)

    @QtCore.Property(int, notify=countChanged)
    def attentionCount(self):
        return len(self._attention_keys)

    def roleNames(self):
        return {
            self.KeyRole: b'key',
            self.NameRole: b'name',
            self.FormatRole: b'format',
            self.FormatLabelRole: b'formatLabel',
            self.VersionRole: b'version',
            self.ContainerRole: b'container',
            self.SizeTextRole: b'sizeText',
            self.StatusRole: b'status',
            self.StatusLabelRole: b'statusLabel',
            self.StatusToneRole: b'statusTone',
            self.ProblemsRole: b'problems',
            self.PinnedRole: b'pinned',
            self.IconUrlRole: b'iconUrl',
            self.InitialRole: b'initial',
            self.CanOpenRole: b'canOpen',
            self.CanUninstallRole: b'canUninstall',
            self.CanUpdateRole: b'canUpdate',
            self.IsContainerRole: b'isContainer',
            self.LastLaunchRole: b'lastLaunch',
            self.DescriptionRole: b'description',
            self.LibrarySectionRole: b'librarySection',
            self.HasStandaloneLauncherRole: b'hasStandaloneLauncher',
            self.CanForgetRole: b'canForget',
            self.CanAddShortcutRole: b'canAddShortcut',
            self.HasDesktopShortcutRole: b'hasDesktopShortcut',
        }

    def _launcher_fact(self, app):
        """Launcher existence for one app, memoised on its own (GUI-F7).

        Grouping only needs this fact, so it is cached separately from the
        heavier icon/size/shortcut facts to keep a grouped refilter from
        forcing unrelated disk work on every app.
        """
        key = app['key']
        cache = self._derived_cache.setdefault(key, {})
        if 'launcher_exists' not in cache:
            cache['launcher_exists'] = manager._launcher_exists(app, key)
        return cache['launcher_exists']

    def _derived_for(self, app):
        """Disk-backed facts for one app, memoised per app key (GUI-F6/F7)."""
        key = app['key']
        cache = self._derived_cache.setdefault(key, {})
        if 'size_text' not in cache:
            import desktop_shortcuts
            import icon_resolver
            raw = app.get('raw') or {}
            launcher = raw.get('standalone_launcher') or ''
            icon_path = icon_resolver.resolve_icon(app)
            cache['size_text'] = manager.format_size(manager.app_disk_usage(app))
            cache['icon_url'] = ('file://' + icon_path) if icon_path else ''
            cache['has_standalone_launcher'] = bool(launcher) and Path(launcher).is_file()
            cache['can_add_shortcut'] = desktop_shortcuts.can_add_shortcut(app)
        return cache

    def rowCount(self, parent=QtCore.QModelIndex()):
        return 0 if parent.isValid() else len(self._rows)

    def data(self, index, role=QtCore.Qt.ItemDataRole.DisplayRole):
        row = self._rows[index.row()] if index.isValid() else None
        if row is None:
            return None
        app, pinned = row
        if role == self.KeyRole:
            return app['key']
        if role == self.NameRole:
            return app['name']
        if role == self.FormatRole:
            return app['format']
        if role == self.FormatLabelRole:
            return manager.FORMAT_LABELS.get(app['format'], app['format'])
        if role == self.VersionRole:
            return app['version'] or ''
        if role == self.ContainerRole:
            return app.get('container') or ''
        if role == self.SizeTextRole:
            return self._derived_for(app)['size_text']
        if role == self.StatusRole:
            return app['status']
        if role == self.StatusLabelRole:
            return STATUS_LABELS.get(app['status'], app['status'])
        if role == self.StatusToneRole:
            return STATUS_TONES.get(app['status'], 'neutral')
        if role == self.ProblemsRole:
            return '; '.join(app.get('problems') or [])
        if role == self.PinnedRole:
            return pinned
        if role == self.IconUrlRole:
            # The shared resolver validates the bytes, resolves Flatpak
            # export symlinks to their real target and searches icon themes,
            # so a real icon is published whenever one genuinely exists.
            # Unresolvable icons stay empty and the QML letter-avatar
            # fallback is used instead. Memoised per app (GUI-F6).
            return self._derived_for(app)['icon_url']
        if role == self.InitialRole:
            name = app['name'] or '?'
            return name[0].upper()
        if role == self.CanOpenRole:
            return app['format'] in ('appimage', 'flatpak', 'deb', 'rpm') \
                and self._launcher_fact(app)
        if role == self.CanUninstallRole:
            return manager.can_uninstall(app)
        if role == self.CanUpdateRole:
            return manager.can_update(app)
        if role == self.IsContainerRole:
            return app['format'] in ('deb', 'rpm')
        if role == self.LastLaunchRole:
            last = app.get('last_launch') or {}
            return str(last.get('started') or '')
        if role == self.DescriptionRole:
            return app.get('description') or ''
        if role == self.LibrarySectionRole:
            return ('attention' if app['key'] in self._attention_keys else 'installed') \
                if self._group_library and self._status is None else ''
        if role == self.HasStandaloneLauncherRole:
            return self._derived_for(app)['has_standalone_launcher']
        if role == self.CanAddShortcutRole:
            # Eligibility is a safely launchable target (standalone launcher
            # or a validated native Flatpak Exec), never icon availability.
            return self._derived_for(app)['can_add_shortcut']
        if role == self.HasDesktopShortcutRole:
            # Deliberately live, not memoised: a desktop shortcut can be added
            # or removed out of band, and that never triggers an inventory
            # refresh, so the cached value would go stale.
            import desktop_shortcuts
            return desktop_shortcuts.has_shortcut(app['key'])
        if role == self.CanForgetRole:
            return manager.can_forget(app)
        return None

    def app_record(self, key):
        """The underlying app dict for bridge actions (normal record shape)."""
        for app, _pinned in self._rows:
            if app['key'] == key:
                return app
        for app in self._inventory:
            if app['key'] == key:
                return app
        raise KeyError(key)

    def refresh_inventory(self, inventory):
        self._inventory = list(inventory)
        # New inventory invalidates every memoised disk-derived fact (GUI-F6).
        self._derived_cache.clear()
        self.refilter()

    def set_favorites(self, favorites):
        self._favorites = set(favorites)
        self.refilter()

    # ── filter/sort slots (called from QML controls) ─────────────────────

    @QtCore.Slot(str)
    def setSearch(self, text):
        # GUI-F7: the per-keystroke filesystem cost is gone because launcher /
        # icon / size facts are memoised per app (_derived_for), so a refilter
        # triggered by typing no longer re-scans the disk.
        self._search = text.strip().casefold()
        self.refilter()

    @QtCore.Slot(str)
    def setFormatFilter(self, fmt):
        self._format = None if fmt == 'all' else fmt
        self.refilter()

    @QtCore.Slot(str)
    def setStatusFilter(self, status):
        self._status = None if status == 'all' else status
        self.refilter()

    @QtCore.Slot(str)
    def setSort(self, sort_key):
        self._sort_key = sort_key or 'name-asc'
        self.refilter()

    @QtCore.Slot()
    def groupLibrary(self):
        self._group_library = True
        self.refilter()

    def _needs_attention(self, app):
        # Launcher existence is memoised on its own (GUI-F7), so grouping over
        # a large library neither re-scans the filesystem on every refilter nor
        # forces unrelated icon/size work.
        return app['status'] != 'installed' or not self._launcher_fact(app)

    def refilter(self):
        self.beginResetModel()
        text = self._search
        result = []
        for app in self._inventory:
            if self._format is not None and app['format'] != self._format:
                continue
            if self._status is not None and app['status'] != self._status:
                continue
            if text and text not in app['name'].casefold() and text not in app['key'].casefold():
                continue
            result.append(app)
        ordered = self._sorted(result)
        self._attention_keys = set()
        if self._group_library and self._status is None:
            self._attention_keys = {app['key'] for app in ordered if self._needs_attention(app)}
            ordered = sorted(ordered, key=lambda app: app['key'] in self._attention_keys)
        self._rows = [(app, app['key'] in self._favorites) for app in ordered]
        self.endResetModel()
        self.countChanged.emit()

    def _sorted(self, apps):
        """Same ordering semantics as ManagerWindow._sorted: favorites first."""
        def base(app):
            return app['name'].casefold()
        if self._sort_key == 'name-desc':
            ordered = sorted(apps, key=base, reverse=True)
        elif self._sort_key == 'recent':
            def stamp(app):
                last = app.get('last_launch') or {}
                return last.get('started') or ''
            ordered = sorted(apps, key=stamp, reverse=True)
        elif self._sort_key == 'size':
            def bulk(app):
                size = manager.app_disk_usage(app)
                return (size is None, -(size or 0))
            ordered = sorted(apps, key=bulk)
        else:
            ordered = sorted(apps, key=base)
        pinned = [app for app in ordered if app['key'] in self._favorites]
        rest = [app for app in ordered if app['key'] not in self._favorites]
        return pinned + rest


class CatalogModel(QtCore.QAbstractListModel):
    """Flathub search results, separate from the installed-app inventory."""

    AppIdRole = QtCore.Qt.ItemDataRole.UserRole + 1
    NameRole = QtCore.Qt.ItemDataRole.UserRole + 2
    SummaryRole = QtCore.Qt.ItemDataRole.UserRole + 3
    IconRole = QtCore.Qt.ItemDataRole.UserRole + 4
    CategoryRole = QtCore.Qt.ItemDataRole.UserRole + 5
    ManagedRole = QtCore.Qt.ItemDataRole.UserRole + 6
    SourceRole = QtCore.Qt.ItemDataRole.UserRole + 7
    InstallUrlRole = QtCore.Qt.ItemDataRole.UserRole + 8
    DeveloperRole = QtCore.Qt.ItemDataRole.UserRole + 9
    VersionRole = QtCore.Qt.ItemDataRole.UserRole + 10
    LicenseRole = QtCore.Qt.ItemDataRole.UserRole + 11
    HomepageRole = QtCore.Qt.ItemDataRole.UserRole + 12
    ComponentRole = QtCore.Qt.ItemDataRole.UserRole + 13
    ProviderKeyRole = QtCore.Qt.ItemDataRole.UserRole + 14
    countChanged = QtCore.Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows = []
        self._managed = set()
        self._managed_packages = set()

    @QtCore.Property(int, notify=countChanged)
    def count(self):
        return len(self._rows)

    def roleNames(self):
        return {
            self.AppIdRole: b'appId',
            self.NameRole: b'name',
            self.SummaryRole: b'summary',
            self.IconRole: b'iconUrl',
            self.CategoryRole: b'category',
            self.ManagedRole: b'managed',
            self.SourceRole: b'source',
            self.InstallUrlRole: b'installUrl',
            self.DeveloperRole: b'developer',
            self.VersionRole: b'version',
            self.LicenseRole: b'license',
            self.HomepageRole: b'homepage',
            self.ComponentRole: b'componentId',
            self.ProviderKeyRole: b'providerKey',
        }

    def rowCount(self, parent=QtCore.QModelIndex()):
        return 0 if parent.isValid() else len(self._rows)

    def data(self, index, role=QtCore.Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or index.row() >= len(self._rows):
            return None
        row = self._rows[index.row()]
        # GUI-F18: return the requested role directly instead of building the
        # full role dictionary on every query. The QML delegate asks for each
        # role per row per paint, so the old build-then-get allocated a 15-key
        # dict per role query; this returns the scalar with no intermediate.
        if role == self.AppIdRole:
            return row['appId']
        if role == self.NameRole:
            return row['name']
        if role == self.SummaryRole:
            return row['summary']
        # Never feed unbounded remote metadata links directly to Qt Quick.
        # The worker replaces them with verified user-local bitmap files.
        if role == self.IconRole:
            return row.get('cachedIconUrl', '')
        if role == self.CategoryRole:
            return row['category']
        if role == self.ManagedRole:
            if row.get('source', 'Flatpak') == 'Flatpak':
                return row['appId'] in self._managed
            return (row.get('source'), row['appId']) in self._managed_packages
        if role == self.SourceRole:
            return row.get('source', 'Flatpak')
        if role == self.InstallUrlRole:
            return row.get('installUrl', '')
        if role == self.DeveloperRole:
            return row.get('developer', '')
        if role == self.VersionRole:
            return row.get('version', '')
        if role == self.LicenseRole:
            return row.get('license', '')
        if role == self.HomepageRole:
            return row.get('homepage', '')
        if role == self.ComponentRole:
            return row.get('componentId', '')
        if role == self.ProviderKeyRole:
            return row.get('providerKey', '')
        return None

    def replace(self, rows):
        self.beginResetModel()
        self._rows = list(rows)
        self.endResetModel()
        self.countChanged.emit()

    def append(self, rows):
        if not rows:
            return
        start = len(self._rows)
        self.beginInsertRows(QtCore.QModelIndex(), start, start + len(rows) - 1)
        self._rows.extend(rows)
        self.endInsertRows()
        self.countChanged.emit()

    def apply_icons(self, icons):
        """Preserve source URLs for caching; never display raw network links."""
        for index, row in enumerate(self._rows):
            icon = icons.get(row['appId'])
            if icon and icon != row.get('iconUrl', ''):
                row['iconUrl'] = icon

    def apply_metadata(self, metadata):
        """Update visible metadata only. Package install identity is immutable."""
        fields = ('name', 'summary', 'developer', 'version', 'license',
                  'homepage', 'category', 'componentId', 'iconUrl')
        for index, row in enumerate(self._rows):
            values = metadata.get(row['appId'], {})
            if not isinstance(values, dict):
                continue
            changed = False
            for field in fields:
                value = values.get(field)
                if isinstance(value, str) and value and value != row.get(field):
                    row[field] = value
                    changed = True
            if changed:
                item = self.index(index, 0)
                self.dataChanged.emit(item, item)

    def apply_artwork(self, cached):
        """Accept only local cached icons, never arbitrary remote image URLs."""
        for index, row in enumerate(self._rows):
            uri = cached.get(row['appId'], '')
            if isinstance(uri, str) and uri.startswith('file:///'):
                row['cachedIconUrl'] = uri
                item = self.index(index, 0)
                self.dataChanged.emit(item, item, [self.IconRole])

    def set_managed(self, inventory):
        managed = {app['key'].split(':', 1)[-1] for app in inventory
                   if app['format'] == 'flatpak' and app['key'].startswith('flatpak:')}
        managed_packages = {
            (app['format'].upper(), app['key'].split(':', 1)[-1])
            for app in inventory
            if app['format'] in ('deb', 'rpm')
            and app['key'].startswith(app['format'] + ':')
        }
        if managed != self._managed or managed_packages != self._managed_packages:
            self._managed = managed
            self._managed_packages = managed_packages
            if self._rows:
                self.dataChanged.emit(self.index(0, 0),
                                      self.index(len(self._rows) - 1, 0),
                                      [self.ManagedRole])


class CatalogWorker(QtCore.QThread):
    """Network requests run exclusively off the Qt/UI thread."""

    ready = QtCore.Signal(str, list)
    iconsReady = QtCore.Signal(str, str, dict)
    metadataReady = QtCore.Signal(str, str, dict)
    artworkReady = QtCore.Signal(str, str, dict)
    failed = QtCore.Signal(str, str)

    setup_required = QtCore.Signal(str)

    def __init__(self, query, source="Flatpak", parent=None, initialize=False):
        super().__init__(parent)
        self.query = query
        self.source = source
        self.initializing = initialize

    def run(self):
        # GUI-F15: cooperative cancellation is checked before every phase so a
        # shutdown or superseding search stops the worker between phases instead
        # of running the whole pipeline. A single in-flight network call cannot
        # be aborted mid-request, but it is bounded by its own timeout and no
        # NEW phase begins once interruption is requested.
        try:
            if self.isInterruptionRequested():
                return
            if self.source in ("DEB", "RPM"):
                kind = repository_catalog.kind_for(self.source)
                if self.initializing:
                    repository_catalog.prepare(
                        kind, cancelled=self.isInterruptionRequested)
                if not repository_catalog.ready(kind):
                    raise repository_catalog.CatalogNotReady("Repository not prepared.")
                results = (repository_catalog.search(
                               kind, self.query, cancelled=self.isInterruptionRequested)
                           if self.query else repository_catalog.browse(
                               kind, cancelled=self.isInterruptionRequested))
            elif self.source == "AppImage":
                results = (flathub_catalog.appimage_search(self.query)
                           if self.query else flathub_catalog.appimage_browse())
            else:
                results = (flathub_catalog.search(self.query)
                           if self.query else flathub_catalog.popular())
            if self.isInterruptionRequested():
                return
            # Normalize source-qualified identity and safe known fields.
            # Cards show immediately; optional metadata and icon downloads
            # follow off the GUI thread without changing install provenance.
            results = catalog_metadata.normalize_rows(results)
            self.ready.emit(self.query, results)
            if self.isInterruptionRequested() or not results:
                return
            hydrated = [dict(row) for row in results]
            if self.source in ("DEB", "RPM"):
                metadata = catalog_metadata.repo_enrichment(
                    repository_catalog.kind_for(self.source), results)
                if self.isInterruptionRequested():
                    return
                if metadata:
                    self.metadataReady.emit(self.query, self.source, metadata)
                    for row in hydrated:
                        patch = metadata.get(row['appId'])
                        if patch:
                            row.update({k: v for k, v in patch.items() if v})
                # Debian's package-specific generator HTML is an optional
                # fallback. Never reuse its artwork for Fedora packages.
                if self.source == "DEB":
                    if self.isInterruptionRequested():
                        return
                    icons = repository_catalog.icons_for_results(
                        [row for row in hydrated if not row.get("iconUrl")])
                    if self.isInterruptionRequested():
                        return
                    if icons:
                        self.iconsReady.emit(self.query, self.source, icons)
                        for row in hydrated:
                            if row['appId'] in icons and not row.get('iconUrl'):
                                row['iconUrl'] = icons[row['appId']]
            if self.isInterruptionRequested():
                return
            cached = catalog_artwork.cache_results(hydrated)
            if cached and not self.isInterruptionRequested():
                self.artworkReady.emit(self.query, self.source, cached)
        except repository_catalog.CatalogNotReady:
            self.setup_required.emit(self.source)
        except (flathub_catalog.CatalogError, ValueError) as error:
            self.failed.emit(self.query, str(error))
        except Exception as error:
            if self.isInterruptionRequested():
                # The DEB/RPM query was killed mid-flight by a shutdown or a
                # superseding search (cancellation raises RuntimeError). That is
                # an intentional stop, not a failure — stay quiet.
                return
            self.failed.emit(self.query, 'Flathub search failed: ' + str(error))


class UpdateModel(QtCore.QAbstractListModel):
    """Result rows for the separate installed-app Updates page."""

    KeyRole = QtCore.Qt.ItemDataRole.UserRole + 1
    NameRole = QtCore.Qt.ItemDataRole.UserRole + 2
    FormatRole = QtCore.Qt.ItemDataRole.UserRole + 3
    StateRole = QtCore.Qt.ItemDataRole.UserRole + 4
    CurrentRole = QtCore.Qt.ItemDataRole.UserRole + 5
    AvailableRole = QtCore.Qt.ItemDataRole.UserRole + 6
    OriginRole = QtCore.Qt.ItemDataRole.UserRole + 7
    ReasonRole = QtCore.Qt.ItemDataRole.UserRole + 8
    ActionableRole = QtCore.Qt.ItemDataRole.UserRole + 9
    ReferenceRole = QtCore.Qt.ItemDataRole.UserRole + 10
    countChanged = QtCore.Signal()
    availableCountChanged = QtCore.Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._all = []
        self._rows = []
        self._filter = "all"

    @QtCore.Property(int, notify=countChanged)
    def count(self):
        return len(self._rows)

    @QtCore.Property(int, notify=availableCountChanged)
    def availableCount(self):
        return sum(row["candidate"].state == update_engine.AVAILABLE for row in self._all)

    @QtCore.Property(int, notify=availableCountChanged)
    def manualCount(self):
        return sum(row["candidate"].state in (update_engine.MANUAL_REQUIRED,
                                              update_engine.UNSUPPORTED)
                   and row["app"].get("status", "installed") == "installed"
                   for row in self._all)

    @QtCore.Property(int, notify=availableCountChanged)
    def attentionCount(self):
        return sum(row["candidate"].state == update_engine.ERROR
                   or row["app"].get("status", "installed") != "installed"
                   for row in self._all)

    def roleNames(self):
        return {
            self.KeyRole: b"key", self.NameRole: b"name",
            self.FormatRole: b"format", self.StateRole: b"updateState",
            self.CurrentRole: b"currentVersion", self.AvailableRole: b"availableVersion",
            self.OriginRole: b"origin", self.ReasonRole: b"reason",
            self.ActionableRole: b"actionable", self.ReferenceRole: b"reference",
        }

    def rowCount(self, parent=QtCore.QModelIndex()):
        return 0 if parent.isValid() else len(self._rows)

    def data(self, index, role=QtCore.Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self._rows):
            return None
        row = self._rows[index.row()]
        candidate = row["candidate"]
        app = row["app"]
        return {
            self.KeyRole: candidate.key,
            self.NameRole: str(app.get("name") or candidate.key),
            self.FormatRole: candidate.format.upper() if candidate.format != "appimage" else "AppImage",
            self.StateRole: candidate.state,
            self.CurrentRole: candidate.installed_version or "Unknown",
            self.AvailableRole: candidate.available_version or "—",
            self.OriginRole: candidate.source or "Local file / unknown source",
            self.ReasonRole: candidate.reason,
            self.ActionableRole: bool(
                candidate.state == update_engine.AVAILABLE
                and candidate.requires_review
                and (
                    (candidate.format == "flatpak"
                     and candidate.reference and candidate.available_revision)
                    or (candidate.format == "deb"
                        and candidate.mechanism == "apt-repository")
                    or (candidate.format == "rpm"
                        and candidate.mechanism == "dnf-repository")
                    or (candidate.format == "appimage"
                        and candidate.mechanism == "appimage-zsync"
                        and candidate.reference
                        and update_engine.COMMIT_RE.fullmatch(
                            candidate.installed_revision))
                )),
            self.ReferenceRole: candidate.reference,
        }.get(role)

    def replace_results(self, apps, candidates):
        by_key = {app.get("key"): app for app in apps}
        self._all = [
            {"app": by_key[c.key], "candidate": c}
            for c in candidates if c.key in by_key
        ]
        self._refilter()

    @QtCore.Slot(str)
    def setFilter(self, state):
        if state not in ("all", "available", "up-to-date",
                         "manual-required", "unsupported", "error"):
            return
        self._filter = state
        self._refilter()

    def _refilter(self):
        self.beginResetModel()
        self._rows = [
            row for row in self._all
            if self._filter == "all" or row["candidate"].state == self._filter
        ]
        self.endResetModel()
        self.countChanged.emit()
        self.availableCountChanged.emit()

    def candidate(self, key):
        for row in self._all:
            if row["candidate"].key == key:
                return row["candidate"]
        return None


class UpdateScanWorker(QtCore.QThread):
    """Runs read-only provider checks off the GUI thread, never installs."""

    ready = QtCore.Signal(list)
    failed = QtCore.Signal(str)

    def __init__(self, inventory, *, force=False, parent=None):
        super().__init__(parent)
        self._inventory = list(inventory)
        self._force = force

    def run(self):
        try:
            results = manager.inspect_application_updates(
                self._inventory, force=self._force,
                cancelled=self.isInterruptionRequested)
            if not self.isInterruptionRequested():
                self.ready.emit(results)
        except Exception as error:
            if not self.isInterruptionRequested():
                self.failed.emit(str(error))


class RepositoryPreviewWorker(QtCore.QThread):
    """Prepares a read-only APT/DNF transaction plan off the GUI thread."""

    ready = QtCore.Signal(object)
    failed = QtCore.Signal(str)

    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.app = dict(app)

    def run(self):
        try:
            plan = repository_upgrades.RepositoryUpgradeService().preview_update(self.app)
            if not self.isInterruptionRequested():
                self.ready.emit(plan)
        except Exception as error:
            if not self.isInterruptionRequested():
                self.failed.emit(str(error))


class RepositoryApplyWorker(QtCore.QThread):
    """Holds the owned-container registry lock for an approved transaction."""

    ready = QtCore.Signal(object)
    failed = QtCore.Signal(str)
    progress = QtCore.Signal(str)

    def __init__(self, plan, app, parent=None):
        super().__init__(parent)
        self.plan = plan
        self.app = dict(app)

    def run(self):
        try:
            result = repository_upgrades.RepositoryUpgradeService().apply_update(
                self.plan, self.app, progress=self.progress.emit)
            self.ready.emit(result)
        except Exception as error:
            self.failed.emit(str(error))


class UninstallWorker(QtCore.QThread):
    """GUI-F3: run a backend uninstall off the GUI thread.

    Flatpak uninstalls can block for minutes (300 s backend timeout) and
    DEB/RPM removals run apt/dnf inside a Distrobox; inline they froze the
    whole window with no progress or cancel.
    """

    done = QtCore.Signal(str)
    failed = QtCore.Signal(str)

    def __init__(self, app, cleanup, parent=None):
        super().__init__(parent)
        self._app = app
        self._cleanup = set(cleanup)

    def run(self):
        try:
            self.done.emit(manager.uninstall_app(self._app, cleanup=self._cleanup))
        except Exception as error:
            self.failed.emit(str(error))


class ContainerHealthWorker(QtCore.QThread):
    """GUI-F4: run the container health probe off the GUI thread.

    The probe shells out to podman/distrobox and can take seconds; inline it
    blocked the event loop. Read-only — it never mutates registry state. The
    app/key are kept on the worker so the GUI-thread slot can reach them
    through a proper bound-method (queued) connection.
    """

    ready = QtCore.Signal(object)
    failed = QtCore.Signal(str)

    def __init__(self, app, key, parent=None):
        super().__init__(parent)
        self.app = app
        self.key = key

    def run(self):
        try:
            self.ready.emit(manager.container_health_report(self.app))
        except Exception as error:
            self.failed.emit(str(error))


class AppImagePrepareWorker(QtCore.QThread):
    """Download and inspect a changed AppImage without modifying its launcher."""

    ready = QtCore.Signal(object)
    failed = QtCore.Signal(str)
    progress = QtCore.Signal(str)

    def __init__(self, app, candidate, parent=None):
        super().__init__(parent)
        self.app = dict(app)
        self.candidate = candidate

    def run(self):
        try:
            result = appimage_updates.AppImageUpgradeService().prepare(
                self.app, self.candidate, progress=self.progress.emit)
            self.ready.emit(result)
        except Exception as error:
            self.failed.emit(str(error))


class AppImageApplyWorker(QtCore.QThread):
    """Atomic staged swap; the previous AppImage remains as a recovery copy."""

    ready = QtCore.Signal(object)
    failed = QtCore.Signal(str)

    def __init__(self, plan, app, parent=None):
        super().__init__(parent)
        self.plan = plan
        self.app = dict(app)

    def run(self):
        try:
            result = appimage_updates.AppImageUpgradeService().apply(
                self.plan, self.app)
            self.ready.emit(result)
        except Exception as error:
            self.failed.emit(str(error))


def _reap_when_finished(worker):
    """GUI-F17: every worker below is parented to the Bridge, so dropping the
    Python reference on completion would leave the QThread object alive as a
    child forever — one orphan per operation over a long session. ``finished``
    is emitted only after ``run()`` returns, so scheduling deletion here frees a
    completed worker that is provably not running, while all queued result
    signals (emitted before ``finished``) are delivered first. Active workers
    are never touched; the single-slot guards prevent replacing a running one.
    """
    worker.finished.connect(worker.deleteLater)


# Shutdown grace for the catalog worker join. In-flight DEB/RPM repository
# commands are killed by their process-group watchdog on interruption, so this
# only needs to cover ordinary in-thread work.
CATALOG_SHUTDOWN_WAIT_MS = 10000

# Workers that missed the shutdown join are detached from their parent and
# retained here until they finish, so QObject destruction cannot delete a
# running QThread.
_DETACHED_CATALOG_WORKERS = []


def _forget_detached_worker(worker):
    try:
        _DETACHED_CATALOG_WORKERS.remove(worker)
    except ValueError:
        pass


def _app_version():
    """AppInstall version from the sibling `appinstall` CLI declaration —
    the single source of truth also enforced against PKGBUILD by tests."""
    try:
        text = (Path(__file__).resolve().parent / 'appinstall').read_text(errors='replace')
        match = re.search(r'^VERSION="([^"]+)"$', text, re.M)
        return match.group(1) if match else 'unknown'
    except OSError:
        return 'unknown'


class Bridge(QtCore.QObject):
    """Actions and state the QML screen reads; every action calls the
    existing manager backend through its normal entry point."""

    countChanged = QtCore.Signal(int)
    loadingChanged = QtCore.Signal(bool)
    statusTextChanged = QtCore.Signal(str)
    themeChanged = QtCore.Signal()
    preferencesChanged = QtCore.Signal()
    updateStatusChanged = QtCore.Signal(str)
    updateActionVisibleChanged = QtCore.Signal(bool)
    catalogLoadingChanged = QtCore.Signal(bool)
    catalogStatusChanged = QtCore.Signal(str)
    catalogResultsChanged = QtCore.Signal()
    catalogViewportReset = QtCore.Signal()
    catalogDetailsChanged = QtCore.Signal()
    appUpdateBusyChanged = QtCore.Signal(bool)
    appUpdateStatusChanged = QtCore.Signal(str)
    appUpdateProgressChanged = QtCore.Signal(str)
    appUpdateRunningChanged = QtCore.Signal(bool)

    @QtCore.Property(str, constant=True)
    def appVersion(self):
        return _app_version()

    @QtCore.Property(bool, notify=updateActionVisibleChanged)
    def actionVisible(self):
        return self._update_action_visible

    darkChanged = QtCore.Signal(bool)
    updateTagChanged = QtCore.Signal(str)

    def __init__(self, anchor, parent=None):
        super().__init__(parent)
        self.anchor = anchor  # hidden QWidget used to parent the existing dialogs
        self._loader = None
        self._refresh_pending = False
        self._model = AppModel(self)
        self._catalog = CatalogModel(self)
        self._catalog_featured = CatalogModel(self)
        self._catalog_loading = False
        self._catalog_setup_required = False
        self._catalog_initializing = False
        self._catalog_status = 'Search Flathub or browse popular applications.'
        self._catalog_source = 'Flatpak'
        self._catalog_query = ''
        self._catalog_all = []
        self._catalog_visible = []
        self._catalog_categories = ['All']
        self._catalog_category = 'All'
        self._catalog_sort = 'recommended'
        self._catalog_detail_key = None
        self._catalog_details = {}
        self._catalog_worker = None
        self._catalog_pending = None
        self._updates = UpdateModel(self)
        self._app_update_status = 'Select Check now to inspect managed applications.'
        self._app_update_progress = ''
        self._app_update_worker = None
        self._app_update_snapshot = []
        self._app_update_busy = False
        self._flatpak_preflight_worker = None
        self._uninstall_worker = None
        self._health_worker = None
        self._repository_preview_worker = None
        self._repository_apply_worker = None
        self._repository_pending_key = None
        self._repository_pending_candidate = None
        self._repository_pending_app = None
        self._appimage_prepare_worker = None
        self._appimage_apply_worker = None
        self._appimage_pending_key = None
        self._appimage_pending_app = None
        self._appimage_pending_candidate = None
        self._flatpak_pending_key = None
        self._flatpak_pending_candidate = None
        self._flatpak_active_key = ''
        self._flatpak_cancelled = False
        self._flatpak_process = QtCore.QProcess(self)
        self._flatpak_process.setProcessChannelMode(
            QtCore.QProcess.ProcessChannelMode.MergedChannels)
        self._flatpak_process.readyReadStandardOutput.connect(self._flatpak_progress_read)
        self._flatpak_process.finished.connect(self._flatpak_finished)
        self._flatpak_process.errorOccurred.connect(self._flatpak_process_error)
        self._verify_after_inventory = False
        # APPINSTALL_UI_DARK=1 forces dark mode for evidence capture,
        # overriding settings and system preference.
        env_dark = os.environ.get('APPINSTALL_UI_DARK')
        self._dark = env_dark == '1' if env_dark is not None else False
        self._loading = False
        self._status_text = 'Loading…'
        self._reduced_motion = os.environ.get('APPINSTALL_REDUCED_MOTION') == '1'
        self._batch_dialog = None
        self._update_tag = ''
        self._update_status = ''
        self._update_action_visible = True
        self._update_operation = ''
        self._update_process = QtCore.QProcess(self)
        self._update_process.setProcessChannelMode(QtCore.QProcess.ProcessChannelMode.MergedChannels)
        self._update_process.finished.connect(self._update_finished)
        self._update_timeout = QtCore.QTimer(self)
        self._update_timeout.setSingleShot(True)
        self._update_timeout.setInterval(150000)
        self._update_timeout.timeout.connect(self._update_timed_out)
        self._update_helper = find_update_helper()
        self._update_manual = False
        # Same cadence as the widgets window: a check ~1.2s after launch,
        # then every 4h. The 12h TTL gate inside checkUpdates keeps the real
        # network cadence at one automatic check per 12 hours.
        if self._update_helper.is_file() and \
                os.environ.get('APPINSTALL_DISABLE_UPDATE_TIMER') != '1':
            QtCore.QTimer.singleShot(1200, lambda: self.checkUpdates(False))
            self._update_timer = QtCore.QTimer(self)
            self._update_timer.setInterval(4 * 60 * 60 * 1000)
            self._update_timer.timeout.connect(lambda: self.checkUpdates(False))
            self._update_timer.start()

    # ── exposed properties ───────────────────────────────────────────────

    @QtCore.Property(bool, notify=darkChanged)
    def dark(self):
        return self._dark

    @QtCore.Property(bool, notify=loadingChanged)
    def loading(self):
        return self._loading

    @QtCore.Property(str, notify=statusTextChanged)
    def statusText(self):
        return self._status_text

    @QtCore.Property(str, notify=themeChanged)
    def themeChoice(self):
        return settings.read().get('theme', 'auto')

    @QtCore.Property(bool, notify=preferencesChanged)
    def notificationsEnabled(self):
        return settings.read().get('notifications', False)

    @QtCore.Property(str, notify=preferencesChanged)
    def uninstallMode(self):
        return settings.read().get('uninstall_mode', 'ask')

    @QtCore.Slot(bool)
    def setNotificationsEnabled(self, enabled):
        try:
            settings.update('notifications', bool(enabled))
            self.preferencesChanged.emit()
        except OSError as error:
            self._set_status('Unable to save notifications preference: ' + str(error))

    @QtCore.Slot(str)
    def setUninstallMode(self, mode):
        if mode not in settings.UNINSTALL_MODES:
            self._set_status('Invalid uninstall preference.')
            return
        try:
            settings.update('uninstall_mode', mode)
            self.preferencesChanged.emit()
        except OSError as error:
            self._set_status('Unable to save uninstall preference: ' + str(error))

    @QtCore.Property(bool, constant=True)
    def reducedMotion(self):
        return self._reduced_motion

    @QtCore.Property(QtCore.QObject, constant=True)
    def model(self):
        return self._model

    @QtCore.Property(QtCore.QObject, constant=True)
    def catalogModel(self):
        return self._catalog

    @QtCore.Property(QtCore.QObject, constant=True)
    def featuredCatalogModel(self):
        return self._catalog_featured

    @QtCore.Property(list, notify=catalogResultsChanged)
    def catalogCategories(self):
        return self._catalog_categories

    @QtCore.Property(str, notify=catalogResultsChanged)
    def catalogCategory(self):
        return self._catalog_category

    @QtCore.Property(bool, notify=catalogResultsChanged)
    def catalogHasFeatured(self):
        return (self._catalog_source == 'Flatpak' and not self._catalog_query
                and self._catalog_category == 'All'
                and self._catalog_featured.count > 0)

    @QtCore.Property(bool, notify=catalogDetailsChanged)
    def catalogDetailsAvailable(self):
        return self._catalog_detail_key is not None

    @QtCore.Property('QVariantMap', notify=catalogDetailsChanged)
    def catalogDetails(self):
        """Read-only metadata, never an install target or arbitrary image URL."""
        return dict(self._catalog_details)

    @QtCore.Property(bool, notify=catalogLoadingChanged)
    def catalogLoading(self):
        return self._catalog_loading

    @QtCore.Property(str, notify=catalogStatusChanged)
    def catalogStatus(self):
        return self._catalog_status

    @QtCore.Property(bool, notify=catalogResultsChanged)
    def catalogSetupRequired(self):
        return self._catalog_setup_required

    def _display_catalog_rows(self):
        # Older callers/tests can prepopulate the visible model directly
        # instead of invoking the Phase 6 view builder.
        if not self._catalog_visible and self._catalog_category == 'All':
            return self._catalog_all
        return self._catalog_visible

    @QtCore.Property(bool, notify=catalogResultsChanged)
    def catalogHasMore(self):
        return self._catalog.count < len(self._display_catalog_rows())

    def _set_catalog_status(self, message):
        self._catalog_status = str(message)
        self.catalogStatusChanged.emit(self._catalog_status)

    @QtCore.Property(str, notify=updateStatusChanged)
    def updateStatus(self):
        return self._update_status

    @QtCore.Property(str, notify=updateTagChanged)
    def updateTag(self):
        return self._update_tag

    # ── Managed application updates (distinct from AppInstall self-upgrade) ──

    @QtCore.Property(QtCore.QObject, constant=True)
    def updatesModel(self):
        return self._updates

    @QtCore.Property(bool, notify=appUpdateBusyChanged)
    def appUpdatesBusy(self):
        return self._app_update_busy

    @QtCore.Property(str, notify=appUpdateStatusChanged)
    def appUpdatesStatus(self):
        return self._app_update_status

    @QtCore.Property(str, notify=appUpdateProgressChanged)
    def appUpdateProgress(self):
        return self._app_update_progress

    @QtCore.Property(bool, notify=appUpdateRunningChanged)
    def appUpdateRunning(self):
        return (self.flatpakUpdateRunning or
                (self._repository_apply_worker is not None and
                 self._repository_apply_worker.isRunning())
                or (self._appimage_apply_worker is not None and
                    self._appimage_apply_worker.isRunning()))

    @QtCore.Property(bool, notify=appUpdateRunningChanged)
    def flatpakUpdateRunning(self):
        return self._flatpak_process.state() != QtCore.QProcess.ProcessState.NotRunning

    @QtCore.Property(bool, notify=appUpdateRunningChanged)
    def repositoryUpdateRunning(self):
        return (self._repository_apply_worker is not None and
                self._repository_apply_worker.isRunning())

    @QtCore.Property(bool, notify=appUpdateBusyChanged)
    def appImagePreparing(self):
        # This is also true between constructing and starting the worker, so
        # QML does not briefly expose Cancel check for an AppImage download.
        return bool(self._app_update_busy and self._appimage_pending_key)

    def _set_app_update_status(self, message):
        self._app_update_status = str(message)[:1000]
        self.appUpdateStatusChanged.emit(self._app_update_status)

    def _set_app_update_busy(self, value):
        self._app_update_busy = bool(value)
        self.appUpdateBusyChanged.emit(self._app_update_busy)

    @QtCore.Slot()
    @QtCore.Slot(bool)
    def checkApplicationUpdates(self, force=True):
        """Provider reads only. Never creates containers or installs anything."""
        if (self._app_update_busy or self._flatpak_preflight_worker is not None
                or self._repository_preview_worker is not None
                or self._appimage_prepare_worker is not None
                or self.appUpdateRunning):
            return
        self._app_update_snapshot = list(self._model._inventory)
        self._app_update_progress = ''
        self.appUpdateProgressChanged.emit('')
        if not self._app_update_snapshot:
            self._updates.replace_results([], [])
            self._set_app_update_status('No AppInstall-managed applications found.')
            return
        self._set_app_update_busy(True)
        self._set_app_update_status('Checking application updates (read-only)…')
        worker = UpdateScanWorker(self._app_update_snapshot, force=bool(force), parent=self)
        self._app_update_worker = worker
        worker.ready.connect(self._app_updates_ready)
        worker.failed.connect(self._app_updates_failed)
        worker.finished.connect(self._app_updates_worker_finished)
        _reap_when_finished(worker)
        worker.start()

    @QtCore.Slot()
    def cancelApplicationUpdateCheck(self):
        worker = self._app_update_worker
        if worker is not None and worker.isRunning():
            worker.requestInterruption()
            self._set_app_update_status('Cancelling update check…')

    def _app_updates_ready(self, candidates):
        self._updates.replace_results(self._app_update_snapshot, candidates)
        available = self._updates.availableCount
        self._set_app_update_status(
            f'{available} app update(s) found across {len(candidates)} managed applications. '
            'Updates do not run automatically.')

    def _app_updates_failed(self, error):
        self._set_app_update_status('Update check failed: ' + str(error))

    def _app_updates_worker_finished(self):
        worker = self._app_update_worker
        if worker is not None and worker.isInterruptionRequested():
            self._set_app_update_status('Update check cancelled; no packages changed.')
        self._app_update_worker = None
        self._set_app_update_busy(False)

    @QtCore.Slot(str)
    def requestFlatpakUpdate(self, key):
        """Revalidate a scanned, explicit user-scope Flatpak before approval."""
        if (self._app_update_busy or self._flatpak_preflight_worker is not None
                or self._repository_preview_worker is not None
                or self._appimage_prepare_worker is not None
                or self.appUpdateRunning):
            return
        candidate = self._updates.candidate(key)
        if not candidate or candidate.state != update_engine.AVAILABLE \
                or candidate.format != 'flatpak':
            self._set_app_update_status('No verified Flatpak update is selected.')
            return
        if not (update_engine.REF_RE.fullmatch(candidate.reference)
                and update_engine.COMMIT_RE.fullmatch(candidate.available_revision)
                and update_engine.COMMIT_RE.fullmatch(candidate.installed_revision)):
            self._set_app_update_status('Update reference or revision is invalid. Check again.')
            return
        try:
            app = self._model.app_record(key)
        except KeyError:
            self._set_app_update_status('Application is no longer managed. Refresh the list.')
            return
        self._flatpak_pending_key = key
        self._flatpak_pending_candidate = candidate
        self._set_app_update_busy(True)
        self._set_app_update_status('Revalidating the selected Flatpak before confirmation…')
        worker = UpdateScanWorker([app], force=True, parent=self)
        self._flatpak_preflight_worker = worker
        worker.ready.connect(self._flatpak_preflight_ready)
        worker.failed.connect(self._flatpak_preflight_failed)
        worker.finished.connect(self._flatpak_preflight_finished)
        _reap_when_finished(worker)
        worker.start()

    @QtCore.Slot(str)
    def requestManagedUpdate(self, key):
        """Only the provider-specific reviewed update flow can perform writes."""
        candidate = self._updates.candidate(key)
        if not candidate or candidate.state != update_engine.AVAILABLE:
            self._set_app_update_status(
                'No available update for this application. Check again.')
            return
        if candidate.format == 'flatpak':
            self.requestFlatpakUpdate(key)
        elif candidate.format in ('deb', 'rpm'):
            self.requestRepositoryUpdate(key)
        elif candidate.format == 'appimage':
            self.requestAppImageUpdate(key)
        else:
            self._set_app_update_status('This application requires manual replacement.')

    @QtCore.Slot(str)
    def requestAppImageUpdate(self, key):
        """Explicitly consent to upstream download before the final install review."""
        if (self._app_update_busy or self._appimage_prepare_worker is not None
                or self._repository_preview_worker is not None
                or self._flatpak_preflight_worker is not None or self.appUpdateRunning):
            return
        candidate = self._updates.candidate(key)
        if (candidate is None or candidate.state != update_engine.AVAILABLE
                or candidate.format != 'appimage'
                or candidate.mechanism != 'appimage-zsync'
                or not candidate.requires_review
                or not update_engine.COMMIT_RE.fullmatch(
                    candidate.installed_revision) or not candidate.reference):
            self._set_app_update_status(
                'No verified AppImage update selected; check updates again.')
            return
        try:
            app = self._model.app_record(key)
        except KeyError:
            self._set_app_update_status('AppImage no longer managed. Refresh first.')
            return
        if (app.get('source') != 'launch-monitor'
                or app.get('format') != 'appimage'
                or app.get('status') != 'installed'):
            self._set_app_update_status(
                'AppImage ownership or health changed. Refresh first.')
            return
        choice = QtWidgets.QMessageBox.question(
            self.anchor, 'Download AppImage update for review',
            'AppInstall can download an upstream zsync update to a private '
            'temporary directory without replacing your application.\n\n'
            'Source: ' + candidate.source + '\n'
            'Application: ' + app.get('name', key) + '\n\n'
            'The update uses embedded upstream metadata and an optional '
            'appimageupdatetool installation. zsync checksums are not '
            'cryptographic publisher signatures. The updater can contact '
            'upstream servers, so only update software you trust.\n\n'
            'Download the candidate for inspection? A second confirmation '
            'will be required before any installed AppImage is changed.',
            QtWidgets.QMessageBox.StandardButton.Yes |
            QtWidgets.QMessageBox.StandardButton.No,
            QtWidgets.QMessageBox.StandardButton.No)
        if choice != QtWidgets.QMessageBox.StandardButton.Yes:
            self._set_app_update_status(
                'AppImage download declined; no files changed.')
            return
        self._appimage_pending_key = key
        self._appimage_pending_app = app
        self._appimage_pending_candidate = candidate
        self._app_update_progress = 'Preparing AppImage update without changing the installed file…\n'
        self.appUpdateProgressChanged.emit(self._app_update_progress)
        self._set_app_update_busy(True)
        self._set_app_update_status('Downloading and validating AppImage update…')
        worker = AppImagePrepareWorker(app, candidate, self)
        self._appimage_prepare_worker = worker
        worker.ready.connect(self._appimage_prepare_ready)
        worker.failed.connect(self._appimage_prepare_failed)
        worker.progress.connect(self._appimage_prepare_progress)
        worker.finished.connect(self._appimage_prepare_finished)
        _reap_when_finished(worker)
        worker.start()

    def _appimage_prepare_progress(self, value):
        self._app_update_progress = (
            self._app_update_progress + str(value)[:450] + '\n')[-5000:]
        self.appUpdateProgressChanged.emit(self._app_update_progress)

    def _appimage_prepare_ready(self, plan):
        prior = self._appimage_pending_candidate
        app = self._appimage_pending_app
        if (not isinstance(plan, appimage_updates.AppImagePlan)
                or prior is None or app is None
                or plan.key != self._appimage_pending_key
                or prior.state != update_engine.AVAILABLE
                or prior.format != 'appimage'
                or plan.original_sha256 != prior.installed_revision
                or plan.update_information != prior.reference):
            appimage_updates.cleanup_plan(plan)
            self._set_app_update_status(
                'The downloaded AppImage no longer matches the reviewed source. '
                'No installed file changed.')
            return
        dlg = QtWidgets.QDialog(self.anchor)
        dlg.setObjectName('appImageUpdateReviewDialog')
        dlg.setWindowTitle('Review staged AppImage update')
        dlg.setModal(True)
        dlg.resize(660, 490)
        layout = QtWidgets.QVBoxLayout(dlg)
        summary = QtWidgets.QLabel(
            'Application: ' + app.get('name', plan.key) + '\n'
            'Embedded source: ' + plan.source + '\n'
            'Installed size: ' + f'{plan.original_size / (1024 * 1024):.1f} MiB' + '\n'
            'Downloaded size: ' + f'{plan.candidate_size / (1024 * 1024):.1f} MiB' + '\n'
            'Installed SHA-256: ' + plan.original_sha256[:20] + '…\n'
            'Downloaded SHA-256: ' + plan.candidate_sha256[:20] + '…\n\n'
            'This is an upstream zsync checksum, not a signed publisher identity. '
            'AppInstall verified the AppImage structure and source channel '
            'without running it. The app launcher and settings will be kept; '
            'the previous executable will remain as a recovery copy. '
            'The downloaded program will execute only when you open it.')
        summary.setWordWrap(True)
        layout.addWidget(summary)
        info = QtWidgets.QPlainTextEdit(dlg)
        info.setObjectName('appImageUpdateMetadataPreview')
        info.setReadOnly(True)
        info.setPlainText(
            'Embedded update information:\n' + plan.update_information +
            '\n\nStaged executable: ' + plan.staged_file +
            '\n\nFull SHA-256:\n' + plan.candidate_sha256)
        layout.addWidget(info, 1)
        controls = QtWidgets.QDialogButtonBox(dlg)
        controls.addButton(
            'Replace this AppImage', QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
        controls.addButton(QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        controls.accepted.connect(dlg.accept)
        controls.rejected.connect(dlg.reject)
        layout.addWidget(controls)
        if dlg.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            appimage_updates.cleanup_plan(plan)
            self._set_app_update_status(
                'AppImage replacement declined; previous version remains unchanged.')
            return
        self._set_app_update_status('Atomically replacing reviewed AppImage…')
        worker = AppImageApplyWorker(plan, app, self)
        self._appimage_apply_worker = worker
        worker.ready.connect(self._appimage_apply_ready)
        worker.failed.connect(self._appimage_apply_failed)
        worker.finished.connect(self._appimage_apply_finished)
        _reap_when_finished(worker)
        worker.start()
        self.appUpdateRunningChanged.emit(True)

    def _appimage_prepare_failed(self, reason):
        self._set_app_update_status('AppImage download or verification failed: ' +
                                    str(reason)[:650] + '. Previous version unchanged.')

    def _appimage_prepare_finished(self):
        self._appimage_prepare_worker = None
        self._appimage_pending_key = None
        self._appimage_pending_app = None
        self._appimage_pending_candidate = None
        self._set_app_update_busy(False)

    def _appimage_apply_ready(self, result):
        self._appimage_prepare_progress(result.message)
        self._set_app_update_status(
            'AppImage replaced successfully; previous version saved at ' +
            result.backup + '. Checking installed application…')

    def _appimage_apply_failed(self, reason):
        self._set_app_update_status(
            'AppImage replacement blocked: ' + str(reason)[:650] +
            '. The previous executable should be reviewed before retrying.')

    def _appimage_apply_finished(self):
        worker = self._appimage_apply_worker
        if worker is not None:
            appimage_updates.cleanup_plan(worker.plan)
        self._appimage_apply_worker = None
        self.appUpdateRunningChanged.emit(False)
        self._verify_after_inventory = True
        self.refresh()

    @QtCore.Slot(str)
    def requestRepositoryUpdate(self, key):
        """A fresh read-only transaction preview precedes any permission prompt."""
        if (self._app_update_busy or self._repository_preview_worker is not None
                or self._flatpak_preflight_worker is not None
                or self._appimage_prepare_worker is not None or self.appUpdateRunning):
            return
        candidate = self._updates.candidate(key)
        if (candidate is None or candidate.state != update_engine.AVAILABLE
                or candidate.format not in ('deb', 'rpm')
                or not candidate.requires_review
                or candidate.mechanism != {
                    'deb': 'apt-repository', 'rpm': 'dnf-repository'
                }[candidate.format]):
            self._set_app_update_status(
                'No verified repository upgrade selected. Check updates again.')
            return
        try:
            app = self._model.app_record(key)
        except KeyError:
            self._set_app_update_status('Application no longer managed. Refresh first.')
            return
        if (app.get('source') != 'container-registry'
                or app.get('status') != 'installed'
                or app.get('format') != candidate.format):
            self._set_app_update_status('Repository origin changed. Refresh first.')
            return
        self._repository_pending_key = key
        self._repository_pending_candidate = candidate
        self._repository_pending_app = app
        self._set_app_update_busy(True)
        self._set_app_update_status(
            'Checking current repository version and simulating a dependency transaction…')
        worker = RepositoryPreviewWorker(app, self)
        self._repository_preview_worker = worker
        worker.ready.connect(self._repository_preview_ready)
        worker.failed.connect(self._repository_preview_failed)
        worker.finished.connect(self._repository_preview_finished)
        _reap_when_finished(worker)
        worker.start()

    def _repository_preview_ready(self, plan):
        prior = self._repository_pending_candidate
        app = self._repository_pending_app
        if (not isinstance(plan, repository_upgrades.UpgradePlan)
                or prior is None or app is None
                or plan.key != self._repository_pending_key
                or prior.state != update_engine.AVAILABLE
                or plan.kind != prior.format
                or plan.installed_version != prior.installed_version
                or plan.target_version != prior.available_version):
            self._set_app_update_status(
                'Repository version or source changed since the last scan. Check again.')
            return
        dialog = QtWidgets.QDialog(self.anchor)
        dialog.setObjectName('repositoryUpgradeReviewDialog')
        dialog.setWindowTitle('Review ' + plan.kind.upper() + ' update')
        dialog.setModal(True)
        dialog.resize(690, 510)
        layout = QtWidgets.QVBoxLayout(dialog)
        summary = QtWidgets.QLabel(
            'Package: ' + plan.name + '\n'
            'Container: ' + plan.container + '\n'
            'Installed: ' + plan.installed_version + '\n'
            'Target: ' + plan.target_version + '\n\n'
            'The transaction below may upgrade additional dependencies. '
            'AppInstall blocks recognized removals/replacements and checks '
            'the exact plan again before execution. '
            'Package scripts may still affect this container. '
            'Distrobox is not a security sandbox.')
        summary.setWordWrap(True)
        layout.addWidget(summary)
        preview = QtWidgets.QPlainTextEdit(dialog)
        preview.setObjectName('repositoryUpgradePreview')
        preview.setReadOnly(True)
        preview.setPlainText(plan.preview)
        layout.addWidget(preview, 1)
        buttons = QtWidgets.QDialogButtonBox(dialog)
        approve = buttons.addButton(
            'Update this package', QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton(QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            self._set_app_update_status('Repository update declined. No packages changed.')
            return
        # Explicit, scoped approval only. Registry lock is held in the worker.
        self._app_update_progress = (
            'Approved ' + plan.kind.upper() + ' upgrade ' + plan.name +
            ' ' + plan.installed_version + ' → ' + plan.target_version + '\n')
        self.appUpdateProgressChanged.emit(self._app_update_progress)
        self._set_app_update_status('Applying reviewed ' + plan.kind.upper() +
                                    ' update in ' + plan.container + '…')
        worker = RepositoryApplyWorker(plan, app, self)
        self._repository_apply_worker = worker
        worker.ready.connect(self._repository_apply_ready)
        worker.failed.connect(self._repository_apply_failed)
        worker.progress.connect(self._repository_apply_progress)
        worker.finished.connect(self._repository_apply_finished)
        _reap_when_finished(worker)
        worker.start()
        self.appUpdateRunningChanged.emit(True)

    def _repository_preview_failed(self, message):
        self._set_app_update_status(
            'Repository update preview blocked: ' + str(message)[:440])

    def _repository_preview_finished(self):
        self._repository_preview_worker = None
        self._repository_pending_key = None
        self._repository_pending_candidate = None
        self._repository_pending_app = None
        self._set_app_update_busy(False)

    def _repository_apply_progress(self, line):
        self._app_update_progress = (
            self._app_update_progress + str(line)[:700] + '\n')[-5000:]
        self.appUpdateProgressChanged.emit(self._app_update_progress)

    def _repository_apply_ready(self, result):
        self._set_app_update_status(
            'Verified ' + result.key + ' upgraded to ' + result.version +
            '. Refreshing managed applications…')

    def _repository_apply_failed(self, message):
        self._set_app_update_status(
            'Repository upgrade failed or was blocked: ' + str(message)[:600] +
            '. If it started, check the app’s repair status before retrying.')

    def _repository_apply_finished(self):
        self._repository_apply_worker = None
        self.appUpdateRunningChanged.emit(False)
        self._verify_after_inventory = True
        self.refresh()

    def _flatpak_preflight_ready(self, results):
        old = self._flatpak_pending_candidate
        key = self._flatpak_pending_key
        fresh = results[0] if len(results) == 1 else None
        if (fresh is None or old is None or key is None
                or fresh.key != key or fresh.state != update_engine.AVAILABLE
                or fresh.reference != old.reference or fresh.source != old.source
                or fresh.installed_revision != old.installed_revision
                or not update_engine.COMMIT_RE.fullmatch(fresh.available_revision)
                or not update_engine.REF_RE.fullmatch(fresh.reference)):
            self._set_app_update_status(
                'Available Flatpak update changed or was not verified. Check again.')
            return
        if fresh.available_revision != old.available_revision:
            self._set_app_update_status(
                'Flatpak upstream revision changed. Check again before updating.')
            return
        prompt = (
            'Update this AppInstall-managed Flatpak?\n\n'
            'Application: ' + key + '\n'
            'Source: ' + fresh.source + '\n'
            'Exact ref: ' + fresh.reference + '\n'
            'Installed commit: ' + fresh.installed_revision[:12] + '\n'
            'Target commit: ' + fresh.available_revision[:12] + '\n\n'
            'Only this exact user-scope app ref will be requested. '
            'The --no-deps and --no-related options limit ancillary work, '
            'but this preview cannot enumerate all Flatpak transaction effects. '
            'No system-wide or all-app update will be requested.\n\n'
            'Continue?')
        answer = QtWidgets.QMessageBox.question(
            self.anchor, 'Review Flatpak update', prompt,
            QtWidgets.QMessageBox.StandardButton.Yes |
            QtWidgets.QMessageBox.StandardButton.No,
            QtWidgets.QMessageBox.StandardButton.No)
        if answer != QtWidgets.QMessageBox.StandardButton.Yes:
            self._set_app_update_status('Flatpak update declined. No packages changed.')
            return
        self._flatpak_active_key = key
        self._flatpak_cancelled = False
        self._app_update_progress = 'Starting selected Flatpak update…'
        self.appUpdateProgressChanged.emit(self._app_update_progress)
        self._set_app_update_status('Updating ' + key + '…')
        # GUI-F21: run flatpak in its own process group so a cancel or shutdown
        # can terminate the whole update subtree without orphaning children and
        # without ever signalling the AppInstall desktop process group.
        executable, argv = isolated_command('flatpak', [
            'update', '--user', '--noninteractive', '--assumeyes',
            '--no-deps', '--no-related',
            '--commit=' + fresh.available_revision, fresh.reference])
        self._flatpak_process.start(executable, argv)
        self._flatpak_process.closeWriteChannel()
        self.appUpdateRunningChanged.emit(True)

    def _flatpak_preflight_failed(self, error):
        self._set_app_update_status('Flatpak preflight failed: ' + str(error))

    def _flatpak_preflight_finished(self):
        self._flatpak_preflight_worker = None
        self._flatpak_pending_key = None
        self._flatpak_pending_candidate = None
        self._set_app_update_busy(False)

    def _flatpak_progress_read(self):
        chunk = bytes(self._flatpak_process.readAllStandardOutput()).decode(errors='replace')
        if chunk:
            cleaned = re.sub(r'[\x00-\x08\x0b-\x1f\x7f]', '', chunk)
            self._app_update_progress = (self._app_update_progress + cleaned)[-3200:]
            self.appUpdateProgressChanged.emit(self._app_update_progress)

    @QtCore.Slot()
    def cancelRunningFlatpakUpdate(self):
        if not self.flatpakUpdateRunning:
            return
        reply = QtWidgets.QMessageBox.question(
            self.anchor, 'Interrupt Flatpak update',
            'Stop the running Flatpak command? Its state may be incomplete. '
            'AppInstall will check again after interruption. '
            'No additional packages will be installed automatically.',
            QtWidgets.QMessageBox.StandardButton.Yes |
            QtWidgets.QMessageBox.StandardButton.No,
            QtWidgets.QMessageBox.StandardButton.No)
        if reply == QtWidgets.QMessageBox.StandardButton.Yes:
            self._flatpak_cancelled = True
            # GUI-F21: SIGTERM the flatpak process group (it leads its own group
            # since the start is setsid-wrapped) so the transaction can wind down
            # and any children are reaped; SIGKILL escalates after a grace period.
            terminate_process_tree(self._flatpak_process)
            self._set_app_update_status('Interrupting Flatpak update; checking state after exit…')

    def _flatpak_finished(self, code, status):
        self._flatpak_progress_read()
        was_cancelled = self._flatpak_cancelled
        key = self._flatpak_active_key
        self._flatpak_active_key = ''
        self._flatpak_cancelled = False
        self.appUpdateRunningChanged.emit(False)
        if was_cancelled:
            self._set_app_update_status(
                'Flatpak operation interrupted. Its final package state is unknown; '
                'a fresh check will follow.')
        elif code != 0 or status != QtCore.QProcess.ExitStatus.NormalExit:
            self._set_app_update_status('Flatpak update failed for ' + key +
                                        '. Read the operation output below.')
        else:
            self._set_app_update_status('Flatpak update command completed for ' + key +
                                        '. Verifying installed versions…')
        # Fresh read-only scan after inventory finishes. Never trust a process
        # exit alone as proof that the desired commit was deployed.
        self._verify_after_inventory = True
        self.refresh()

    def _flatpak_process_error(self, error):
        if error == QtCore.QProcess.ProcessError.FailedToStart:
            self._flatpak_active_key = ''
            self._set_app_update_status('Flatpak could not start. No update was confirmed.')
            self.appUpdateRunningChanged.emit(False)

    # ── inventory ────────────────────────────────────────────────────────

    def _set_status(self, text):
        self._status_text = str(text)
        self.statusTextChanged.emit(self._status_text)

    @QtCore.Slot()
    def refresh(self):
        """Load the inventory on a single background loader.

        Replacing a running QThread wrapper while its native thread runs
        crashes the process, and a stale result can overwrite a newer one.
        """
        if self._loader is not None and self._loader.isRunning():
            self._refresh_pending = True
            return
        self._refresh_pending = False
        self._loading = True
        self.loadingChanged.emit(True)
        loader = manager.InventoryLoader(self)
        self._loader = loader
        loader.done.connect(self._loaded)
        loader.failed.connect(self._load_failed)
        # GUI-F17: the loader is parented to this bridge, so a completed one
        # would otherwise linger as a child QObject forever — one orphan per
        # refresh over a long session. ``finished`` is emitted after ``run()``
        # returns, so deleting here frees a loader that is provably not running.
        # A synchronous deleteLater() right after isRunning() flips false does
        # not reap a QThread; releasing from the finished signal (event-loop
        # context) does. _loader_finished clears the slot reference (sender-
        # guarded so a newer loader is never dropped) so refresh() never queries
        # a deleted object.
        loader.finished.connect(self._loader_finished)
        loader.finished.connect(loader.deleteLater)
        loader.start()

    def _loader_finished(self):
        loader = self.sender()
        if loader is not None and loader is self._loader:
            self._loader = None

    def _drain_refresh(self):
        if self._refresh_pending:
            self._refresh_pending = False
            QtCore.QTimer.singleShot(0, self.refresh)

    def _loaded(self, inventory):
        self._model.refresh_inventory(inventory)
        self._catalog.set_managed(inventory)
        self._catalog_featured.set_managed(inventory)
        self._sync_catalog_details()
        self._loading = False
        self.loadingChanged.emit(False)
        self._announce_count()
        if self._verify_after_inventory:
            self._verify_after_inventory = False
            QtCore.QTimer.singleShot(0, lambda: self.checkApplicationUpdates(True))
        self._drain_refresh()

    def _count_text(self):
        count = self._model.rowCount()
        noun = 'application' if count == 1 else 'applications'
        return f'{count} {noun} managed by AppInstall'

    def _announce_count(self):
        self._set_status(self._count_text())
        self.countChanged.emit(self._model.rowCount())

    def _load_failed(self, message):
        self._loading = False
        self.loadingChanged.emit(False)
        self._set_status('Could not load inventory: ' + message)
        self._drain_refresh()

    # ── Source-verified application details (no additional network requests) ──
    def _selected_catalog_row(self):
        if self._catalog_detail_key is None:
            return None
        source, app_id = self._catalog_detail_key
        if source != self._catalog_source:
            return None
        return next((row for row in self._catalog_all
                     if row.get('source', 'Flatpak') == source
                     and row.get('appId') == app_id), None)

    def _sync_catalog_details(self):
        row = self._selected_catalog_row()
        if row is None:
            self.closeCatalogDetails()
            return
        try:
            safe = catalog_metadata.normalize(row)
        except (TypeError, ValueError):
            self.closeCatalogDetails()
            return
        source, app_id = self._catalog_detail_key
        managed = (app_id in self._catalog._managed
                   if source == 'Flatpak'
                   else (source, app_id) in self._catalog._managed_packages
                   if source in ('DEB', 'RPM') else False)
        cached_icon = row.get('cachedIconUrl', '')
        if not isinstance(cached_icon, str) or not cached_icon.startswith('file:///'):
            cached_icon = ''
        source_labels = {'Flatpak': 'Flathub · Flatpak',
                         'AppImage': 'AppImageHub · AppImage',
                         'DEB': 'Debian · DEB', 'RPM': 'Fedora · RPM'}
        details = {
            'appId': app_id, 'source': source,
            'providerKey': safe['providerKey'],
            'sourceLabel': source_labels[source],
            'name': safe['name'], 'summary': safe['summary'],
            'developer': safe['developer'], 'version': safe['version'],
            'license': safe['license'], 'homepage': safe['homepage'],
            'category': (safe['category'] if safe['category']
                         not in ('Debian 13', 'Fedora 44') else ''),
            'categoryGroup': catalog_browse.category_for(safe),
            'licenseDisplay': ('Proprietary' if safe['license'].lower().startswith(
                'licenseref-proprietary') else safe['license']),
            'componentId': safe['componentId'],
            'iconUrl': cached_icon,
            'managed': managed,
            'actionLabel': ('Managed' if managed else
                            'Downloads' if source == 'AppImage'
                            and not row.get('installUrl') else 'Install'),
        }
        if details != self._catalog_details:
            self._catalog_details = details
            self.catalogDetailsChanged.emit()

    @QtCore.Slot(str, str)
    def openCatalogDetails(self, app_id, source):
        """Reject stale/cross-source IDs; use only a current catalog member."""
        if source not in ('Flatpak', 'AppImage', 'DEB', 'RPM') or source != self._catalog_source:
            return
        row = next((x for x in self._catalog_all
                    if x.get('appId') == app_id
                    and x.get('source', 'Flatpak') == source), None)
        if row is None:
            return
        try:
            expected = catalog_metadata.qualified_id(source, app_id)
        except (TypeError, ValueError):
            return
        if row.get('providerKey', expected) != expected:
            return
        self._catalog_detail_key = (source, app_id)
        self._sync_catalog_details()

    @QtCore.Slot()
    def closeCatalogDetails(self):
        if self._catalog_detail_key is not None or self._catalog_details:
            self._catalog_detail_key = None
            self._catalog_details = {}
            self.catalogDetailsChanged.emit()

    @QtCore.Slot()
    def installSelectedCatalogEntry(self):
        """Reuse the existing explicit approval flow, never a metadata URL."""
        row = self._selected_catalog_row()
        if row is None:
            return
        source, app_id = self._catalog_detail_key
        if self._catalog_details.get('managed'):
            return
        self.installCatalogEntry(app_id, source)

    @QtCore.Slot()
    def openSelectedCatalogHomepage(self):
        """Open only the current record's validated HTTPS homepage on click."""
        row = self._selected_catalog_row()
        if row is None:
            return
        try:
            homepage = catalog_metadata.normalize(row).get('homepage', '')
        except (TypeError, ValueError):
            return
        if homepage and homepage == self._catalog_details.get('homepage'):
            QtGui.QDesktopServices.openUrl(QtCore.QUrl(homepage))

    # ── Live Discover sources, never coupled to the installed-app inventory ──
    @QtCore.Slot(str)
    @QtCore.Slot(str, str)
    def searchCatalog(self, query, source='Flatpak'):
        """Latest-wins search using a single asynchronous worker."""
        query = str(query).strip()[:90]
        self.closeCatalogDetails()
        source = source if source in ('Flatpak', 'AppImage', 'DEB', 'RPM') else 'Flatpak'
        if source != self._catalog_source or query != self._catalog_query:
            self._catalog_category = 'All'
        was_setup_required = (self._catalog_source == source
                              and self._catalog_setup_required)
        self._catalog_source = source
        self._catalog_query = query
        self._catalog_setup_required = was_setup_required if query and len(query) < 2 else False
        self.catalogViewportReset.emit()
        self.catalogResultsChanged.emit()
        if query and len(query) < 2:
            self._catalog_pending = None
            self._clear_catalog_view()
            self._set_catalog_status('Enter at least two characters.')
            return
        self._catalog_pending = (query, source)
        if self._catalog_worker is not None and self._catalog_worker.isRunning():
            return
        self._start_catalog_worker()

    def _start_catalog_worker(self, initialize=False):
        pending = self._catalog_pending
        if pending is None:
            return
        self._catalog_pending = None
        query, source = pending
        self._catalog_loading = True
        self.catalogLoadingChanged.emit(True)
        self._catalog_initializing = initialize
        if initialize:
            self._set_catalog_status('Preparing ' + source + ' repository metadata…')
        else:
            provider = ('AppImageHub' if source == 'AppImage' else
                        'Flathub' if source == 'Flatpak' else
                        'Debian APT' if source == 'DEB' else 'Fedora DNF')
            self._set_catalog_status('Searching ' + provider + '…')
        worker = CatalogWorker(query, source, self, initialize=initialize)
        self._catalog_worker = worker
        worker.ready.connect(self._catalog_ready)
        worker.iconsReady.connect(self._catalog_icons_ready)
        worker.metadataReady.connect(self._catalog_metadata_ready)
        worker.artworkReady.connect(self._catalog_artwork_ready)
        worker.failed.connect(self._catalog_failed)
        worker.setup_required.connect(self._catalog_needs_setup)
        worker.finished.connect(self._catalog_finished)
        _reap_when_finished(worker)
        worker.start()

    @QtCore.Slot(str)
    @QtCore.Slot(str, str)
    def prepareCatalogSource(self, source, query=''):
        """One-time explicit approval to create/index a persistent rootless container."""
        if source not in ('DEB', 'RPM') or self._catalog_source != source:
            return
        if self._catalog_worker is not None and self._catalog_worker.isRunning():
            return
        name = 'Debian 13' if source == 'DEB' else 'Fedora 44'
        answer = QtWidgets.QMessageBox.question(
            self.anchor, 'Enable ' + source + ' discovery',
            'Prepare the AppInstall-managed ' + name + ' rootless Distrobox container '
            'and refresh its official package index? The first setup may download '
            'a large container image and dependencies. Distrobox shares your home '
            'directory and desktop; it is not a security sandbox. '
            'No application packages will be installed without a later review.')
        if answer != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        self._catalog_setup_required = False
        self.catalogResultsChanged.emit()
        query = str(query).strip()[:90]
        self._catalog_query = query if len(query) >= 2 else ''
        self._catalog_pending = (self._catalog_query, source)
        self._start_catalog_worker(initialize=True)

    @QtCore.Slot(str)
    def chooseCatalogCategory(self, category):
        """Local view selection only; no new provider or install operations."""
        if category not in self._catalog_categories or category == self._catalog_category:
            return
        self._catalog_category = category
        self._rebuild_catalog_view()

    @QtCore.Slot(str)
    def sortCatalog(self, order):
        if order not in ('recommended', 'name') or order == self._catalog_sort:
            return
        self._catalog_sort = order
        self._rebuild_catalog_view(preserve_page=True, reset_viewport=True)

    def _clear_catalog_view(self):
        self.closeCatalogDetails()
        self._catalog_all = []
        self._catalog_visible = []
        self._catalog_categories = ['All']
        self._catalog_category = 'All'
        self._catalog.replace([])
        self._catalog_featured.replace([])
        self.catalogResultsChanged.emit()

    def _rebuild_catalog_view(self, preserve_page=False, reset_viewport=True):
        self._catalog_categories = catalog_browse.categories_for(self._catalog_all)
        if self._catalog_category not in self._catalog_categories:
            self._catalog_category = 'All'
        self._catalog_visible = catalog_browse.filtered_rows(
            self._catalog_all, self._catalog_category)
        if self._catalog_sort == 'name':
            self._catalog_visible = sorted(self._catalog_visible,
                                           key=lambda row: row['name'].casefold())
        page = max(24, self._catalog.count) if preserve_page else 24
        self._catalog.replace(self._catalog_visible[:page])
        self._catalog_featured.replace(catalog_browse.featured_rows(
            self._catalog_all, self._catalog_source, self._catalog_query))
        if reset_viewport:
            self.catalogViewportReset.emit()
        self.catalogResultsChanged.emit()
        self._announce_catalog_results()

    def _catalog_needs_setup(self, source):
        if source == self._catalog_source and self._catalog_pending is None:
            self._catalog_setup_required = True
            self._clear_catalog_view()
            self._set_catalog_status('Enable the ' + source + ' repository to search available packages.')

    def _catalog_ready(self, query, entries):
        worker = self._catalog_worker
        if worker is None:
            return
        if worker.initializing:
            self._catalog_setup_required = False
            self.catalogResultsChanged.emit()
        if (self._catalog_pending is not None or worker.source != self._catalog_source
                or worker.query != self._catalog_query):
            return
        self._catalog_all = list(entries)
        self._rebuild_catalog_view()

    def _catalog_icons_ready(self, query, source, icons):
        worker = self._catalog_worker
        if (worker is None or self._catalog_pending is not None
                or source != self._catalog_source or worker.source != source
                or worker.query != query):
            return
        for row in self._catalog_all:
            icon = icons.get(row['appId'])
            if icon:
                row['iconUrl'] = icon
        self._catalog.apply_icons(icons)
        self._catalog_featured.apply_icons(icons)

    def _catalog_metadata_ready(self, query, source, metadata):
        worker = self._catalog_worker
        if (worker is None or self._catalog_pending is not None
                or source != self._catalog_source or worker.source != source
                or worker.query != query):
            return
        # Reject any unrelated keys or source changes. Only harmless
        # presentation fields can change after package discovery.
        allowed = ('name', 'summary', 'developer', 'version', 'license',
                   'homepage', 'category', 'componentId', 'iconUrl')
        sanitized = {}
        for row in self._catalog_all:
            values = metadata.get(row['appId'])
            if not isinstance(values, dict):
                continue
            normalized = {k: catalog_metadata.text(v, 1100) for k, v in
                          values.items() if k in allowed and isinstance(v, str)}
            if normalized:
                sanitized[row['appId']] = normalized
                row.update({k: v for k, v in normalized.items() if v})
        if sanitized:
            self._rebuild_catalog_view(preserve_page=True, reset_viewport=False)
            self._sync_catalog_details()

    def _catalog_artwork_ready(self, query, source, cached):
        worker = self._catalog_worker
        if (worker is None or self._catalog_pending is not None
                or source != self._catalog_source or worker.source != source
                or worker.query != query):
            return
        self._catalog.apply_artwork(cached)
        self._catalog_featured.apply_artwork(cached)
        self._sync_catalog_details()

    def _announce_catalog_results(self):
        total = len(self._display_catalog_rows())
        shown = self._catalog.count
        provider = {'Flatpak': 'Flathub', 'AppImage': 'AppImageHub',
                    'DEB': 'Debian APT', 'RPM': 'Fedora DNF'}[self._catalog_source]
        if self._catalog_category != 'All':
            label = self._catalog_category
            if not total:
                status = f'No {label} apps in the current {provider} results.'
            elif shown < total:
                status = f'Showing {shown} of {total} {label} apps on {provider}.'
            else:
                status = f'{total} {label} apps in the current {provider} results.'
        elif not total and self._catalog_source in ('DEB', 'RPM') \
                and not self._catalog_setup_required and not self._catalog_query:
            status = ('No browse results from ' + provider
                      + '. Search by package name or refresh the repository.')
        elif not total:
            status = 'No applications matched this search on ' + provider + '.'
        elif shown < total:
            status = f'Showing {shown} of {total} applications on {provider}.'
        else:
            status = (f'{total} application found on {provider}.'
                      if total == 1 else f'{total} applications found on {provider}.')
        self._set_catalog_status(status)

    @QtCore.Slot()
    def loadMoreCatalog(self):
        if self._catalog_loading or not self.catalogHasMore:
            return
        n = self._catalog.count
        self._catalog.append(self._display_catalog_rows()[n:n + 24])
        self.catalogResultsChanged.emit()
        self._announce_catalog_results()

    def _catalog_failed(self, query, message):
        if self._catalog_pending is None and self._catalog_worker is not None and \
                self._catalog_worker.source == self._catalog_source:
            if self._catalog_worker.initializing:
                self._catalog_setup_required = True
            self._clear_catalog_view()
            self._set_catalog_status(message)

    def _catalog_finished(self):
        self._catalog_worker = None
        self._catalog_initializing = False
        if self._catalog_pending is not None:
            self._start_catalog_worker()
        else:
            self._catalog_loading = False
            self.catalogLoadingChanged.emit(False)

    @QtCore.Slot(str)
    def installFromFlathub(self, app_id):
        """Open the existing URL confirmation dialog, never install silently."""
        try:
            url = flathub_catalog.flathub_ref_url(app_id)
        except ValueError:
            self._set_catalog_status('Invalid Flathub application ID.')
            return
        if app_id in self._catalog._managed:
            self._set_catalog_status('This app is already managed by AppInstall.')
            return
        dialog = manager.UrlInstallDialog(self.anchor)
        dialog.url_edit.setText(url)
        dialog.installed.connect(self.refresh)
        dialog.exec()

    @QtCore.Slot(str, str)
    def installCatalogEntry(self, app_id, source):
        """Never install from a browsing-page URL or arbitrary QML input."""
        if source == 'Flatpak':
            if any(row['appId'] == app_id for row in self._catalog_all):
                self.installFromFlathub(app_id)
            return
        if source in ('DEB', 'RPM'):
            if self._catalog_source != source or not any(
                    row['appId'] == app_id and row.get('source') == source
                    for row in self._catalog_all):
                return
            if (source, app_id) in self._catalog._managed_packages:
                self._set_catalog_status('This package is already managed by AppInstall.')
                return
            try:
                repository_catalog.validate_name(app_id)
            except ValueError:
                self._set_catalog_status('Invalid repository package name.')
                return
            import container_ui
            workflow = container_ui.Workflow(
                ['--repo', repository_catalog.kind_for(source), app_id])
            workflow.exec()
            if workflow.batch_result == 0:
                self.refresh()
            return
        if source != 'AppImage' or self._catalog_source != 'AppImage':
            return
        row = next((row for row in self._catalog_all
                    if row['appId'] == app_id and row.get('source') == 'AppImage'), None)
        if row is None:
            return
        url = row.get('installUrl', '')
        if url and url == flathub_catalog._appimage_download(
                {'links': [{'type': 'Download', 'url': url}]}):
            dialog = manager.UrlInstallDialog(self.anchor)
            dialog.url_edit.setText(url)
            dialog.installed.connect(self.refresh)
            dialog.exec()
        else:
            QtGui.QDesktopServices.openUrl(QtCore.QUrl(row['sourceUrl']))

    @QtCore.Slot(str, str)
    def openOfficialCatalog(self, source, query):
        """Open official directories; no unverified package-name installation."""
        search = urllib.parse.quote(str(query).strip()[:90], safe='')
        if source == 'DEB':
            url = ('https://packages.debian.org/search?keywords=' + search
                   + '&searchon=names&suite=trixie&section=all')
        elif source == 'RPM':
            url = 'https://packages.fedoraproject.org/?q=' + search
        else:
            return
        QtGui.QDesktopServices.openUrl(QtCore.QUrl(url))

    def shutdownCatalog(self):
        """Drain read-only catalog searches before QApplication tears down QThreads.

        The worker checks ``isInterruptionRequested`` between phases, so an
        interrupt stops it from starting new work. DEB/RPM repository access
        forwards that predicate into the container subprocess layer, whose
        watchdog kills the child's whole process group when interrupted; an
        in-flight apt/dnf/repoquery therefore aborts in tens of milliseconds
        instead of holding the join until the command's own timeout. This
        performs a bounded cooperative join sized to absorb ordinary in-flight
        work without making exit hang. If a worker still does not finish (for
        example an uninterruptible network read bounded by its own timeout), it
        is detached from this widget and retained until it finishes, so QObject
        destruction can never destroy a running QThread.
        """
        worker = self._catalog_worker
        if worker is not None and worker.isRunning():
            self._catalog_pending = None
            worker.requestInterruption()
            if not worker.wait(CATALOG_SHUTDOWN_WAIT_MS):
                worker.setParent(None)
                _DETACHED_CATALOG_WORKERS.append(worker)
                worker.finished.connect(
                    lambda w=worker: _forget_detached_worker(w))
                if worker.isFinished():
                    # Finished between the timed-out wait and connecting the
                    # signal: drop the reference now so it cannot leak.
                    _forget_detached_worker(worker)

    # ── theme ────────────────────────────────────────────────────────────

    @QtCore.Slot(str)
    def setTheme(self, theme):
        try:
            settings.update('theme', theme)
        except OSError:
            pass
        self.applyTheme()

    def applyTheme(self):
        # APPINSTALL_UI_DARK=1 forces dark mode for evidence capture,
        # overriding settings and system preference.
        if os.environ.get('APPINSTALL_UI_DARK') == '1':
            self._dark = True
        else:
            theme = settings.read().get('theme', 'auto')
            hints = QtGui.QGuiApplication.styleHints()
            if hasattr(hints, 'colorScheme'):
                system_dark = hints.colorScheme() == QtCore.Qt.ColorScheme.Dark
            else:
                # Qt 6.4 (Ubuntu 24.04) predates QStyleHints.colorScheme.
                palette = QtGui.QGuiApplication.palette()
                system_dark = palette.color(QtGui.QPalette.ColorRole.Window).lightness() < 128
            self._dark = (theme == 'dark') or (theme == 'auto' and system_dark)
        self.darkChanged.emit(self._dark)
        self.themeChanged.emit()

    # ── actions: every one routes through the normal entry point ────────

    @QtCore.Slot(str)
    def openApp(self, key):
        """Same handler as the widgets window: launch, report only failures."""
        app = self._model.app_record(key)
        try:
            manager.open_app(app)
        except Exception as error:
            self._set_status('Could not launch ' + app['name'] + ': ' + str(error))

    @QtCore.Slot(str)
    def showDetails(self, key):
        from manager import AppDetailsDialog
        _free_on_close(AppDetailsDialog(self._model.app_record(key),
                                        self.anchor)).open()

    @QtCore.Slot(str)
    def togglePin(self, key):
        favorites = set(settings.read().get('favorites', []))
        favorites.symmetric_difference_update({key})
        try:
            settings.update('favorites', sorted(favorites))
        except OSError:
            pass
        self._model.set_favorites(favorites)
        self._announce_count()

    @QtCore.Slot(str)
    def reinstallApp(self, key):
        self._guard(manager.reinstall_app, key, 'Reinstall failed', refresh=True)

    @QtCore.Slot(str)
    def updateApp(self, key):
        """My Applications' legacy action routes through the new review gate."""
        # GUI-F13: a stale key (removed by a concurrent refresh) must give
        # feedback, not raise an unhandled KeyError from the card menu.
        try:
            self._model.app_record(key)
        except KeyError:
            self._set_status('Application is no longer managed. Refresh the list.')
            return
        selected = self._updates.candidate(key)
        if selected is None or selected.state != update_engine.AVAILABLE:
            self._set_status(
                'Open the Updates tab and select Check now to review updates for this app.')
            return
        # GUI-F9: route by the record's backend (Flatpak / repository DEB-RPM /
        # AppImage) instead of assuming a Flatpak update for every card.
        self.requestManagedUpdate(key)

    @QtCore.Slot(str)
    def uninstallApp(self, key):
        """Open the existing UninstallDialog; only its selection is passed on."""
        try:
            app = self._model.app_record(key)
        except KeyError:
            self._set_status('Application is no longer managed. Refresh the list.')
            return
        if not manager.can_uninstall(app):
            self._set_status(
                'Uninstall is not supported for ' + app['format'] + ' applications.')
            return
        from manager import UninstallDialog
        dialog = _free_on_close(
            UninstallDialog(app, manager.uninstall_cleanup_items(app), self.anchor))
        dialog.accepted.connect(
            lambda: self._uninstall_confirmed(app, dialog.selected_paths()))
        dialog.open()

    def _uninstall_confirmed(self, app, cleanup):
        # GUI-F3: uninstall runs on a worker so the GUI stays responsive; a
        # second uninstall is refused while one is in flight.
        worker = self._uninstall_worker
        if worker is not None and worker.isRunning():
            self._set_status('An uninstall is already running. Wait for it to finish.')
            return
        worker = UninstallWorker(app, cleanup, self)
        self._uninstall_worker = worker
        self._set_status('Uninstalling ' + app['name'] + '…')
        worker.done.connect(self._uninstall_finished)
        worker.failed.connect(self._uninstall_failed)
        worker.finished.connect(self._uninstall_worker_dropped)
        _reap_when_finished(worker)
        worker.start()

    def _uninstall_finished(self, message):
        self._uninstall_worker = None
        self._set_status(str(message))
        self.refresh()

    def _uninstall_failed(self, error):
        self._uninstall_worker = None
        self._set_status('Uninstall failed: ' + str(error))

    def _uninstall_worker_dropped(self):
        # GUI-F17: clear the slot on `finished` too. run() only catches
        # Exception, so a BaseException escape skips done/failed; without this
        # the deleteLater from _reap_when_finished would free the worker while
        # the slot still references it, and the close gate / re-run guard would
        # then call isRunning() on a deleted C++ object.
        self._uninstall_worker = None

    @QtCore.Slot(str)
    def forgetRecord(self, key):
        """Explicitly forget a confirmed stale record (record-only removal).

        Owner physical-test finding (v2.0.1): applications removed outside
        AppInstall (e.g. a Flatpak uninstalled via the software center)
        stayed registered forever. The backend refuses anything that is not
        a confirmed stale entry; personal application data is never touched.
        """
        app = self._model.app_record(key)
        if not manager.can_forget(app):
            self._set_status(
                'This record is not a confirmed stale entry, so it was kept.')
            return
        answer = QtWidgets.QMessageBox.question(
            self.anchor, 'AppInstall',
            'Forget the record for "' + app['name'] + '"?\n\n'
            'Only the managed record is removed; personal application data '
            'is kept.',
            QtWidgets.QMessageBox.StandardButton.Yes
            | QtWidgets.QMessageBox.StandardButton.No,
            QtWidgets.QMessageBox.StandardButton.No)
        if answer != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        self._guard(lambda: manager.forget_stale_record(app), None,
                    'Forget Record failed', refresh=True)

    @QtCore.Slot(str)
    def showLogs(self, key):
        app = self._model.app_record(key)
        last = app.get('last_launch') or {}
        if not last.get('log'):
            self._set_status('No launch log is available for ' + app['name'] + '.')
            return
        manager._show_log(last['log'], self.anchor)

    @QtCore.Slot(str)
    def repairApp(self, key):
        self._guard(manager.repair_launcher, key, 'Repair failed', refresh=True)

    @QtCore.Slot(str)
    def addDesktopShortcut(self, key):
        self._guard(self._desktop_shortcut_add, key,
                    'Adding desktop shortcut failed')

    def _desktop_shortcut_add(self, app):
        import desktop_shortcuts
        path = desktop_shortcuts.add_shortcut(app)
        return f'Desktop shortcut added: {path}'

    @QtCore.Slot(str)
    def removeDesktopShortcut(self, key):
        self._guard(self._desktop_shortcut_remove, key,
                    'Removing desktop shortcut failed')

    def _desktop_shortcut_remove(self, app):
        import desktop_shortcuts
        removed = desktop_shortcuts.remove_shortcut(app)
        return 'Desktop shortcut removed: ' + ', '.join(removed)

    @QtCore.Slot(str)
    def openDiagnostics(self, key):
        # Same handler as the widgets window: spawn the diagnostics tool.
        import subprocess
        ui = Path(__file__).resolve().with_name('diagnostics_ui.py')
        subprocess.Popen([sys.executable, str(ui)], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)

    @QtCore.Slot(str)
    def showHealth(self, key):
        # GUI-F13: a stale key gives feedback instead of raising KeyError.
        try:
            app = self._model.app_record(key)
        except KeyError:
            self._set_status('Application is no longer managed. Refresh the list.')
            return
        # GUI-F4: the probe runs on a worker so the event loop stays live.
        # Signals connect to bound methods (queued across threads), matching
        # the other workers in this bridge.
        worker = self._health_worker
        if worker is not None and worker.isRunning():
            self._set_status('A container health check is already running.')
            return
        worker = ContainerHealthWorker(app, key, self)
        self._health_worker = worker
        self._set_status('Checking container health…')
        worker.ready.connect(self._health_ready)
        worker.failed.connect(self._health_failed)
        worker.finished.connect(self._health_worker_dropped)
        _reap_when_finished(worker)
        worker.start()

    def _health_worker_dropped(self):
        # GUI-F17: clear the slot on `finished` too (see _uninstall_worker_dropped);
        # a BaseException escape from run() skips ready/failed, and the slot must
        # not reference the worker once _reap_when_finished frees it. _health_ready
        # has already run (ready is emitted before finished) and copied app/key.
        self._health_worker = None

    def _health_ready(self, report):
        worker = self._health_worker
        self._health_worker = None
        if worker is None:
            return
        app, key = worker.app, worker.key
        if report is None:
            self._set_status(
                'Container health is not tracked for ' + app['format'] + ' applications.')
            return
        from manager import HealthDialog
        dialog = _free_on_close(HealthDialog(app, report, self.anchor))
        dialog.repair_requested.connect(lambda: self.repairContainer(key))
        dialog.reexport_requested.connect(lambda: self.reexportLauncher(key))
        dialog.open()

    def _health_failed(self, error):
        self._health_worker = None
        # ContainerBusyError already carries an actionable "operation is
        # active" message; surface it verbatim instead of double-prefixing.
        if 'container operation is active' in str(error):
            self._set_status(str(error))
        else:
            self._set_status('Container health check failed: ' + str(error))

    @QtCore.Slot(str)
    def repairContainer(self, key):
        self._guard(manager.repair_container_app, key,
                    'Container repair failed', refresh=True)

    @QtCore.Slot(str)
    def reexportLauncher(self, key):
        self._guard(manager.reexport_launcher, key,
                    'Launcher re-export failed', refresh=True)

    @QtCore.Slot()
    def installFromFile(self):
        """Same handler as the widgets window's header: the package picker
        routes the selection through the normal CLI package review."""
        manager.ui_style.open_package(self.anchor)

    @QtCore.Slot()
    def installFromUrl(self):
        """Same handler as the widgets window's header: UrlInstallDialog
        downloads, previews and installs through the normal backends."""
        dialog = manager.UrlInstallDialog(self.anchor)
        dialog.installed.connect(self.refresh)
        dialog.exec()

    def _guard(self, action, key, failure, refresh=False):
        """Run a backend action; report failures in the status line."""
        try:
            if key is None:
                message = action()
            else:
                message = action(self._model.app_record(key))
        except Exception as error:
            self._set_status(failure + ': ' + str(error))
            return
        self._set_status(str(message))
        if refresh:
            self.refresh()

    # ── drag and drop: same classification and batch dialog ──────────────

    @staticmethod
    def _local_paths(urls):
        paths = []
        for url in urls:
            if isinstance(url, str):
                paths.append(url)
            else:
                local = QtCore.QUrl(url).toLocalFile() if not isinstance(url, QtCore.QUrl) \
                    else url.toLocalFile()
                if local:
                    paths.append(local)
        return paths

    @QtCore.Slot(list, result=bool)
    def dropAcceptable(self, urls):
        """True when any dropped URL is a package file the old window accepts."""
        return any(manager.classify_package(p) for p in self._local_paths(urls))

    @QtCore.Slot(list)
    def dropPackages(self, urls):
        paths = [p for p in self._local_paths(urls) if manager.classify_package(p)]
        if not paths:
            self._set_status('No supported package files were dropped.')
            return
        from manager import BatchQueue, BatchQueueDialog
        if self._batch_dialog is not None and self._batch_dialog.isVisible():
            self._batch_dialog.append(paths)
            self._batch_dialog.raise_()
            return
        dialog = BatchQueueDialog(BatchQueue(paths), self.anchor)
        dialog.finished.connect(self._batch_closed)
        dialog.show()
        self._batch_dialog = dialog

    def _batch_closed(self, result=None):
        self._batch_dialog = None
        self.refresh()

    # ── AppInstall self-update: the widgets window's flow, verbatim ──────

    @QtCore.Slot(bool)
    def checkUpdates(self, manual=True):
        failed_install = self._update_status in (
            'Update did not complete', 'Update installation failed: timeout')
        if self._update_operation or (self._update_tag and not (manual and failed_install)):
            return
        if failed_install:
            self._update_tag = ''
            self.updateTagChanged.emit('')
        if not manual:
            preferences = settings.read()
            last_check = preferences.get('last_update_check', 0)
            if time.time() - last_check < manager.UPDATE_TTL_SECONDS:
                cached = preferences.get('update_check_result')
                self._update_tag = cached['tag'] if cached else ''
                if self._update_tag:
                    self._update_status = 'AppInstall ' + self._update_tag + ' is available'
                elif cached:
                    self._update_status = 'AppInstall is up to date'
                else:
                    self._update_status = 'Update status has not been checked'
                self.updateTagChanged.emit(self._update_tag)
                self.updateStatusChanged.emit(self._update_status)
                return
        if not self._update_helper.is_file():
            self._update_status = 'Update check is unavailable in this installation'
            self.updateStatusChanged.emit(self._update_status)
            return
        self._update_operation = 'check'
        self._update_manual = manual
        self._update_status = 'Checking for updates…'
        self.updateStatusChanged.emit(self._update_status)
        self._update_action_visible = False
        self.updateActionVisibleChanged.emit(False)
        executable, argv = update_process_command(
            self._update_helper, ['--desktop-check'])
        self._update_process.start(executable, argv)
        self._update_process.closeWriteChannel()
        self._update_timeout.start()

    @QtCore.Slot()
    def installUpdate(self):
        if self._update_operation or not self._update_tag:
            return
        # Portable source installs use the same user-owned recoverable
        # registration transaction on every supported host. Ask separately:
        # unlike native packages, this replaces the installed user-source files.
        if self._update_helper.name == 'portable_update.py':
            answer = QtWidgets.QMessageBox.question(
                self.anchor, 'Update portable AppInstall',
                'Download and verify AppInstall ' + self._update_tag + ' from '
                'the official stable release, then replace this user-source '
                'installation? Your managed apps and settings are preserved. '
                'The archive checksum checks integrity, not developer identity.',
                QtWidgets.QMessageBox.StandardButton.Yes |
                QtWidgets.QMessageBox.StandardButton.No,
                QtWidgets.QMessageBox.StandardButton.No)
            if answer != QtWidgets.QMessageBox.StandardButton.Yes:
                return
        self._update_operation = 'install'
        self._update_status = 'Installing AppInstall ' + self._update_tag + '…'
        self.updateStatusChanged.emit(self._update_status)
        executable, argv = update_process_command(
            self._update_helper, ['--desktop-update', self._update_tag])
        self._update_process.start(executable, argv)
        self._update_process.closeWriteChannel()
        self._update_timeout.start()

    def _update_timed_out(self):
        operation = self._update_operation
        if operation not in ('check', 'install'):
            return
        self._update_operation = ''
        self._update_action_visible = True
        self.updateActionVisibleChanged.emit(True)
        terminate_update_tree(self._update_process)
        if operation == 'install':
            self._update_status = 'Update installation failed: timeout'
            self.updateStatusChanged.emit(self._update_status)
            self._show_update_details(
                'Update installation timed out',
                'The AppInstall update did not finish within 150 seconds. '
                'The process was stopped; you can try again.')
            return
        self._update_status = 'Update check failed: timeout'
        self.updateStatusChanged.emit(self._update_status)
        if self._update_manual:
            self._show_update_details(
                'Update check timed out',
                'The AppInstall update check did not finish within 150 seconds. '
                'Check your network or GitHub status, then try again.')

    def _update_finished(self, exit_code, exit_status):
        self._update_timeout.stop()
        operation, self._update_operation = self._update_operation, ''
        output = bytes(self._update_process.readAll()).decode(errors='replace')
        self._update_action_visible = True
        self.updateActionVisibleChanged.emit(True)
        ok = exit_code == 0 and exit_status == QtCore.QProcess.ExitStatus.NormalExit
        if operation == 'check':
            match = re.search(r'^APPINSTALL_UPDATE=(v[0-9]+\.[0-9]+\.[0-9]+)$', output, re.M)
            # Store the timestamp and result together; failures invalidate
            # any earlier success rather than implying "up to date".
            try:
                preferences = settings.read()
                checked_at = int(time.time())
                preferences['last_update_check'] = checked_at
                preferences['update_check_result'] = (
                    {'checked_at': checked_at, 'tag': match[1] if match else ''}
                    if ok else None)
                settings.write(preferences)
            except OSError:
                pass
            if ok and match:
                self._update_tag = match[1]
                self._update_status = 'AppInstall ' + match[1] + ' is available'
                self.updateTagChanged.emit(match[1])
                self.updateStatusChanged.emit(self._update_status)
                self._notify_update(match[1])
            elif ok:
                self._update_status = 'AppInstall is up to date'
                self.updateStatusChanged.emit(self._update_status)
            else:
                category, title, action = classify_self_update_error(output)
                self._update_status = (title if category == 'recovery-required'
                                       else 'Update check failed: ' + category)
                self.updateStatusChanged.emit(self._update_status)
                if self._update_manual:
                    self._show_update_details(
                        title, action + '\n\nDiagnostic output:\n' + output[-8000:])
        elif operation == 'install':
            tag = self._update_tag
            if not ok or ('APPINSTALL_UPDATED=' + tag) not in output.splitlines():
                category, title, action = classify_self_update_error(output)
                if category == 'recovery-required':
                    self._update_tag = ''
                    self.updateTagChanged.emit('')
                    try:
                        settings.update('update_check_result', None)
                    except OSError:
                        pass
                    self._update_status = title
                    self.updateStatusChanged.emit(title)
                    self._show_update_details(title, action + '\n\nDiagnostic output:\n' + output[-8000:])
                    return
                # The update is still available; keep the banner actionable.
                self._update_status = 'Update did not complete'
                self.updateStatusChanged.emit(self._update_status)
                return
            self._update_tag = ''
            try:
                settings.update('update_check_result', None)
            except OSError:
                pass
            self.updateTagChanged.emit('')
            self._update_status = 'AppInstall ' + tag + ' installed. Reopen AppInstall to use it.'
            self.updateStatusChanged.emit(self._update_status)
            self._show_update_details('What’s new in AppInstall ' + tag,
                                      release_notes(tag))

    def _notify_update(self, tag):
        """Best-effort desktop notification, honouring the user setting."""
        if not settings.read().get('notifications', False):
            return
        # GUI-F11: notify-send runs asynchronously via QProcess so a wedged
        # notification daemon cannot freeze the GUI (the old subprocess.run
        # could block up to its 5 s timeout on the event loop). QProcess reaps
        # the child on exit; deleteLater frees the wrapper.
        try:
            process = QtCore.QProcess(self)
            process.finished.connect(process.deleteLater)
            process.start('notify-send',
                          ['AppInstall', 'Version ' + tag + ' is available'])
        except (OSError, RuntimeError):
            pass

    def _show_update_details(self, title, text):
        """Same dialog the widgets window uses for update details/notes."""
        message = QtWidgets.QMessageBox(self.anchor)
        message.setWindowTitle('AppInstall')
        message.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        message.setText(title)
        message.setDetailedText(text[-12000:])
        if title.startswith('What’s new'):
            message.setInformativeText(text[:2500])
        message.exec()

    # ── close guard: the widgets window's closeEvent, as a slot ─────────

    @QtCore.Slot(result=bool)
    def allowClose(self):
        """True when the window may close now. A batch review with a running
        pipeline is cancelled first (the close is ignored once); an
        AppInstall upgrade in progress blocks closing; a running update
        check is killed, then the close proceeds."""
        if self.appUpdateRunning:
            self._set_app_update_status(
                'Finish the running application update before closing. '
                'Do not interrupt a package transaction or an atomic AppImage replacement.')
            return False
        if self._uninstall_worker is not None and self._uninstall_worker.isRunning():
            self._set_status(
                'Finish the running uninstall before closing. Do not interrupt a '
                'package transaction.')
            return False
        if self._health_worker is not None and self._health_worker.isRunning():
            self._set_status('Finish the running container health check before closing.')
            return False
        if (self._appimage_prepare_worker is not None
                and self._appimage_prepare_worker.isRunning()):
            self._set_app_update_status(
                'AppImage download is still staging. Close after preparation '
                'and its review dialog have finished.')
            return False
        for worker in (self._app_update_worker, self._flatpak_preflight_worker,
                       self._repository_preview_worker):
            if worker is not None and worker.isRunning():
                worker.requestInterruption()
                self._set_app_update_status(
                    'Cancelling application update check; close after it finishes.')
                return False
        if self._catalog_initializing and self._catalog_worker is not None \
                and self._catalog_worker.isRunning():
            self._set_catalog_status('Preparing repository metadata; close after setup completes.')
            return False
        if self._batch_dialog is not None and \
                getattr(self._batch_dialog, 'process', None) is not None:
            self._batch_dialog.reject()
            return False
        if self._update_operation == 'install':
            self._set_status('AppInstall is updating. Closing is blocked until it finishes.')
            return False
        if self._update_operation == 'check':
            self._update_manual = False
            terminate_update_tree(self._update_process)
            # GUI-F20: the tree is already killed; only a short grace is needed
            # to let QProcess reap it. The old 1 s waitForFinished blocked the
            # close on the GUI thread for no benefit.
            self._update_process.waitForFinished(200)
        # GUI-F8: never let a running inventory loader be destroyed mid-flight.
        # It is read-only, so ask it to stop and join it; if it has not finished
        # within the grace period, block this close and retry on the next one.
        if self._loader is not None and self._loader.isRunning():
            self._loader.requestInterruption()
            if not self._loader.wait(3000):
                self._set_status('Finishing the inventory load; close again in a moment.')
                return False
        return True

    @QtCore.Slot()
    def shutdownInventoryLoader(self):
        """Join the inventory loader before QApplication tears down QThreads."""
        if self._loader is not None and self._loader.isRunning():
            self._loader.requestInterruption()
            self._loader.wait(5000)

    @QtCore.Slot()
    def terminate_child_processes(self):
        """GUI-F21: reap any running package subprocess before the app exits so
        a killed AppInstall never orphans a ``flatpak update`` or a self-update
        helper. Each runs in its own process group (setsid), so the whole
        subtree is terminated with a blocking SIGTERM→SIGKILL grace. Safe to
        call when nothing is running."""
        not_running = QtCore.QProcess.ProcessState.NotRunning
        if self._flatpak_process.state() != not_running:
            self._flatpak_cancelled = True
        for process in (self._flatpak_process, self._update_process):
            if process.state() != not_running:
                _reap_process(process)


def main():
    args = sys.argv[1:]
    smoke = '--smoke' in args
    shot = None
    if '--screenshot' in args:
        index = args.index('--screenshot')
        if index + 1 < len(args):
            shot = args[index + 1]
    if smoke or shot is not None:
        # Strip Qt-incompatible flags before constructing QApplication.
        filtered = []
        skip_next = False
        for a in args:
            if skip_next:
                skip_next = False
                continue
            if a == '--smoke':
                continue
            if a == '--screenshot':
                skip_next = True
                continue
            filtered.append(a)
        sys.argv = [sys.argv[0]] + filtered
        # Deterministic headless run for CI: no windowing system required,
        # and the auto update checks must never touch the network.
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        os.environ['APPINSTALL_DISABLE_UPDATE_TIMER'] = '1'

    app = QtWidgets.QApplication(sys.argv)
    app.setApplicationName('AppInstall')
    app.setDesktopFileName('io.github.aboodmohd.AppInstall')
    app.setOrganizationName('AppInstall')

    anchor = QtWidgets.QWidget()
    bridge = Bridge(anchor)
    bridge.applyTheme()
    bridge.refresh()
    app.aboutToQuit.connect(bridge.shutdownCatalog)
    app.aboutToQuit.connect(bridge.shutdownInventoryLoader)

    # GUI-F21: catch termination signals so a killed AppInstall reaps its
    # package subprocesses instead of orphaning a running flatpak update or
    # self-update helper. Fallback path: a plain Python handler, which runs
    # whenever the interpreter loop gets a chance.
    def _handle_shutdown_signal(signum, frame):
        try:
            bridge.terminate_child_processes()
        except Exception:
            pass
        try:
            app.quit()
        except Exception:
            pass

    for _sig in (signal.SIGTERM, signal.SIGINT):
        try:
            signal.signal(_sig, _handle_shutdown_signal)
        except (OSError, ValueError):  # e.g. non-main thread; best effort only
            pass

    # Primary path during app.exec(): CPython only runs Python signal handlers
    # when the main thread's interpreter loop executes, but app.exec() blocks in
    # a C call, so a plain handler never fires while the event loop runs.
    # signal.set_wakeup_fd makes the C-level handler write the signal number to a
    # pipe (async-signal-safe), and a QSocketNotifier wakes the event loop to run
    # the real cleanup. The pipe fds and notifier are locals of main(), which
    # stays alive for the whole app lifetime, so the references are never GC'd.
    try:
        _wake_r, _wake_w = os.pipe()
        os.set_blocking(_wake_r, False)
        os.set_blocking(_wake_w, False)
        signal.set_wakeup_fd(_wake_w)
        _wake_notifier = QtCore.QSocketNotifier(
            _wake_r, QtCore.QSocketNotifier.Type.Read)

        def _drain_shutdown_signal():
            try:
                os.read(_wake_r, 4096)  # drain all pending signal numbers
            except OSError:
                pass
            _wake_notifier.setEnabled(False)
            try:
                bridge.terminate_child_processes()
            except Exception:
                pass
            try:
                app.quit()
            except Exception:
                pass

        _wake_notifier.activated.connect(_drain_shutdown_signal)
    except (OSError, ValueError, AttributeError):
        # Best effort only: the plain handler above still applies.
        pass

    def _log_qml_message(mode, context, message):
        # QML errors would otherwise be silent on a failed engine.load.
        print('QML: ' + message, file=sys.stderr, flush=True)

    QtCore.qInstallMessageHandler(_log_qml_message)
    engine = QtQml.QQmlApplicationEngine()
    engine.rootContext().setContextProperty('bridge', bridge)
    engine.rootContext().setContextProperty('appsModel', bridge.model)
    engine.rootContext().setContextProperty('catalogModel', bridge.catalogModel)
    engine.addImportPath(str(QML_DIR.parent))
    engine.load(str(QML_DIR / 'main.qml'))
    if not engine.rootObjects():
        if smoke:
            print('QML smoke: main.qml failed to load', flush=True)
            sys.exit(4)
        sys.exit(1)

    window = engine.rootObjects()[0]
    window.setIcon(QtGui.QIcon.fromTheme('io.github.aboodmohd.AppInstall'))
    if shot:
        # Same delayed-grab contract as the widgets window's --screenshot:
        # wait for the async inventory load to land, then save the window
        # image and quit. Uses QQuickWindow.grabWindow() which renders via
        # the scene graph and works on both X11 and Wayland compositors
        # (Weston, KWin) without requiring a native window handle.
        def grab():
            pixmap = window.grabWindow()
            if pixmap.isNull():
                print('ERROR: screenshot capture failed (null pixmap)', flush=True)
                app.quit()
                sys.exit(1)
            pixmap.save(shot)
            print('DEBUG: screenshot saved to', shot, flush=True)
            app.quit()
        QtCore.QTimer.singleShot(1500, grab)
    elif smoke:
        # The scene came up with no missing QML modules: quit cleanly.
        print('QML smoke: main.qml loaded', flush=True)
        QtCore.QTimer.singleShot(300, app.quit)
    sys.exit(app.exec())


if __name__ == '__main__':
    main()
