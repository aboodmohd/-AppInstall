#!/usr/bin/env python3
"""Reproducible M1 benchmark harness.

Measures CLI and QML smoke wall time and peak RSS in fresh isolated profiles,
module import medians, idle RSS/CPU, and (with --populated) startup against a
synthetic populated profile. Prints a table; --json writes raw samples plus the
machine configuration so later tasks can compute before/after deltas.

Cold means Python bytecode caches removed before the run; system-cold (page
cache eviction) is never claimed. All runs use isolated HOME/XDG directories
under a disk-backed temporary directory and never touch production data.
"""
import argparse
import base64
import json
import os
from pathlib import Path
import resource
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
VALID_PNG = ('iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAIAAACQkWg2AAAAFklEQVR42mPQnXmGJMQwqmFUw/DVAAAYGZIQKxM24wAAAABJRU5ErkJggg==')


def profile_env(root):
    env = dict(os.environ)
    env.update({
        'HOME': str(root),
        'XDG_DATA_HOME': str(root / 'data'),
        'XDG_CONFIG_HOME': str(root / 'config'),
        'XDG_STATE_HOME': str(root / 'state'),
        'XDG_CACHE_HOME': str(root / 'cache'),
        'APPINSTALL_APP_RUNTIME': str(root / 'data/appinstall-apps'),
    })
    return env


def populated_profile(root):
    """Deterministic synthetic profile: registry, icons and a catalog cache."""
    data = root / 'data/appinstall'
    data.mkdir(parents=True, exist_ok=True)
    (root / 'config').mkdir(parents=True, exist_ok=True)
    (root / 'state/appinstall').mkdir(parents=True, exist_ok=True)
    apps = root / 'data/applications'
    apps.mkdir(parents=True, exist_ok=True)
    entries = {}
    for index in range(24):
        ident = hashlib_id(index)
        desktop = apps / f'appinstall-{ident}.desktop'
        desktop.write_text(
            '[Desktop Entry]\nType=Application\n'
            f'Name=Synthetic App {index}\nIcon=/nonexistent/icon-{index}.png\n'
            f'Exec=/bin/true\nCategories=Utility;\nX-AppInstall-LaunchID=appimage:{ident}\n')
        # Valid 16x16 PNG (same pattern as the fixture validator in tools/).
        (root / 'data').mkdir(exist_ok=True)
        entries[f'appimage:{ident}'] = {
            'key': f'appimage:{ident}', 'name': f'Synthetic App {index}',
            'format': 'appimage', 'desktop': str(desktop),
            'command': '/bin/true', 'icon': f'/nonexistent/icon-{index}.png',
            'desktop_hash': __import__('hashlib').sha256(desktop.read_bytes()).hexdigest(),
            'manifest': str(data / f'{ident}.json'),
            'runtime': {'target': '/bin/true'},
            'standalone_launcher': str(data / f'{ident}.sh'),
        }
        (data / f'{ident}.json').write_text(json.dumps({'name': f'app{index}.json'}))
        icon_dir = root / 'data/icons/hicolor/16x16/apps'
        icon_dir.mkdir(parents=True, exist_ok=True)
        (icon_dir / f'app{index}.png').write_bytes(base64.b64decode(VALID_PNG))
    (data / 'launchers.json').write_text(json.dumps(entries))
    catalog = data / 'catalog-cache.json'
    catalog.write_text(json.dumps({'apps': [{'name': f'Catalog App {i}'} for i in range(200)]}))
    return root


def hashlib_id(index):
    import hashlib
    return hashlib.sha256(f'synthetic-{index}'.encode()).hexdigest()[:32]


def clear_bytecode():
    for cache in ROOT.rglob('__pycache__'):
        shutil.rmtree(cache, ignore_errors=True)
    for path in ROOT.glob('*.pyc'):
        path.unlink(missing_ok=True)


