"""Crash-recoverable per-user source file publication.

All payloads are staged and fsynced before replacing any deployed file. Existing
files are hard-linked to adjacent backups; a journal makes interrupted updates
recoverable on the next registration. Multiple file replacements are not
globally atomic, and this does not cover third-party launcher migrations.
"""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import uuid


class SourceTransactionError(RuntimeError):
    """A persisted source update cannot be recovered safely."""


def file_digest(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(65536), b''):
            digest.update(chunk)
    return digest.hexdigest()


def sync_dir(path):
    """Persist directory entry updates where supported by the filesystem."""
    fd = os.open(str(path), os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0))
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class SourceTransaction:
    def __init__(self, state, targets):
        self.state = Path(state)
        self.allowed = {str(Path(path).absolute()) for path in targets}
        self.txdir = self.state / '.source-update'
        self.journal = self.txdir / 'journal.json'
        self.done = self.txdir / 'committed'
        self.quarantine = self.state / '.source-update-quarantine'
        self.lock = None

    def __enter__(self):
        self.state.mkdir(parents=True, exist_ok=True)
        self.lock = (self.state / '.source-update.lock').open('a')
        try:
            fcntl.flock(self.lock.fileno(), fcntl.LOCK_EX)
            self.recover()
            return self
        except BaseException:
            self.lock.close()
            self.lock = None
            raise

    def __exit__(self, exc_type, exc, tb):
        fcntl.flock(self.lock.fileno(), fcntl.LOCK_UN)
        self.lock.close()
        self.lock = None

    def _quarantine_journal(self):
        """Preserve a corrupt journal outside the recovery path, never use it."""
        directory = self.quarantine
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        if directory.is_symlink():
            raise SourceTransactionError(
                'Source update quarantine directory is unsafe: ' + str(directory))
        preserved = directory / ('journal-' + uuid.uuid4().hex + '.json')
        os.replace(self.journal, preserved)
        sync_dir(directory)
        if self.txdir.exists():
            sync_dir(self.txdir)
        return preserved

    def _entries(self):
        try:
            records = json.loads(self.journal.read_text(encoding='utf-8'))
        except (OSError, ValueError, UnicodeError) as error:
            raise SourceTransactionError(
                'Source update journal is not valid JSON: ' + str(error)) from error
        if (not isinstance(records, dict) or records.get('format') != 2
                or not isinstance(records.get('entries'), list)):
            raise SourceTransactionError('Source update journal format is unsupported.')
        records = records['entries']
        seen = set()
        for item in records:
            if (not isinstance(item, dict) or not isinstance(item.get('target'), str)
                    or item['target'] not in self.allowed or item['target'] in seen):
                raise SourceTransactionError(
                    'Source update journal contains an unexpected path.')
            target = Path(item['target'])
            seen.add(item['target'])
            if target.resolve() != target or (target.exists() and not target.is_file()):
                raise SourceTransactionError('Source update target is redirected or not a file.')
            if type(item.get('existed')) is not bool or type(item.get('delete')) is not bool:
                raise SourceTransactionError('Source update journal flags are invalid.')
            for field, required in (('stage', not item['delete']), ('backup', item['existed'])):
                value = item.get(field)
                digest = item.get(field + '_sha256')
                if not required and value == '' and digest == '':
                    continue
                if (not required or not isinstance(value, str)
                        or not isinstance(digest, str)
                        or not re.fullmatch(r'[0-9a-f]{64}', digest)):
                    raise SourceTransactionError(f'Source update {field} field is invalid.')
                path = Path(value)
                prefix = f'.{target.name}.appinstall-{field}-'
                suffix = r'[0-9a-f]{32}' if field == 'backup' else r'[a-z0-9_]{8}'
                if (path.parent != target.parent or path.resolve() != path
                        or not re.fullmatch(re.escape(prefix) + suffix, path.name)
                        or (path.exists() and not path.is_file())):
                    raise SourceTransactionError(f'Source update {field} path is unexpected.')
        return records

    def _mark_done(self):
        with self.done.open('w') as stream:
            stream.write('complete\n')
            stream.flush()
            os.fsync(stream.fileno())
        sync_dir(self.txdir)

    def _cleanup(self, entries):
        for item in entries:
            if item['stage']:
                Path(item['stage']).unlink(missing_ok=True)
            if item.get('backup'):
                Path(item['backup']).unlink(missing_ok=True)
        self.journal.unlink(missing_ok=True)
        self.done.unlink(missing_ok=True)
        try:
            self.txdir.rmdir()
        except OSError:
            pass

    def recover(self):
        """Restore original files after a killed or interrupted source update."""
        if self.quarantine.exists() or self.quarantine.is_symlink():
            raise SourceTransactionError(
                f'Recovery is blocked by the quarantined source update at {self.quarantine}. '
                'Preserve the quarantine and adjacent backups. Have the deployment '
                'verified before archiving the quarantine outside AppInstall state and retrying.')
        if not self.journal.exists():
            if self.done.exists():
                self.done.unlink()
            return False
        try:
            entries = self._entries()
        except SourceTransactionError as error:
            if not self.journal.exists():
                raise
            preserved = self._quarantine_journal()
            raise SourceTransactionError(
                str(error) + ' The corrupt journal was preserved at ' +
                str(preserved) + '; no source files were changed during recovery. '
                'Further source operations are blocked pending repair.') from error
        if not self.done.exists():
            # Check every backup before touching any destination. A missing
            # backup leaves the active journal in place and blocks retries.
            for item in entries:
                if item['existed'] and not Path(item['backup']).is_file():
                    raise SourceTransactionError(
                        'Source update recovery needs missing backup '+item['backup']+
                        '. Restore it or seek support before retrying; no files were changed.')
                for field in ('stage', 'backup'):
                    if item[field]:
                        path = Path(item[field])
                        if path.exists() and file_digest(path) != item[field + '_sha256']:
                            raise SourceTransactionError(f'Source update {field} contents changed: {path}')
                target = Path(item['target'])
                if target.exists() and file_digest(target) not in (
                        item['stage_sha256'], item['backup_sha256']):
                    raise SourceTransactionError(f'Source update target contents changed: {target}')
            for item in reversed(entries):
                target = Path(item['target'])
                if item['existed']:
                    backup = Path(item['backup'])
                    restored = target.with_name('.'+target.name+'.appinstall-restore-'+uuid.uuid4().hex)
                    try:
                        os.link(backup, restored)
                        os.replace(restored, target)
                    finally:
                        restored.unlink(missing_ok=True)
                else:
                    target.unlink(missing_ok=True)
                sync_dir(target.parent)
            self._mark_done()
        self._cleanup(entries)
        return True

    def _publish(self, stage, target):
        """Isolated seam for fault-injection tests."""
        os.replace(stage, target)

    def apply(self, changes):
        """Publish mapping Path -> (bytes, mode) or None (delete)."""
        if self.journal.exists():
            raise RuntimeError('Pending source update journal was not recovered.')
        entries = []
        committed = False
        journal_ready = False
        self.txdir.mkdir(parents=True, exist_ok=True)
        try:
            for name, payload in changes.items():
                target = Path(name).absolute()
                if str(target) not in self.allowed:
                    raise ValueError('Unexpected source update destination: '+str(target))
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.is_symlink() or (target.exists() and not target.is_file()):
                    raise RuntimeError('Refusing to replace non-regular file: '+str(target))
                existed = target.exists()
                item = dict(target=str(target), stage='', backup='', existed=existed,
                            delete=payload is None, stage_sha256='', backup_sha256='')
                entries.append(item)
                if payload is not None:
                    content, mode = payload
                    fd, name = tempfile.mkstemp(
                        prefix='.'+target.name+'.appinstall-stage-', dir=str(target.parent))
                    item['stage'] = name
                    item['stage_sha256'] = hashlib.sha256(content).hexdigest()
                    with os.fdopen(fd, 'wb') as stream:
                        stream.write(content)
                        stream.flush()
                        os.fchmod(stream.fileno(), mode)
                        os.fsync(stream.fileno())
                if existed:
                    backup = target.with_name(
                        '.'+target.name+'.appinstall-backup-'+uuid.uuid4().hex)
                    os.link(target, backup, follow_symlinks=False)
                    item['backup'] = str(backup)
                    item['backup_sha256'] = file_digest(backup)
                sync_dir(target.parent)

            # Write and fsync the recovery instructions before publishing.
            pending = self.txdir / ('journal-'+uuid.uuid4().hex+'.tmp')
            with pending.open('w') as stream:
                json.dump({'format': 2, 'entries': entries}, stream)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(pending, self.journal)
            journal_ready = True
            sync_dir(self.txdir)

            for item in entries:
                target = Path(item['target'])
                if item['delete']:
                    target.unlink(missing_ok=True)
                else:
                    self._publish(item['stage'], target)
                sync_dir(target.parent)
            self._mark_done()
            committed = True
        except BaseException as error:
            if journal_ready:
                try:
                    self.recover()
                except Exception as recovery_error:
                    raise RuntimeError(
                        'Source update failed and recovery was incomplete: '+
                        str(recovery_error)+'. Preserve '+str(self.txdir)
                    ) from error
            raise
        finally:
            if not journal_ready:
                self._cleanup(entries)
            elif committed:
                # Publish succeeded. A failed cleanup can be retried next run.
                try:
                    self._cleanup(entries)
                except OSError:
                    pass
