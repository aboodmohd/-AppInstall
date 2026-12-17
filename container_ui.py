#!/usr/bin/env python3
"""Container workflow (deb/rpm via Distrobox) in the shared AppInstall interface."""
import json
import os
from pathlib import Path
import sys
try:
    from qt_compat import QtCore, Signal, Slot
    QThread = QtCore.QThread
    Qt = QtCore.Qt
    QTimer = QtCore.QTimer
    from qt_compat import QtGui
    QIcon = QtGui.QIcon
    from qt_compat import QtWidgets
    QApplication = QtWidgets.QApplication
    QDialog = QtWidgets.QDialog
    QVBoxLayout = QtWidgets.QVBoxLayout
    QHBoxLayout = QtWidgets.QHBoxLayout
    QLabel = QtWidgets.QLabel
    QPushButton = QtWidgets.QPushButton
    QPlainTextEdit = QtWidgets.QPlainTextEdit
    QMessageBox = QtWidgets.QMessageBox
    QInputDialog = QtWidgets.QInputDialog
    QProgressBar = QtWidgets.QProgressBar
    QFrame = QtWidgets.QFrame
except ImportError as error:
    print('PySide6 or PyQt6 is required for the package workflow window: '+str(error), file=sys.stderr)
    sys.exit(3)
from container_backend import Engine, inspect_package, PROGRESS, LauncherExportError, private_package, registry_record
import ui_style
import result_ui


def classify(message):
    """Map a raw failure line to a user-facing problem category."""
    text=message.lower()
    if text.startswith('missing required host tools:'): return 'Missing backend tools'
    # Owner physical-test finding (v2.0.1): a lookup for a record that simply
    # does not exist is not a package/compatibility problem. Checked before the
    # generic keywords so a looked-up path containing e.g. "container" or "disk"
    # is not misrouted.
    if 'no appinstall record or package file named' in text: return 'Record not found'
    if 'permission' in text or 'denied' in text: return 'Permission problem'
    if 'network' in text or 'curl' in text or 'http' in text or 'download' in text: return 'Network or repository problem'
    if 'no space' in text or 'disk' in text or 'full' in text: return 'Not enough storage'
    if 'container' in text or 'distrobox' in text or 'podman' in text: return 'Container setup problem'
    return 'Package or compatibility problem'


def failure_context(args, info):
    """Display package-validation failures separately from install/repair failures."""
    if info is not None:
        return info.get('name', 'Package'), None
    action = args[0] if args else ''
    if action == '--info':
        # An information lookup is never an installation failure (owner
        # physical-test finding): name the looked-up ID and the lookup.
        return (args[1] if len(args) > 1 else 'Package'), 'Could not show package details'
    if action and not action.startswith('--'):
        return Path(action).name, 'Package validation failed'
    return 'Container operation', None


class Job(QThread):
    done = Signal(object)
    failed = Signal(str)
    progress = Signal(str)
    def __init__(self, callback, parent=None):
        # Keep the QThread wrapper owned by the GUI until the thread finishes.
        super().__init__(parent); self.callback=callback
    def run(self):
        # Do not retain a PySide6 bound signal emitter in this worker thread's
        # context after QThread finishes. That can outlive the QObject wrapper.
        token = PROGRESS.set(self.progress.emit)
        try:
            self.value = self.callback()
            self.error = None
            self.done.emit(self.value)
        except BaseException as error:
            self.error = error
            self.failed.emit(str(error))
        finally:
            PROGRESS.reset(token)