WRAPPER = r'''
import json, resource, subprocess, sys, time
command = json.loads(sys.argv[1])
before = resource.getrusage(resource.RUSAGE_CHILDREN)
start = time.perf_counter()
result = subprocess.run(command, capture_output=True, text=True, timeout=300)
wall = time.perf_counter() - start
after = resource.getrusage(resource.RUSAGE_CHILDREN)
print(json.dumps({
    'returncode': result.returncode,
    'wall_s': round(wall, 4),
    'user_s': round(after.ru_utime - before.ru_utime, 4),
    'sys_s': round(after.ru_stime - before.ru_stime, 4),
    'peak_rss_kib': after.ru_maxrss,
    'stderr_tail': result.stderr[-2000:],
}))
'''


def measure(command, env, cwd=ROOT):
    """Measure one child in a fresh wrapper so peak RSS is per-command."""
    proc = subprocess.run([sys.executable, '-c', WRAPPER, json.dumps([str(part) for part in command])],
                          env=env, cwd=str(cwd), capture_output=True, text=True, timeout=360)
    if proc.returncode:
        raise RuntimeError(f'benchmark wrapper failed: {command}\n{proc.stderr[-2000:]}')
    sample = json.loads(proc.stdout.strip().splitlines()[-1])
    if sample.pop('returncode'):
        raise RuntimeError(f"benchmark command failed: {command}\n{sample.pop('stderr_tail')}")
    sample.pop('stderr_tail', None)
    return sample


def import_median(module, runs):
    samples = []
    for _ in range(runs):
        start = time.perf_counter()
        proc = subprocess.run([sys.executable, '-c', f'import {module}'], cwd=str(ROOT),
                              capture_output=True, timeout=120)
        if proc.returncode:
            raise RuntimeError(f'import failed for {module}')
        samples.append(round(time.perf_counter() - start, 4))
    return {'median_s': statistics.median(samples), 'samples_s': samples}


