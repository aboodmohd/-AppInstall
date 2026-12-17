"""Diagnostics inventory and explicitly approved repair actions for AppInstall."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import launch_monitor as monitor

# Evidence-based mappings, not arbitrary package names derived from error output.
KNOWN_LIBRARIES={'libasound.so.2':{'deb':'libasound2t64','rpm':'alsa-lib'}}


def applications():
    result=[]
    for key,spec in monitor.registry().items():
        attempts=monitor.history(key)
        last_error=next((item for item in attempts if item.get('error')),None)
        result.append(dict(spec,last=attempts[0] if attempts else None,history=attempts,last_error=last_error))
    return sorted(result,key=lambda item:item['name'].casefold())



def diagnostic_details(record):
    """Separate the latest launch result from the most recent recorded failure."""
    latest = record.get('last') or {}
    previous_failure = record.get('last_error') or {}
    latest_error = latest.get('error') or {}
    failure_error = previous_failure.get('error') or {}

    if latest:
        latest_message = latest_error.get('detail') or (
            'No error detected; the application may still be unusable.'
        )
    else:
        latest_message = 'No launch recorded.'

    if failure_error:
        failure_message = (
            failure_error.get('category', 'unknown') + ' — ' +
            failure_error.get('detail', 'Details unavailable') +
            ' (at ' + previous_failure.get('started', 'unknown time') + ')'
        )
    else:
        failure_message = 'None recorded.'

    return '\n'.join([
        record.get('name', 'Application'),
        'Managed launcher: ' + record.get('desktop', 'Unknown'),
        'Latest attempt: ' + latest.get('started', 'Never'),
        'Latest attempt status: ' + latest.get('status', 'Never launched'),
        'Latest attempt error: ' + latest_message,
        'Most recent recorded failure: ' + failure_message,
        'Latest attempt log: ' + latest.get('log', 'No launch logs yet.'),
    ])


def open_application(key,files=()):
    return subprocess.Popen([sys.executable,str(Path(monitor.__file__).resolve()),'--launch',key,'--',*files],start_new_session=True)


def repair_launcher(key):
    spec=monitor.registry()[key]
    if spec.get('export_transaction'):
        return reexport(key)
    engine=None
    try:
        if spec['format'] in ('deb','rpm'):
            from container_backend import Engine
            engine=Engine()
        monitor.rewrite_launcher(spec)
        if engine and key in engine.registry:
            for entry in engine.registry[key].get('exports',[]):
                if entry['path']==spec['desktop']:entry['sha256']=monitor.registry()[key]['desktop_hash']
            engine.save()
    finally:
        if engine:engine.close()
    return 'The managed launcher was recreated.'


def reexport(key):
    from container_backend import Engine
    engine=Engine()
    try:
        info=engine.registry[key]
        if key in monitor.registry():
            start_container(key)
        else:
            engine.enter(info, ['true'])
        if not info.get('desktop'):raise RuntimeError('No primary desktop entry is recorded.')
        info['exports']=engine.export(info,info['desktop']);info['status']='installed';engine.save()
        return 'The container application was re-exported.'
    finally:engine.close()


def repair_container(key):
    """Recreate/ensure the container for a deb/rpm app.

    Calls Engine.ensure, which creates the container when missing and
    validates the enabled package sources. Returns a status message.
    """
    spec = monitor.registry()[key]
    if spec.get('format') not in ('deb', 'rpm'):
        raise RuntimeError('Container repair is only supported for DEB/RPM applications.')
    from container_backend import Engine
    engine = Engine()
    try:
        record = engine.registry.get(key, {})
        if record.get('kind') != spec['format'] or record.get('container') != spec.get('container'):
            raise RuntimeError('The container package record could not be verified.')
        engine.ensure(record)
        return 'Container '+record['container']+' is healthy.'
    finally:
        engine.close()


def repair_export(key):
    """Re-export the application launcher for a deb/rpm app."""
    spec = monitor.registry().get(key, {})
    if spec.get('format', key.partition(':')[0]) not in ('deb', 'rpm'):
        raise RuntimeError('Launcher re-export is only supported for DEB/RPM applications.')
    return reexport(key)


def start_container(key):
    spec=monitor.registry()[key]
    if not spec.get('container'):raise RuntimeError('This application does not use a container.')
    monitor.checked(['podman','container','exists',spec['container']],15)
    monitor.checked(['distrobox','enter','--name',spec['container'],'--no-tty','--','true'],120)
    return 'Container startup completed. Retry the application.'


def library_packages(key):
    spec=monitor.registry()[key];last=monitor.latest(key) or {}
    libraries=(last.get('error') or {}).get('libraries',[])
    return sorted({KNOWN_LIBRARIES[lib][spec['format']] for lib in libraries if lib in KNOWN_LIBRARIES and spec['format'] in KNOWN_LIBRARIES[lib]})


def dependency_plan(key):
    spec=monitor.registry()[key];packages=library_packages(key)
    if not packages:raise RuntimeError('There is no known safe package mapping for this failure.')
    from container_backend import Engine
    engine=Engine()
    try:
        info=engine.registry[key];start_container(key);engine.ensure(info)
        if spec['format']=='deb':
            text=engine.enter(info,['sudo','apt-get','--simulate','--no-remove','install',*packages]).decode()
        else:
            args=['distrobox','enter','--name',spec['container'],'--no-tty','--','sudo','dnf','--assumeno','install',*packages]
            completed=subprocess.run(args,env=dict(os.environ,DBX_CONTAINER_MANAGER='podman',LC_ALL='C'),capture_output=True,text=True)
            text=completed.stdout+completed.stderr
            if completed.returncode and 'Operation aborted' not in text:raise RuntimeError(text)
        return dict(packages=packages,text=monitor.redact(text),format=spec['format'])
    finally:engine.close()


def install_repair(key,plan):
    # Caller must present plan and obtain explicit approval, then use this exact list.
    if plan['packages']!=library_packages(key):raise RuntimeError('The diagnostic evidence changed; review the repair again.')
    from container_backend import Engine
    engine=Engine()
    try:
        info=engine.registry[key];start_container(key);engine.ensure(info)
        if plan['format']=='deb':args=['sudo','apt-get','--assume-yes','--no-remove','install',*plan['packages']]
        else:args=['sudo','dnf','--assumeyes','install',*plan['packages']]
        engine.enter(info,args)
        engine.registry[key].setdefault('diagnostic_repairs',[]).append(dict(packages=plan['packages']))
        engine.save()
        return 'The approved dependencies were installed inside the container. Retry the application.'
    finally:engine.close()


def port_owner(key):
    last=monitor.latest(key) or {};port=(last.get('error') or {}).get('port')
    if not isinstance(port,int) or not 1<=port<=65535:raise RuntimeError('No conflicting port was identified in the launch output.')
    return monitor.redact(monitor.checked(['ss','-ltnp','sport = :'+str(port)],10))


def allowed_cleanup_paths(key):
    """The only extra cleanup directory is this app's recorded launch history.

    The hash is derived from the registry key, never from user input paths.
    Refuse missing and symlinked directories. Never remove shared containers.
    """
    base=Path(os.environ.get('XDG_STATE_HOME',Path.home()/'.local/state'))/'appinstall'/'launches'
    path=base/hashlib.sha256(key.encode()).hexdigest()[:20]
    return {str(path)} if path.is_dir() and not path.is_symlink() else set()


def validate_cleanup(key, cleanup):
    selected=set(cleanup)
    if not selected.issubset(allowed_cleanup_paths(key)):
        raise ValueError('Refusing deletion outside this app\'s verified AppInstall history.')
    return selected


def uninstall(key, cleanup=()):
    cleanup = validate_cleanup(key, cleanup)
    spec=monitor.registry()[key]
    if spec['format'] in ('deb','rpm'):
        if Path(spec.get('desktop', '')).is_file() and not remove_owned_launcher(spec):
            return 'Application kept, but its edited desktop launcher was left for review.'
        from container_backend import Engine
        engine=Engine()
        try:engine.uninstall(key, cleanup=cleanup)
        finally:engine.close()
    elif spec['format']=='flatpak':
        # Launcher ownership first: an edited launcher aborts the uninstall
        # untouched (payload, launcher and registry all stay consistent).
        if Path(spec.get('desktop', '')).is_file() and not remove_owned_launcher(spec):
            return 'Application kept for review: its edited desktop launcher was left untouched.'
        monitor.checked(['flatpak','uninstall','--user','--noninteractive','--assumeyes',spec['appid']],300)
        _remove_cleanup(spec, cleanup, key)
    elif spec['format']=='appimage':
        import shutil
        manifest=Path(spec['manifest']);info=json.loads(manifest.read_text())
        generation=Path(info['generation'])
        install_root=Path(os.environ.get('APPINSTALL_APPIMAGES',
                                         Path.home()/'Applications')).resolve()
        if (not generation.name.startswith('.appinstall-') or generation.is_symlink()
                or generation.parent.resolve()!=install_root):
            raise RuntimeError('The recorded AppImage directory is not safe to remove.')
        if Path(spec.get('desktop', '')).is_file() and not remove_owned_launcher(spec):
            return 'Application kept for review: its edited desktop launcher was left untouched.'
        if generation.is_dir():
            shutil.rmtree(generation)
        manifest.unlink(missing_ok=True)
        _remove_cleanup(spec, cleanup, key)
    elif spec['format']=='portable-archive':
        import shutil
        generation_raw = spec.get('generation') or ''
        generation = Path(generation_raw) if generation_raw else None
        base=(Path(os.environ.get('XDG_DATA_HOME',Path.home()/'.local/share'))/'appinstall'/'portable-apps').resolve()
        # Confinement is verified before anything is mutated. A generation
        # that is already gone (interrupted earlier uninstall) is treated
        # as removed so the record can still be cleared below.
        if generation is not None and generation.exists():
            if (generation.is_symlink() or not generation.is_dir()
                    or generation.resolve() == base
                    or base not in generation.resolve().parents):
                raise RuntimeError('The recorded portable application directory is not safe to remove.')
        if Path(spec.get('desktop', '')).is_file() and not remove_owned_launcher(spec):
            return 'Application kept for review: its edited desktop launcher was left untouched.'
        if generation is not None and generation.is_dir():
            shutil.rmtree(generation)
        _remove_cleanup(spec, cleanup, key)
    else:raise RuntimeError('Uninstall is not supported for this entry.')
    monitor.update_registry(key,None)
    import desktop_shortcuts
    note = desktop_shortcuts.remove_shortcut_on_uninstall(key)
    return ('Application removed. Personal application data and diagnostic history were kept.' + note)


def forget_record(key):
    """Forget a confirmed stale record without touching any application data.

    Owner physical-test finding (v2.0.1): Flatpaks removed outside
    AppInstall keep their managed record forever, because records are only
    cleared by a successful AppInstall uninstall — and uninstalling an
    absent Flatpak fails, so the record is stuck. This explicit, record-only
    path removes the registry entry, the unchanged managed launcher, the
    install manifest and the managed desktop shortcut — never personal
    application data, and only after the payload's absence is confirmed:

    - Flatpak: the inventory must say the app is gone. An unsuccessful or
      indeterminate query refuses.
    - AppImage/portable: every recorded payload path must be gone. A live
      payload refuses (use Uninstall instead).
    - Container (deb/rpm) records always refuse: their status cannot be
      confirmed without engine inspection, which must stay out of this path.

    An edited desktop launcher also refuses, leaving record and launcher
    untouched for review.
    """
    spec = monitor.registry()[key]
    fmt = spec['format']
    if fmt in ('deb', 'rpm'):
        raise RuntimeError(
            'Container application records cannot be forgotten automatically; '
            'their install status can only be confirmed through the container engine.')
    if fmt == 'flatpak':
        import manager
        appid = spec.get('appid')
        if not appid:
            raise RuntimeError(
                'This Flatpak record has no application id; it cannot be confirmed absent.')
        installed = manager._flatpak_installed(appid)
        if installed is not False:
            raise RuntimeError(
                'The Flatpak installation could not be confirmed absent, so the record was kept.')
    elif fmt == 'appimage':
        manifest_path = spec.get('manifest') or ''
        info = {}
        if manifest_path and Path(manifest_path).is_file():
            try:
                info = json.loads(Path(manifest_path).read_text())
            except (OSError, ValueError):
                info = {}
        runtime = spec.get('runtime') or {}
        target = info.get('target') or runtime.get('target') or ''
        generation = info.get('generation') or runtime.get('generation') or ''
        if not (target or generation):
            raise RuntimeError(
                'This AppImage record has no payload path; it cannot be confirmed absent.')
        if target and Path(target).is_file():
            raise RuntimeError(
                'The AppImage payload still exists; use Uninstall instead of forgetting the record.')
    elif fmt == 'portable-archive':
        generation_raw = spec.get('generation') or ''
        target_raw = spec.get('target') or ''
        if not (generation_raw or target_raw):
            raise RuntimeError(
                'This portable record has no payload path; it cannot be confirmed absent.')
        if generation_raw and Path(generation_raw).is_dir():
            raise RuntimeError(
                'The portable application directory still exists; use Uninstall instead of forgetting the record.')
        if target_raw and Path(target_raw).is_file():
            raise RuntimeError(
                'The portable application executable still exists; use Uninstall instead of forgetting the record.')
    else:
        raise RuntimeError('Forget Record is not supported for this entry.')
    # Absence confirmed. Record-only removal; personal application data is
    # never touched. An edited launcher aborts before anything is mutated.
    if Path(spec.get('desktop', '')).is_file() and not remove_owned_launcher(spec):
        raise RuntimeError(
            'The desktop launcher was edited; it was kept and the record was left in place for review.')
    if fmt == 'appimage':
        manifest_path = spec.get('manifest') or ''
        if manifest_path:
            try:
                Path(manifest_path).unlink(missing_ok=True)
            except OSError:
                pass
    monitor.update_registry(key, None)
    import desktop_shortcuts
    note = desktop_shortcuts.remove_shortcut_on_uninstall(key)
    return ('Stale record removed. Personal application data was kept.' + note)


def _remove_cleanup(spec, cleanup, key):
    """Remove only an explicitly selected, still-verified per-app history dir."""
    import shutil
    for path in cleanup:
        if path not in allowed_cleanup_paths(key):
            raise RuntimeError('Managed cleanup path changed during uninstall.')
        p=Path(path)
        if not p.is_symlink() and p.is_dir():
            shutil.rmtree(p)



def remove_owned_launcher(spec):
    """Remove an unchanged managed launcher; never erase a modified one."""
    path=Path(spec['desktop'])
    if path.is_file() and not path.is_symlink() and \
            hashlib.sha256(path.read_bytes()).hexdigest()==spec.get('desktop_hash'):
        path.unlink()
        return True
    return False
