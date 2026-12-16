"""Compare first paint and ten-second idle cost in exported source trees."""
import argparse
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time


def compare(before, after):
    if not before or len(before) != len(after):
        raise ValueError('Incomplete pair')
    result = {}
    for name, rows in [('baseline', before), ('candidate', after)]:
        result[name] = {key: statistics.median(row[key] for row in rows) for key in rows[0]}
    result['delta'] = {key: round(result['candidate'][key] - value, 3)
                       for key, value in result['baseline'].items()}
    return result


def child(stage, started):
    sys.path.insert(0, os.getcwd())
    import resource
    from qt_compat import QtCore, QtWidgets
    app = QtWidgets.QApplication([])
    if stage == 'review':
        import confirm
        path = Path.home() / 'probe.flatpakref'
        path.write_text('[Flatpak Ref]\nName=io.owner.Probe\n')
        window = confirm.review_window(path, 'flatpakref', {'appid':'io.owner.Probe'},
                                       'Probe', 'Install this application.', '', 'User installation')
    elif stage == 'progress':
        import threading
        import container_ui
        stop = threading.Event()
        container_ui.Workflow.read = lambda self: stop.wait(30)
        window = container_ui.Workflow(['probe.deb'])
    else:
        import result_ui
        window = (result_ui.SuccessDialog('Probe','Installed and verified.') if stage == 'success'
                  else result_ui.FailureDialog('Probe','network','Connection failed.', 'HTTP 503'))

    def finish():
        rss = next(line.split()[1] for line in Path('/proc/self/status').read_text().splitlines()
                   if line.startswith('VmRSS:'))
        print(json.dumps(dict(paint_ms=round((paint-started)*1000, 2), idle_kib=int(rss),
                              peak_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                              cpu_pct=round(100*(time.process_time()-cpu)/(time.monotonic()-paint), 3))))
        # A busy workflow deliberately ignores close requests. Stop the
        # measurement loop directly, then join the simulated worker below.
        app.exit(0)

    timer = QtCore.QTimer()
    timer.setTimerType(QtCore.Qt.TimerType.PreciseTimer)
    timer.setSingleShot(True)
    timer.timeout.connect(finish)

    def painted():
        nonlocal paint, cpu
        paint, cpu = time.monotonic(), time.process_time()
        timer.start(10000)

    class Watch(QtCore.QObject):
        seen = False
        def eventFilter(self, obj, event):
            if not self.seen and event.type() == QtCore.QEvent.Type.Paint:
                self.seen = True
                QtCore.QTimer.singleShot(0, painted)
            return False

    paint = cpu = 0
    watch = Watch()
    getattr(window, 'view', window).installEventFilter(watch)
    window.show()
    app.exec()
    if stage == 'progress':
        stop.set()
        window.job.wait()


def measure(root, stage):
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(PATH='/usr/bin:/bin', LANG='C.UTF-8', HOME=tmp, TMPDIR=tmp,
                   QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software', XDG_RUNTIME_DIR=tmp)
        for key in ('CONFIG','CACHE','DATA','STATE'):
            env[f'XDG_{key}_HOME'] = tmp + '/' + key
        cmd = [sys.executable, str(Path(__file__).resolve()), '--child', stage]
        return json.loads(subprocess.check_output(cmd + [str(time.monotonic())],
                                                 cwd=root, env=env, timeout=25))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--candidate', type=Path, default=Path.cwd())
    parser.add_argument('--runs', type=int, default=5)
    parser.add_argument('--json', type=Path, required=True)
    args = parser.parse_args()
    from concurrent.futures import ThreadPoolExecutor
    stages = ('review','progress','success','failure')
    rows = {stage: [[], []] for stage in stages}
    with ThreadPoolExecutor(len(stages)) as pool:
        for i in range(args.runs):
            for index in (i % 2, 1-i % 2):
                root = (args.baseline, args.candidate)[index]
                jobs = {stage: pool.submit(measure, root, stage) for stage in stages}
                for stage, job in jobs.items():
                    rows[stage][index].append(job.result())
    args.json.write_text(json.dumps({key: dict(samples=value, **compare(*value))
                                    for key, value in rows.items()}, indent=2) + '\n')


if __name__ == '__main__':
    if sys.argv[1:2] == ['--child']:
        child(sys.argv[2], float(sys.argv[3]))
    else:
        main()