MODULES = ('manager_qml', 'manager', 'repository_catalog', 'portable_update',
           'update_engine', 'launch_monitor', 'release_manifest')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--json')
    parser.add_argument('--runs', type=int, default=5)
    parser.add_argument('--populated', action='store_true')
    options = parser.parse_args(argv)
    if (options.runs < 1) or (options.runs > 25):
        parser.error('--runs must be between 1 and 25')
    results = {'runs': options.runs, 'populated': options.populated,
               'machine': {
                   'platform': sys.platform, 'python': sys.version.split()[0],
                   'executable': sys.executable, 'cpu_count': os.cpu_count(),
               }, 'cold': {}, 'warm': {}, 'imports': {}}
    gui_env = {'QT_QPA_PLATFORM': 'offscreen', 'APPINSTALL_DISABLE_UPDATE_TIMER': '1'}

    def series(command, extra_env, populated=False):
        samples = []
        for _ in range(options.runs):
            with tempfile.TemporaryDirectory(prefix='.bench-', dir=ROOT) as tmp:
                root = Path(tmp)
                if populated:
                    populated_profile(root)
                samples.append(measure(command, {**profile_env(root), **extra_env}))
        return samples

    clear_bytecode()
    results['cold']['cli'] = series(['bash', str(ROOT / 'appinstall'), '--version'], {})
    results['cold']['smoke'] = series([sys.executable, str(ROOT / 'manager_qml.py'), '--smoke'], gui_env,
                                       populated=options.populated)
    results['warm']['cli'] = series(['bash', str(ROOT / 'appinstall'), '--version'], {})
    results['warm']['smoke'] = series([sys.executable, str(ROOT / 'manager_qml.py'), '--smoke'], gui_env,
                                       populated=options.populated)
    for module in MODULES:
        results['imports'][module] = import_median(module, max(3, min(options.runs, 5)))

    # Idle RSS/CPU with the normal update timer enabled (populated profile).
    import subprocess as _sp
    with tempfile.TemporaryDirectory(prefix='.bench-idle-', dir=ROOT) as tmp:
        root = Path(tmp)
        if options.populated:
            populated_profile(root)
        env = {**profile_env(root), 'QT_QPA_PLATFORM': 'offscreen'}
        env.pop('APPINSTALL_DISABLE_UPDATE_TIMER', None)
        proc = _sp.Popen([sys.executable, str(ROOT / 'manager_qml.py')], env=env,
                         stdout=_sp.DEVNULL, stderr=_sp.DEVNULL, cwd=str(ROOT))
        try:
            time.sleep(4)
            def sample():
                stat = Path(f'/proc/{proc.pid}/stat').read_text().split()
                status = dict(line.split(':', 1) for line in
                              Path(f'/proc/{proc.pid}/status').read_text().splitlines() if ':' in line)
                return int(stat[13]) + int(stat[14]), int(status['VmRSS'].split()[0])
            ticks1, rss1 = sample()
            time.sleep(10)
            ticks2, rss2 = sample()
            hz = os.sysconf('SC_CLK_TCK')
            results['idle'] = {
                'timer_enabled': True,
                'cpu_percent': round((ticks2 - ticks1) / hz / 10 * 100, 3),
                'rss_kib': rss2, 'rss_kib_start': rss1,
            }
        finally:
            proc.terminate()
            proc.wait(timeout=10)
    # First-use latency: first inventory load vs repeat in a populated profile.
    with tempfile.TemporaryDirectory(prefix='.bench-first-', dir=ROOT) as tmp:
        root = Path(tmp)
        populated_profile(root)
        env = profile_env(root)
        code = (
            'import time, manager\n'
            'start = time.perf_counter(); first = manager.load_inventory_cached(); '
            'first_s = time.perf_counter() - start\n'
            'start = time.perf_counter(); second = manager.load_inventory_cached(); '
            'second_s = time.perf_counter() - start\n'
            'print(first_s, second_s, len(first), len(second))\n'
        )
        proc = subprocess.run([sys.executable, '-c', code.replace('\\n', '\n')],
                              env=env, cwd=str(ROOT), capture_output=True, text=True, timeout=300)
        if proc.returncode:
            raise RuntimeError('first-use probe failed: ' + proc.stderr[-2000:])
        first_s, second_s, count1, count2 = proc.stdout.split()
        results['first_use'] = {
            'first_inventory_s': float(first_s), 'repeat_inventory_s': float(second_s),
            'apps_first': int(count1), 'apps_repeat': int(count2),
        }
    # Minimal Qt process baseline (interpreter + QtWidgets only).
    results['qt_baseline'] = {}
    for label, code in (
            ('interpreter', 'print(1)'),
            ('qt_widgets', 'import qt_compat; print(1)')):
        samples = []
        for _ in range(3):
            samples.append(measure([sys.executable, '-c', code], profile_env(Path(tmp))))
        results['qt_baseline'][label] = {
            'wall_median_s': round(statistics.median(s['wall_s'] for s in samples), 4),
            'peak_rss_median_kib': int(statistics.median(s['peak_rss_kib'] for s in samples)),
        }
    # Footprints: shipped module bytes and compressed portable estimate.
    shipped = [p for p in ROOT.glob('*.py')]
    results['footprints'] = {
        'module_bytes': sum(p.stat().st_size for p in shipped),
        'module_count': len(shipped),
        'largest': sorted(
            ({'name': p.name, 'bytes': p.stat().st_size} for p in shipped),
            key=lambda item: -item['bytes'])[:8],
    }

    def median(samples):
        walls = [sample['wall_s'] for sample in samples]
        rss = [sample['peak_rss_kib'] for sample in samples]
        return {'wall_median_s': round(statistics.median(walls), 4),
                'wall_min_s': min(walls), 'wall_max_s': max(walls),
                'peak_rss_median_kib': int(statistics.median(rss)),
                'samples': samples}

    summary = {}
    for phase in ('cold', 'warm'):
        summary[phase] = {name: median(samples) for name, samples in results[phase].items()}
    print(json.dumps({'summary': summary, 'imports': results['imports'], 'idle': results.get('idle'), 'first_use': results.get('first_use'), 'qt_baseline': results.get('qt_baseline'), 'footprints': results.get('footprints')}, indent=2))
    if options.json:
        Path(options.json).write_text(json.dumps({**results, 'summary': summary}, indent=2) + '\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())
