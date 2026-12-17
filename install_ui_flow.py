"""One approved desktop operation. Never redispatch on an uncertain result."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import install_engine as engine
import package_meta
from qt_compat import QtWidgets, QtCore
from container_ui import Job, classify
from ember_ui import EmberDialog
from result_ui import FailureDialog, icon_pixmap_for
import ui_style


def extraction_choice(path, ask):
    import fuse_probe
    probe = fuse_probe.assess(path)
    if probe['strategy'] == 'fuse':
        return False
    if probe['strategy'] != 'extract':
        raise RuntimeError(probe['reason'])
    if not ask(probe['reason'] + '\n\nInstall an extracted launch copy instead? This uses additional disk space.'):
        raise engine.InstallationCancelled('Extraction cancelled.')
    return True


def consume(path, kind, destination, review, extract):
    def check(plan):
        info = plan['inspection']
        expected = dict(kind=info['kind'], sha256=info['sha256'], backend=plan['backend'])
        if kind != info['kind'] or review != expected or kind in ('deb', 'rpm'):
            raise engine.VerificationError('Package or backend changed after review. Review the file again.')
        return True
    return engine.install_file(path, confirmer=check, extract=extract,
                               install_dir=destination if kind == 'appimage' else None)


def launch_command(result):
    kind = result['kind']
    if kind == 'appimage':
        entry = package_meta.values(Path(result['desktop']), 'Desktop Entry')
        manifest = entry.get('x-appinstall-manifest')
        if manifest and Path(manifest).is_file():
            return [sys.executable, str(Path(__file__).with_name('appimage_backend.py')), '--run', manifest]
    elif kind in ('flatpak', 'flatpakref', 'portable-archive'):
        key = result['application_id']
        if kind != 'portable-archive':
            key = 'flatpak:' + key
        return [sys.executable, str(Path(__file__).with_name('launch_monitor.py')), '--launch', key]
    return None


class Installation(EmberDialog):
    def reject(self):
        if not getattr(self, 'busy', False):
            super().reject()

    def closeEvent(self, event):
        if getattr(self, 'busy', False):
            event.ignore()
        else:
            super().closeEvent(event)

    def run(self, data, callback, no_open):
        self.busy = True
        self.rc = 1
        self.data = data
        self.no_open = no_open
        self.present('installing', dict(data, stageText='Installing and verifying…'))
        self.job = Job(callback, self)
        self.job.finished.connect(self.completed)
        self.requested.connect(self.finish)
        self.job.start()
        self.exec()
        self.job.wait()
        return self.rc

    def completed(self):
        self.busy = False
        if self.job.error is not None:
            message = str(self.job.error)
            # Exactly one failure dialog per failed operation (owner
            # physical test): the installation window itself becomes the
            # Ember failure stage instead of stacking a second dialog.
            category = classify(message)
            self._failure_details = '\n'.join((self.data['name'], category, message)).strip()
            self.present('failure', dict(self.data, category=category,
                headline=self.data['name'] + ' could not be installed',
                description='Review the technical details before trying again.',
                technical=message, actions=['copy', 'close'],
                primaryLabel='', primaryAction=''))
            return
        result = self.job.value
        self.rc = 0
        self.command = None if self.no_open else launch_command(result)
        title = self.data['name'] + ' is ready.'
        if result.get('already_installed'):
            title = 'Repository already configured.' if 'remote' in result else 'Already installed.'
        elif 'remote' in result:
            title = 'Repository added.'
        if result.get('warnings'):
            title = 'Installed, but launcher integration failed.'
            self.command = None
        self.present('failure' if result.get('warnings') else 'success',
                     dict(self.data, headline=title, description='\n'.join(result.get('warnings', [])),
                          actions=['open', 'done'] if self.command else ['done'],
                          primaryAction='open', primaryLabel='Open Application' if self.command else ''))

    def finish(self, action):
        if action == 'copy':
            # Copying details keeps the single failure dialog open.
            QtWidgets.QApplication.clipboard().setText(getattr(self, '_failure_details', ''))
            return
        self.accept()
        if action == 'open' and self.command:
            command, self.command = self.command, None
            subprocess.Popen(command, start_new_session=True, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)


def run_approved(path, kind, destination, review, extract, no_open):
    meta = package_meta.display_metadata(path, kind, package_meta.metadata_roots())
    name = meta['name']
    icon = meta.get('icon') or meta.get('icon_name') or meta.get('appid', '')
    dialog = Installation()
    data = dict(name=name, source=str(path), icon=icon,
                iconSource=dialog.artwork_url(icon_pixmap_for(name, icon, 344)))
    def install():
        result = consume(path, kind, destination, review, extract)
        for program in ('update-desktop-database', 'kbuildsycoca6'):
            if shutil.which(program):
                args = ['--noincremental'] if program == 'kbuildsycoca6' else [
                    str(Path(os.getenv('XDG_DATA_HOME', Path.home()/'.local/share'))/'applications')]
                subprocess.run([program, *args], check=False)
        return result
    return dialog.run(data, install, no_open)


def main():
    app = QtWidgets.QApplication(sys.argv[:1])
    ui_style.maybe_dark(app)
    file, kind, dest, raw, no_open, digest = sys.argv[1:]
    box = QtWidgets.QMessageBox
    try:
        review = json.loads(raw)
        if review['sha256'] != digest.split()[0] or review['kind'] != kind:
            raise engine.VerificationError('File changed during review.')
        extract = kind == 'appimage' and extraction_choice(file, lambda text:
            box.question(None, 'AppInstall', text, box.StandardButton.Yes | box.StandardButton.No,
                         box.StandardButton.No) == box.StandardButton.Yes)
        return run_approved(Path(file), kind, Path(dest), review, extract, no_open == '1')
    except engine.InstallationCancelled:
        return 75
    except Exception as error:
        FailureDialog(Path(file).name, classify(str(error)), technical=str(error)).exec()
        return 1


if __name__ == '__main__':
    sys.exit(main())
