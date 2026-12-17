"""Read-only recovery-journal discovery (M4 foundation, consumed by M5 doctor).

AppInstall has three durable journal mechanisms, each authoritative for its
own subsystem:

- SourceTransaction journal (``<data>/appinstall/.source-update/journal.json``)
  for AppInstall's own source install/uninstall publication;
- container pending-export journal
  (``<data>/appinstall/containers/pending-export.json``) for DEB/RPM
  launcher exports, with ``export-quarantine-*`` preserved evidence;
- signed portable-update pending evidence
  (``<state>/appinstall/portable-update-pending``).

Lock ordering (never acquire in the reverse direction):
portable-update lock -> source-transaction lock -> container operation lock
-> launch-monitor registry lock; the AppImage operation lock is taken
inside the container-operation guard during uninstall. This module only
*reads* journal state: it never starts containers, never deletes journals,
quarantine evidence, locks, or orphaned generations, and never mutates
anything. Recovery itself stays with the owning subsystem
(SourceTransaction.recover, Engine resume/quarantine, portable reconcile).
"""
import json
import os
import re
from pathlib import Path

# Path tokens mentioning an AppInstall generation directory (used to follow
# launcher-record desktop files back to the generation they run).
_GENERATION_TOKEN = re.compile(r'[^\s"\']*\.appinstall-[^\s"\']*')


def _data_home():
    return Path(os.environ.get('XDG_DATA_HOME', Path.home() / '.local/share'))


def _state_home():
    return Path(os.environ.get('XDG_STATE_HOME', Path.home() / '.local/state'))


def _entry(kind, path, status, detail='', **extra):
    entry = {'kind': kind, 'path': str(path), 'status': status, 'detail': detail}
    entry.update(extra)
    return entry


def _parse_status(path):
    """('ok', value) | ('corrupt', error-class) | ('missing', None)."""
    try:
        return 'ok', json.loads(Path(path).read_text())
    except FileNotFoundError:
        return 'missing', None
    except (OSError, ValueError) as error:
        return 'corrupt', error.__class__.__name__


def _referenced_generations(appinstall_data):
    """Realpathed generation paths referenced by completed installs.

    Read-only. A generation counts as referenced when a completed install
    manifest (record JSON) names it through its ``generation`` field or keeps
    its ``target`` inside it, or when a launcher record's managed desktop
    file mentions a path inside it. Unparseable records establish no
    reference; they never cause a deletion (the orphan scan stays advisory).
    """
    referenced = set()

    def _add(path):
        try:
            referenced.add(os.path.realpath(str(path)))
        except (OSError, ValueError):
            pass

    for record in sorted(appinstall_data.glob('*.json')):
        try:
            info = json.loads(record.read_text())
        except (OSError, ValueError):
            continue
        if not isinstance(info, dict):
            continue
        generation = info.get('generation')
        if isinstance(generation, str) and generation:
            _add(generation)
        target = info.get('target')
        if isinstance(target, str) and target:
            parent = Path(target).parent
            if parent.name.startswith('.appinstall-'):
                _add(parent)

    try:
        launchers = json.loads((appinstall_data / 'launchers.json').read_text())
    except (OSError, ValueError):
        launchers = {}
    if isinstance(launchers, dict):
        for entry in launchers.values():
            desktop = entry.get('desktop') if isinstance(entry, dict) else None
            if not isinstance(desktop, str) or not desktop:
                continue
            try:
                text = Path(desktop).read_text(errors='replace')
            except OSError:
                continue
            for token in _GENERATION_TOKEN.findall(text):
                # Desktop values are "key=value"; strip a leading key/option
                # prefix so Icon=/path, Exec=... --dir=/path etc. yield paths.
                token = re.sub(r'^[A-Za-z0-9_-]+=', '', token)
                candidate = Path(token)
                generation = (candidate if candidate.name.startswith('.appinstall-')
                              else candidate.parent)
                _add(generation)
    return referenced


