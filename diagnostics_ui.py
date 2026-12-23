#!/usr/bin/env python3
"""Application Diagnostics and launch-error windows within AppInstall. Exit 3 when Qt is unavailable."""
import json
from pathlib import Path
import sys
try:
    from qt_compat import QtCore, Signal
    Qt = QtCore.Qt
    QThread = QtCore.QThread
    QTimer = QtCore.QTimer
    from qt_compat import QtWidgets
    QApplication = QtWidgets.QApplication
    QDialog = QtWidgets.QDialog
    QVBoxLayout = QtWidgets.QVBoxLayout
    QHBoxLayout = QtWidgets.QHBoxLayout
    QLabel = QtWidgets.QLabel
    QPushButton = QtWidgets.QPushButton
    QPlainTextEdit = QtWidgets.QPlainTextEdit
    QTableWidget = QtWidgets.QTableWidget
    QTableWidgetItem = QtWidgets.QTableWidgetItem
    QMessageBox = QtWidgets.QMessageBox
    QInputDialog = QtWidgets.QInputDialog
    from qt_compat import QtGui
    QIcon = QtGui.QIcon
except ImportError as error:
    print('PySide6 or PyQt6 is required for Application Diagnostics: '+str(error), file=sys.stderr)
    sys.exit(3)
import launch_monitor as monitor
import diagnostics_core as core
import ui_style


class Task(QThread):
    done=Signal(object);failed=Signal(str)
    def __init__(self,callback,parent=None):
        super().__init__(parent);self.callback=callback
    def run(self):
        try:self.done.emit(self.callback())
        except Exception as error:self.failed.emit(monitor.redact(str(error)))


class LogWindow(QDialog):
    def __init__(self,path,parent=None):
        super().__init__(parent);self.setWindowTitle('AppInstall — Diagnostic Logs');self.setWindowIcon(QIcon.fromTheme('io.github.aboodmohd.AppInstall'));self.resize(760,500)
        layout=QVBoxLayout(self);text=QPlainTextEdit();text.setReadOnly(True)
        try:content=Path(path).read_bytes()[-monitor.LOG_BYTES:].decode(errors='replace')
        except OSError:content='The log file is not available.'
        text.setPlainText(content);layout.addWidget(text)
        copy=QPushButton('Copy Logs');copy.clicked.connect(lambda:QApplication.clipboard().setText(content));layout.addWidget(copy)
        close=QPushButton('Close');close.clicked.connect(self.accept);layout.addWidget(close)


class FailureWindow(QDialog):
    def __init__(self,attempt):
        super().__init__();self.attempt=attempt;self.setWindowTitle('AppInstall — Launch Failed');self.setWindowIcon(QIcon.fromTheme('io.github.aboodmohd.AppInstall'));self.resize(640,420)
        try:spec=monitor.registry().get(attempt['key'],dict(name=attempt['name']))
        except (OSError,ValueError):spec=dict(name=attempt['name'])
        text=monitor.error_text(spec,attempt['error'])
        self.details=text+'\n\n'+attempt.get('technical','')+'\n\nLog: '+attempt['log']
        layout=QVBoxLayout(self)
        title=QLabel(attempt['name']+' could not start');title.setTextFormat(Qt.TextFormat.PlainText);font=title.font();font.setPointSize(17);font.setBold(True);title.setFont(font);layout.addWidget(title)
        body=QPlainTextEdit();body.setReadOnly(True);body.setPlainText(self.details);layout.addWidget(body)
        row=QHBoxLayout()
        for name,callback in [('View Logs',self.logs),('Copy Error Details',lambda:QApplication.clipboard().setText(self.details)),('Application Diagnostics',self.diagnostics)]:
            button=QPushButton(name);button.clicked.connect(callback);row.addWidget(button)
        layout.addLayout(row)
        self.repair_job = None
        if (attempt['error'].get('category') == 'launcher'
                and spec.get('desktop') and spec.get('original_text')):
            self.repair_button = QPushButton('Repair Launcher')
            self.repair_button.clicked.connect(self.repair_launcher)
            row.addWidget(self.repair_button)
            self.retry_button = QPushButton('Retry Open')
            self.retry_button.setEnabled(False)
            self.retry_button.clicked.connect(self.retry_open)
            row.addWidget(self.retry_button)
        close=QPushButton('Close');close.clicked.connect(self.accept);layout.addWidget(close)
    def repair_launcher(self):
        if self.repair_job is not None:
            return
        self.repair_button.setEnabled(False)
        self.repair_error = None
        self.repair_job = Task(lambda: core.repair_launcher(self.attempt['key']))
        self.repair_job.failed.connect(self.record_repair_error)
        self.repair_job.finished.connect(self.repair_finished)
        self.repair_job.start()

    def record_repair_error(self, message):
        self.repair_error = message

    def repair_finished(self):
        self.repair_job.deleteLater()
        self.repair_job = None
        if self.repair_error:
            self.repair_button.setEnabled(True)
            QMessageBox.warning(self, 'AppInstall', self.repair_error)
        else:
            self.retry_button.setEnabled(True)
            self.retry_button.setFocus()

    def retry_open(self):
        try:
            core.open_application(self.attempt['key'])
        except OSError as error:
            QMessageBox.warning(self, 'AppInstall', monitor.redact(str(error)))
            return
        self.accept()

    def done(self, result):
        if self.repair_job is None:
            super().done(result)

    def logs(self):LogWindow(self.attempt['log'],self).exec()
    def diagnostics(self):
        self.manager=Diagnostics();self.manager.show()


