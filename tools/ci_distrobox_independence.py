#!/usr/bin/env python3
"""Run genuine package launcher acceptance only in a GitHub-hosted VM."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def exercise(checkout, root):
    home = root / 'home'
    home.mkdir(mode=0o700)
    os.environ.update(HOME=str(home), XDG_DATA_HOME=str(home / 'data'),
                      XDG_STATE_HOME=str(home / 'state'), XDG_CONFIG_HOME=str(home / 'config'),
                      XDG_CACHE_HOME=str(home / 'cache'), APPINSTALL_APP_RUNTIME=str(home / 'runtime'))
    for variable in ('CONTAINER_HOST', 'CONTAINER_CONNECTION', 'CONTAINERS_STORAGE_CONF'):
        os.environ.pop(variable, None)
    sys.path.insert(0, str(checkout))
    import container_backend as backend
    import launch_monitor as monitor
    import repository_catalog as catalog

    def register():
        subprocess.run([sys.executable, str(checkout / 'integration.py')], check=True)

    def launch(wrapper):
        result = subprocess.run([str(wrapper), '-version'], capture_output=True,
                                text=True, timeout=120, check=True)
        assert 'XTerm(' in result.stdout + result.stderr, result.stdout + result.stderr

    assert shutil.which('distrobox') and shutil.which('podman')
    register()
    for kind in ('deb', 'rpm'):
        catalog.prepare(kind)
        info = catalog.package_info(kind, 'xterm')
        engine = backend.Engine()
        try:
            record = engine.install_repository(info, lambda entries: next(
                entry for entry in entries
                if Path(entry).name.lower() in ('xterm.desktop', 'debian-xterm.desktop')))
        finally:
            engine.close()
        key = f'{kind}:xterm'
        assert record['exports']
        wrapper = Path(monitor.registry()[key]['standalone_launcher'])
        assert wrapper.is_relative_to(home / 'runtime')
        launch(wrapper)
        subprocess.run([str(home / '.local/bin/abood-appinstall-uninstall')], check=True)
        assert not (home / 'data/appinstall/launch_monitor.py').exists()
        launch(wrapper)
        register()
        assert key in monitor.registry()
        engine = backend.Engine()
        try:
            engine.uninstall(key)
            assert key not in engine.registry
        finally:
            engine.close()
        assert key not in monitor.registry()
        print(f'PASS: genuine Distrobox {kind} xterm ran before and after AppInstall removal')


if __name__ == '__main__':
    if (os.environ.get('GITHUB_ACTIONS') != 'true'
            or os.environ.get('RUNNER_ENVIRONMENT') != 'github-hosted'
            or os.geteuid() == 0):
        raise SystemExit('Refusing: requires a non-root GitHub-hosted disposable VM.')
    # Subordinate-UID files in rootless Podman storage aren't necessarily
    # removable by the runner user. Let VM teardown dispose of the directory.
    folder = tempfile.mkdtemp(prefix='appinstall-distrobox-', dir=os.environ['RUNNER_TEMP'])
    exercise(Path(__file__).resolve().parents[1], Path(folder))