def journal_report(data_home=None, state_home=None, appimages_dir=None):
    """Classify every known journal/evidence location without mutating."""
    data_home = Path(data_home) if data_home else _data_home()
    state_home = Path(state_home) if state_home else _state_home()
    appinstall_data = data_home / 'appinstall'
    entries = []

    # Source-transaction journal + quarantine.
    journal = appinstall_data / '.source-update' / 'journal.json'
    status, value = _parse_status(journal)
    if status == 'ok':
        entries.append(_entry('source-transaction', journal, 'pending',
                              'Recovered automatically on the next source transaction'))
    elif status == 'corrupt':
        entries.append(_entry('source-transaction', journal, 'corrupt',
                              f'Unreadable journal ({value}); quarantined on next run'))
    quarantine = appinstall_data / '.source-update-quarantine'
    if quarantine.is_dir():
        try:
            preserved = sorted(p.name for p in quarantine.iterdir() if p.is_file())
        except OSError:
            preserved = []
        if preserved:
            entries.append(_entry('source-transaction-quarantine', quarantine, 'quarantined',
                                  'Preserved corrupt journals block further source updates',
                                  files=preserved))

    # Container export journal + quarantine + interrupted operations.
    containers = appinstall_data / 'containers'
    pending_export = containers / 'pending-export.json'
    status, value = _parse_status(pending_export)
    if status == 'ok':
        entries.append(_entry('container-export', pending_export, 'pending',
                              'Resumed or quarantined on the next container operation'))
    elif status == 'corrupt':
        entries.append(_entry('container-export', pending_export, 'corrupt',
                              f'Unreadable export journal ({value})'))
    if containers.is_dir():
        for quarantined in sorted(containers.glob('export-quarantine-*')):
            entries.append(_entry('container-export-quarantine', quarantined, 'quarantined',
                                  'Export conflict evidence preserved for manual repair'))
        status, registry = _parse_status(containers / 'registry.json')
        if status == 'ok' and isinstance(registry, dict):
            interrupted = sorted(key for key, record in registry.items()
                                 if isinstance(record, dict)
                                 and record.get('status') in ('installing', 'removing', 'updating'))
            if interrupted:
                entries.append(_entry('container-registry', containers / 'registry.json',
                                      'interrupted',
                                      'Operations interrupted mid-transaction (marked needs-repair on next open)',
                                      keys=interrupted))
        elif status == 'corrupt':
            entries.append(_entry('container-registry', containers / 'registry.json',
                                  'corrupt', f'Unreadable container registry ({registry})'))

    # Signed portable-update pending evidence.
    portable_pending = state_home / 'appinstall' / 'portable-update-pending'
    if os.path.lexists(portable_pending):
        entries.append(_entry('portable-update', portable_pending, 'pending',
                              'Signed evidence retained; reconcile_trust verifies before any retry'))

    # Possible orphaned AppImage generations (never auto-deleted here). A
    # generation referenced by a completed install manifest or launcher record
    # is healthy and is never flagged; only genuinely unreferenced
    # generations are surfaced, always as advisory "verify before removal".
    if appimages_dir is None:
        appimages_dir = Path(os.environ.get('APPINSTALL_APPIMAGES', Path.home() / 'Applications'))
    appimages_dir = Path(appimages_dir)
    if appimages_dir.is_dir():
        referenced = _referenced_generations(appinstall_data)
        for generation in sorted(appimages_dir.glob('.appinstall-*')):
            if generation.is_dir() and not generation.is_symlink():
                if os.path.realpath(str(generation)) in referenced:
                    continue
                entries.append(_entry('appimage-generation', generation, 'possible-orphan',
                                      'Staging generation not referenced by a completed install; '
                                      'verify before removal'))

    healthy = all(entry['status'] not in ('pending', 'corrupt', 'quarantined', 'interrupted')
                  for entry in entries)
    return {'schema': 1, 'healthy': healthy, 'journals': entries}