class Diagnostics(QDialog):
    def __init__(self):
        super().__init__();self.setWindowTitle('AppInstall — Application Diagnostics');self.setWindowIcon(QIcon.fromTheme('io.github.aboodmohd.AppInstall'));self.resize(1000,650)
        self.records=[];self.jobs=[];self.busy=False
        # GUI-F14: diagnostics collection runs off the GUI thread; these track
        # the in-flight task and the selection to restore across refreshes.
        self._task=None;self._pending_key=None;self.timer=None
        layout=QVBoxLayout(self)
        heading=QLabel('Application Diagnostics');font=heading.font();font.setPointSize(20);heading.setFont(font);layout.addWidget(heading)
        self.table=QTableWidget(0,5);self.table.setHorizontalHeaderLabels(['Application','Format','Container','Latest attempt','Last recorded failure'])
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows);self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection);self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self.details);layout.addWidget(self.table)
        self.text=QPlainTextEdit();self.text.setReadOnly(True);self.text.setMaximumHeight(210);layout.addWidget(self.text)
        self.buttons={};row=QHBoxLayout()
        for label,callback in [('Open',self.launch),('View Logs',self.logs),('Repair Launcher',self.repair),('Re-export',self.reexport),('Retry Container',self.container),('Repair Dependency',self.dependency),('Port Owner',self.port),('Uninstall',self.uninstall)]:
            button=QPushButton(label);button.clicked.connect(callback);self.buttons[label]=button;row.addWidget(button)
        layout.addLayout(row)
        footer=QHBoxLayout()
        for label,callback in [('Install File',self.install_file),('Run Doctor',self.doctor),('Repair Selected (Doctor Plan)',self.doctor_repair),('Refresh',self.refresh),('Close',self.accept)]:
            button=QPushButton(label);button.clicked.connect(callback);footer.addWidget(button)
        layout.addLayout(footer)
        self.refresh();self.timer=QTimer(self);self.timer.timeout.connect(self.refresh);self.timer.start(3000)
    def selected(self):
        selected=self.table.selectionModel().selectedRows()
        row=selected[0].row() if selected else self.table.currentRow()
        return self.records[row] if 0<=row<len(self.records) else None
    def refresh(self):
        # GUI-F14: collect diagnostics off the GUI thread. ``busy`` also prevents
        # overlapping refreshes (the 3 s timer and manual Refresh share this gate).
        if self.busy:return
        selected=self.selected();self._pending_key=selected['key'] if selected else None
        self.busy=True
        # Parented to the dialog so ownership is explicit; closeEvent joins it so
        # a running collection thread is never destroyed mid-flight (GUI-F14/F17).
        self._task=Task(core.applications,self)
        self._task.done.connect(self._refresh_done)
        self._task.failed.connect(self._refresh_failed)
        self._task.start()

    def _refresh_done(self,records):
        self.busy=False
        self._task=None
        self.records=records or []
        self._populate_table(self._pending_key)
        self._pending_key=None
        self.details()

    def _refresh_failed(self,error):
        self.busy=False
        self._task=None
        self._pending_key=None

    def _populate_table(self,key):
        # GUI-F14: incremental update — reuse existing rows whose application key
        # is unchanged and only rewrite changed cells, preserving selection and
        # scroll position. Rows are added/removed only when the record set changes.
        # Preserve scroll position across the structural update.
        scroll=self.table.verticalScrollBar().value()
        self.table.blockSignals(True)
        if len(self.records)!=self.table.rowCount():
            self.table.setRowCount(len(self.records))
        row=0
        for index,record in enumerate(self.records):
            last=record.get('last') or {};error=(record.get('last_error') or {}).get('error') or {}
            values=[record['name'],record['format'].upper(),record.get('container','—'),last.get('started','Never'),error.get('detail','None detected')]
            for column,value in enumerate(values):
                item=self.table.item(index,column)
                text=str(value)
                if item is None:
                    item=QTableWidgetItem(text);self.table.setItem(index,column,item)
                elif item.text()!=text:
                    item.setText(text)
            if record['key']==key:row=index
        if self.records:self.table.selectRow(row)
        self.table.resizeColumnsToContents()
        self.table.verticalScrollBar().setValue(scroll)
        self.table.blockSignals(False)

    def closeEvent(self,event):
        # GUI-F14 lifecycle: stop polling, detach any in-flight collection so a
        # late result can never touch a destroyed dialog, and JOIN the collection
        # thread so a running QThread is never destroyed mid-flight (that aborts).
        # Mutating run_task jobs (repair/uninstall/...) must finish first — the
        # close is refused while one is in flight, as before. NOTE: this is the
        # single closeEvent for the class; an earlier duplicate further down the
        # file silently overrode it, so keep it here and nowhere else.
        if self.timer is not None:
            self.timer.stop()
            self.timer=None
        if self.jobs:
            # A package operation is mid-transaction; do not close.
            event.ignore()
            return
        task=self._task
        if task is not None:
            try:task.done.disconnect();task.failed.disconnect()
            except (RuntimeError,TypeError):pass
            task.requestInterruption()
            if not task.wait(3000):
                # Still running past the grace period: block the close. The task
                # reference is deliberately KEPT so the next close attempt retries
                # the join; clearing it here would let a later close hide the
                # dialog (and let the process exit) with the thread still running.
                event.ignore()
                return
            # Join succeeded — the collection thread has finished, so it is now
            # safe to drop the reference and close.
            self._task=None
        super().closeEvent(event)
    def details(self):
        record=self.selected()
        for button in self.buttons.values():button.setEnabled(bool(record) and not self.busy)
        if not record:self.text.setPlainText('No AppInstall-managed applications have been registered yet. Install a file or refresh after migration.');return
        last=record.get('last') or {};error=last.get('error') or {}
        self.text.setPlainText(core.diagnostic_details(record))
        self.buttons['Uninstall'].setEnabled(record['format'] in ('deb','rpm','appimage','flatpak') and not self.busy)
        self.buttons['View Logs'].setEnabled(bool(last.get('log')) and not self.busy)
        for label in ('Re-export','Retry Container'):self.buttons[label].setEnabled(bool(record.get('container')) and not self.busy)
        self.buttons['Repair Dependency'].setEnabled(bool(core.library_packages(record['key'])) and not self.busy)
        self.buttons['Port Owner'].setEnabled(bool(error.get('port')) and not self.busy)
    def doctor(self):
        record=self.selected()
        def work():
            import doctor as _doctor
            return _doctor.run_doctor(record['key'] if record else None)
        def show(report):
            lines=[]
            for check in report['checks']:
                scope=f" [{check['app']}]" if check['app'] else ''
                lines.append(f"{check['status'].upper()} {check['id']}{scope}: {check['detail']}")
            summary=report['summary']
            lines.append(f"\n{summary['pass']} pass, {summary['warn']} warn, {summary['fail']} fail ({report['apps_checked']} app(s) checked)")
            self.text.setPlainText('\n'.join(lines))
        self.run_task(work,show)
    def doctor_repair(self):
        record=self.selected()
        if not record:return
        def work():
            import doctor as _doctor
            return _doctor.apply_repairs(_doctor.run_doctor(record['key']))
        def show(results):
            lines=[]
            for result in results:
                lines.append(f"{result['app']}: {result['status']} ({result['action'] or result['kind']})")
                if result.get('detail'):lines.append('  '+result['detail'])
            self.text.setPlainText('Doctor repair results (verified):\n'+'\n'.join(lines))
        # Publish the plan first via the confirm step inside run_task's caller:
        # apply_repairs only executes executable repairs; guided items are reported.
        if not self.confirm('Apply executable doctor repairs for '+record['name']+'? Guided steps are only reported, nothing is deleted.'):
            return
        self.run_task(work,show)
    def run_task(self,callback,done=None):
        self.busy=True;self.details();job=Task(callback);self.jobs.append(job)
        def success(value):
            self.busy=False
            if done:done(value)
            elif value:QMessageBox.information(self,'AppInstall',str(value))
            self.refresh()
        def failure(message):self.busy=False;QMessageBox.warning(self,'AppInstall',message);self.refresh()
        def cleanup():
            if job in self.jobs:self.jobs.remove(job)
            job.deleteLater()
        job.done.connect(success);job.failed.connect(failure);job.finished.connect(cleanup);job.start()
    def confirm(self,message):return QMessageBox.question(self,'AppInstall',message)==QMessageBox.StandardButton.Yes
    def launch(self):
        if self.selected():core.open_application(self.selected()['key'])
    def logs(self):
        record=self.selected()
        if record and record.get('last'):
            attempts=record.get('history',[record['last']])
            selected=attempts[0]
            if len(attempts)>1:
                choices=[item['started']+' — '+item['status'] for item in attempts]
                choice,ok=QInputDialog.getItem(self,'Launch Logs','Choose a launch attempt:',choices,0,False)
                if not ok:return
                selected=attempts[choices.index(choice)]
            LogWindow(selected['log'],self).exec()
    def repair(self):
        record=self.selected()
        if record and self.confirm('Recreate this managed launcher? A launcher changed outside AppInstall will be preserved.'):
            self.run_task(lambda:core.repair_launcher(record['key']))
    def reexport(self):
        record=self.selected()
        if record and self.confirm('Re-export this application using Distrobox? Unrelated or modified launchers will be preserved.'):
            self.run_task(lambda:core.reexport(record['key']))
    def container(self):
        record=self.selected()
        if record and self.confirm('Retry starting the existing '+record['container']+' container? No container will be created or deleted.'):
            self.run_task(lambda:core.start_container(record['key']))
    def dependency(self):
        record=self.selected()
        if not record:return
        key=record['key']
        def review(plan):
            dialog=QDialog(self);dialog.setWindowTitle('Review Dependency Repair');dialog.resize(700,500)
            layout=QVBoxLayout(dialog);label=QLabel('Install '+', '.join(plan['packages'])+' inside '+record['container']+'?');label.setTextFormat(Qt.TextFormat.PlainText);layout.addWidget(label)
            text=QPlainTextEdit();text.setReadOnly(True);text.setPlainText(plan['text']);layout.addWidget(text)
            yes=QPushButton('Install Approved Repair');yes.clicked.connect(dialog.accept);layout.addWidget(yes)
            no=QPushButton('Cancel');no.clicked.connect(dialog.reject);layout.addWidget(no)
            if dialog.exec()==QDialog.DialogCode.Accepted:self.run_task(lambda:core.install_repair(key,plan))
        self.run_task(lambda:core.dependency_plan(key),review)
    def port(self):
        record=self.selected()
        if record:self.run_task(lambda:core.port_owner(record['key']))
    def uninstall(self):
        record=self.selected()
        if record and self.confirm('Uninstall '+record['name']+' and its managed launcher? Personal application data and logs will be kept.'):
            self.run_task(lambda:core.uninstall(record['key']))
    def install_file(self):
        ui_style.open_package(self)
    def reject(self):
        # Escape/reject only proceeds when nothing is in flight, so it can never
        # destroy a running collection or package job. The safe-close (join) path
        # lives in the single closeEvent above.
        if not self.busy:super().reject()


if __name__=='__main__':
    app=QApplication(sys.argv)
    app.setWindowIcon(QIcon.fromTheme('io.github.aboodmohd.AppInstall'))
    if len(sys.argv)>2 and sys.argv[1]=='--error':
        window=FailureWindow(json.loads(Path(sys.argv[2]).read_text()))
    else:window=Diagnostics()
    window.show();sys.exit(app.exec())