class Workflow(result_ui.EmberDialog):
    def __init__(self, args, shot=None):
        super().__init__()
        self.args, self.shot = args, shot
        self.engine = self.info = self.job = None
        self.jobs = []
        self.batch_result = 75
        self.stage = 'preview'
        self.logs = []
        self.data = dict(name=failure_context(args, None)[0])
        self.retry_callback = None
        self.requested.connect(self._request_action)
        self.work(self.read, self.preview, 'Validating package')

    def _release_engine(self):
        if self.engine is not None and not self.jobs:
            self.engine.close()
            self.engine = None

    def closeEvent(self, event):
        if self.jobs:
            event.ignore()
        else:
            self._release_engine()
            super().closeEvent(event)

    def reject(self):
        if not self.jobs:
            self._release_engine()
            super().reject()

    def work(self, callback, success, label=''):
        if self.jobs:
            return
        self.present('installing', dict(self.data, stageText=label, actions=[], primaryLabel=''))
        self.retry_callback = self._retry_read if callback == self.read else None
        self.job = Job(callback, self)
        self.jobs.append(self.job)
        self._success = success
        self.job.progress.connect(self._progress)
        self.job.finished.connect(self._job_finished)
        self.job.start()

    def _retry_read(self):
        self.work(self.read, self.preview, 'Validating package')

    @Slot(str)
    def _progress(self, line):
        self.logs = (self.logs + [line])[-5000:]
        self.present('installing', dict(self.data, stageText=line, actions=[], primaryLabel=''))

    @Slot()
    def _job_finished(self):
        job = self.job
        self.jobs.remove(job)
        self.job = None
        job.callback = None
        job.deleteLater()
        if job.error is not None:
            if isinstance(job.error, LauncherExportError):
                self.batch_result = 0
            self.failure(str(job.error))
        else:
            self._success(job.value)

    def failure(self, message):
        name, headline = failure_context(self.args, self.info)
        if self.batch_result == 0:
            headline = 'Installed, but launcher export failed'
        else:
            self.batch_result = 1
        self._release_engine()
        # Exactly one failure dialog per failed operation (owner physical
        # test): this workflow's own Ember stage is the dialog. It carries
        # the same data contract as result_ui.FailureDialog (category,
        # artwork, copy/logs/retry) instead of stacking a second window.
        category = classify(message)
        logs = '\n'.join(self.logs)
        retry = self.retry_callback
        self.retry_callback = None
        self._failure_details = '\n'.join((name, category, message, logs)).strip()
        self._failure_logs = logs
        self._failure_retry = retry
        self.present('failure', dict(name=name, category=category,
            headline=headline or name + ' could not be installed',
            description='Review the technical details before trying again.',
            technical=message or logs,
            iconSource=self.artwork_url(result_ui.icon_pixmap_for(name, self.icon_name(), 344)),
            actions=['copy', 'close'] + (['logs'] if logs else []) + (['retry'] if retry else []),
            primaryLabel='Retry' if retry else '', primaryAction='retry'))

    def icon_name(self):
        info = self.info or {}
        return info.get('icon') or info.get('icon_name') or ''

    def read(self):
        if self.args[0] == '--repo':
            import repository_catalog
            if len(self.args) != 3:
                raise ValueError("Expected a repository type and package name.")
            kind, name = self.args[1:3]
            repository_catalog.validate_name(name)
            return repository_catalog.package_info(kind, name)
        if self.args[0]=='--info':
            # Managed IDs resolve through the registry, strictly read-only
            # (no Engine: no lock, no pending-export resume, no needs-repair
            # marking). Package-file inspection is preserved as fallback.
            record = registry_record(self.args[1])
            if record is not None:
                return record
            if not Path(self.args[1]).is_file():
                raise ValueError('No AppInstall record or package file named "'
                                 + self.args[1] + '".')
            return inspect_package(self.args[1])
        if self.args[0].startswith('--'):
            self._release_engine()
            self.engine=Engine(); return self.engine.registry[self.args[1]]
        info = inspect_package(self.args[0])
        if os.getenv('APPINSTALL_URL_KIND'):
            if info['sha256'] != os.getenv('APPINSTALL_URL_SHA256'):
                raise ValueError('Downloaded package changed before review.')
            info['source'] = (os.environ['APPINSTALL_URL_SOURCE'] + '\nExpected checksum: '
                              + os.environ['APPINSTALL_URL_CHECKSUM'] + '\n' + self.args[0])
        return info
    def preview(self, info):
        self.info = info
        name = info.get('application_name') or info['name']
        distro = 'Debian' if info['kind'] == 'deb' else 'Fedora'
        self.stage, label = {
            '--info': ('info', ''), '--remove': ('remove', 'Uninstall'),
            '--launch': ('launch', 'Open')
        }.get(self.args[0], ('preview', 'Prepare container'))
        details = '\n'.join(f'{k}: {info.get(k,"")}' for k in
                            ('source','architecture','maintainer','dependencies','description','sha256'))
        self.data = dict(name=name, version=info['version'], source=info.get('source',''),
            iconSource=self.artwork_url(result_ui.icon_pixmap_for(name, self.icon_name(), 344)),
            facts=[dict(label='Format', value=info['kind'].upper()),
                   dict(label='Architecture', value=info['architecture']),
                   dict(label='Container', value=distro)])
        self.present('review', dict(self.data, eyebrow='PACKAGE DETAILS', headline=name,
            description=info['description'], technical=json.dumps(info, indent=2) if not label else details,
            warning='Runs inside a managed container; containers are not security sandboxes. Only install from sources you trust. Distrobox integrates with your home and desktop. Drivers, kernel modules and system services are unsupported.',
            primaryLabel=label, actions=['diagnostics','close'] + (['install'] if label else [])))

    def _request_action(self, action):
        if self.jobs:
            return
        if action in ('close','done'):
            self.reject()
        elif action == 'copy':
            QApplication.clipboard().setText(getattr(self, '_failure_details', ''))
        elif action == 'logs':
            self.scene.setProperty('modelData', dict(name='Logs',
                technical=getattr(self, '_failure_logs', ''), transaction=True,
                actions=['copy', 'close']))
        elif action == 'retry' and getattr(self, '_failure_retry', None):
            retry = self._failure_retry
            self._failure_retry = None
            retry()
        elif action == 'diagnostics':
            import subprocess
            subprocess.Popen([sys.executable, str(Path(__file__).with_name('diagnostics_ui.py'))])
        elif action == 'install':
            self.proceed()

    def proceed(self):
        if self.jobs:
            return
        if self.stage == 'preview':
            if QMessageBox.question(self,'AppInstall','Prepare or reuse the persistent container using its official image and repositories? First setup may download a large image and Distrobox integration dependencies.') != QMessageBox.StandardButton.Yes:
                return
            self.work(self.prepare, self.transaction, 'Preparing container and checking requirements')
        elif self.stage == 'transaction':
            self.install_transaction()
        elif self.stage == 'remove':
            if QMessageBox.question(self,'Uninstall','Remove '+self.info['name']+' from its container and remove its managed menu entry? Application data will be kept.') == QMessageBox.StandardButton.Yes:
                self.work(lambda: self.engine.uninstall(self.args[1]), lambda _: self.finished_message('Uninstalled.'), 'Removing application')
        elif self.stage in ('launch','open'):
            self.launch_requested = True
            self.engine.launch(self.engine.key(self.info))
            self.finished_message('Launch requested. Confirm the application window appears.')
            QTimer.singleShot(3000, self.verify_launch)

    def prepare(self):
        self.engine = Engine()
        if self.args[0] == '--repo':
            return self.engine.transaction_repository(self.info)
        with private_package(self.info) as path:
            return self.engine.transaction(dict(self.info, file=path))

    def transaction(self, text):
        self.stage = 'transaction'
        self.present('review', dict(self.data, headline='Review the package transaction',
            warning='Install scripts run only after Install. Containers are not security sandboxes.',
            transaction=True, technical=text, primaryLabel='Install', actions=['close','install']))

    def install_transaction(self):
        def choose(entries):
            return entries[0] if len(entries) == 1 else None
        install = self.engine.install_repository if self.args[0] == '--repo' else self.engine.install
        self.work(lambda: install(self.info, choose), self.installed, 'Installing application')

    def installed(self, record):
        if not record or record.get('status') != 'installed':
            return self.failure('Could not verify the installed package.')
        self.batch_result = 0
        self.info = record
        if len(record.get('candidates', [])) > 1 and not record.get('exports') and self.stage != 'export':
            selected, ok = QInputDialog.getItem(self,'Choose application','Select the primary application to add to your menu:',record['candidates'],0,False)
            if ok:
                self.stage = 'export'
                def export():
                    updated = dict(record, desktop=selected, exports=self.engine.export(record, selected))
                    self.engine.registry[self.engine.key(record)] = updated
                    self.engine.save()
                    return updated
                self.work(export, self.installed, 'Creating desktop launcher')
                return
        self.stage = 'open'
        self.launch_requested = False
        note = 'Already installed.' if record.get('already_installed') else 'Installed and verified.'
        if not record.get('exports'):
            note += ' No primary graphical launcher exported.'
        self.present('success', dict(self.data, description=note, actions=['done']))
        if self.shot:
            return
        result_ui.SuccessDialog(record.get('application_name') or record['name'], note,
            self.proceed if record.get('exports') else None, icon=self.icon_name()).exec()
        if not self.launch_requested:
            self.reject()

    def verify_launch(self):
        verified=QMessageBox.question(self,'Verify launch','Did the application window open correctly?')==QMessageBox.StandardButton.Yes
        self.info['launch_verified']=verified
        engine = self.engine or Engine()
        try:
            engine.registry[engine.key(self.info)]=self.info; engine.save()
        finally:
            if engine is not self.engine:
                engine.close()
        self.finished_message('Launch verified by you.' if verified else 'Launch not verified. Check container compatibility and application requirements.')

    def finished_message(self,text):
        self.present('review', dict(self.data, eyebrow='APPINSTALL', headline=text, actions=['close']))
        self._release_engine()

if __name__=='__main__':
    args=sys.argv[1:]
    if '--screenshot' in args:
        index=args.index('--screenshot'); shot=args[index+1] if index+1<len(args) else None
        args=args[:index]+args[index+2:]
    else: shot=None
    app=QApplication(sys.argv[:1]); ui_style.maybe_dark(app)
    app.setWindowIcon(QIcon.fromTheme('io.github.aboodmohd.AppInstall'))
    window=Workflow(args,shot); window.show()
    if shot:
        QTimer.singleShot(600, lambda: (window.grab().save(shot), QApplication.quit()))
    if os.environ.get("APPINSTALL_BATCH") == "1":
        result = [75]
        window.finished.connect(lambda _: result.__setitem__(0, window.batch_result))
        app.exec()
        sys.exit(result[0])
    sys.exit(app.exec())
