#!/usr/bin/env python3
"""Isolated physical smoke test for the cached-image artwork provider.

The `163bc53` optimization delivers Ember artwork to the QML scene as a
cached pixmap through a QQuickImageProvider (an ``image://`` URL) instead of
a base64 PNG data URI, on the claim that the rendered pixels are unchanged.
This kit proves that claim on a physical machine without touching the live
installation:

1. It regenerates every Ember capture with the *current* tree by invoking the
   proven capture harness (``tools/capture_v201_dialogs.py``) as a subprocess
   into a disposable directory. That harness builds its fixtures and renders
   offscreen inside its own isolated HOME/XDG tree, so nothing on the host is
   read or written.
2. It compares each regenerated PNG against the qualified baseline in
   ``evidence/v201-ember`` (captured at ``13cf772``, the candidate that
   preceded the optimization) pixel-for-pixel, decoding both through Qt and
   comparing raw RGBA bytes.

Rows split into two groups:

* **core** — real package artwork (AppImage, deb) and the drawn worker /
  letter-tile UI (progress, success, failure, details). These do not depend on
  the host icon theme and must match the baseline exactly. They decide the
  verdict.
* **review** — the remaining review formats. Those without shipped artwork
  fall back to a host themed icon, so they can legitimately differ on a machine
  with a different icon theme. They are reported for information and do not
  fail the smoke test on their own.

Exit status: 0 when every core row matches and nothing errored; 1 otherwise.

Usage: tools/smoke_artwork_provider.py [--baseline evidence/v201-ember]
                                      [--keep]
"""
import argparse
import hashlib
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# Deterministic rows: real artwork or drawn UI, no host icon theme involved.
CORE_ROWS = (
    'AppImage-dark', 'AppImage-light',
    'deb-dark', 'deb-light',
    'progress-dark', 'progress-light',
    'success-dark', 'success-light',
    'failure-dark', 'failure-light',
    'details-dark', 'details-light',
)

# Statuses.
MATCH, DIFF, SIZE, MISSING, ERROR = 'MATCH', 'DIFF', 'SIZE', 'MISSING', 'ERROR'


def load_rgba(path):
    """Decode a PNG to a fixed RGBA8888 QImage, or raise."""
    from qt_compat import QtGui
    image = QtGui.QImage(str(path))
    if image.isNull():
        raise RuntimeError(f'unreadable PNG: {path}')
    return image.convertToFormat(QtGui.QImage.Format.Format_RGBA8888)


def rgba_bytes(image):
    return bytes(image.constBits())


def count_diff_pixels(a, b):
    """Count 4-byte pixels that differ between two equal-length RGBA buffers."""
    diff = 0
    for i in range(0, len(a), 4):
        if (a[i] != b[i] or a[i + 1] != b[i + 1]
                or a[i + 2] != b[i + 2] or a[i + 3] != b[i + 3]):
            diff += 1
    return diff


def compare_row(baseline_png, candidate_png):
    """Return (status, diff_pixels, total_pixels) for one row."""
    if not candidate_png.exists():
        return MISSING, 0, 0
    try:
        base = load_rgba(baseline_png)
        cand = load_rgba(candidate_png)
    except RuntimeError as error:
        return ERROR, 0, 0
    if (base.width(), base.height()) != (cand.width(), cand.height()):
        return SIZE, 0, 0
    base_bytes, cand_bytes = rgba_bytes(base), rgba_bytes(cand)
    if base_bytes == cand_bytes:
        return MATCH, 0, base.width() * base.height()
    # Fast pre-check on the decoded bytes; only count pixels when they differ.
    return DIFF, count_diff_pixels(base_bytes, cand_bytes), base.width() * base.height()


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--baseline', type=Path, default=ROOT / 'evidence' / 'v201-ember',
                        help='directory of qualified baseline PNGs')
    parser.add_argument('--keep', action='store_true',
                        help='keep the regenerated captures for inspection')
    args = parser.parse_args()

    if not args.baseline.is_dir():
        print(f'FAIL baseline directory not found: {args.baseline}')
        return 2

    baseline_pngs = sorted(args.baseline.glob('*.png'))
    if not baseline_pngs:
        print(f'FAIL no baseline PNGs in {args.baseline}')
        return 2

    # QImage PNG decoding is safest with a GUI application present; the
    # offscreen platform keeps this headless.
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    os.environ.setdefault('QT_QUICK_BACKEND', 'software')
    from qt_compat import QtWidgets
    app = QtWidgets.QApplication([])  # noqa: F841 (kept alive for QImage)

    workdir = tempfile.mkdtemp(prefix='appinstall-smoke-')
    regen = Path(workdir) / 'v201-ember'
    print(f'Regenerating Ember captures with the current tree into {regen} ...')
    capture = subprocess.run(
        [sys.executable, str(ROOT / 'tools' / 'capture_v201_dialogs.py'), str(regen)],
        capture_output=True, text=True, timeout=900)
    if capture.returncode != 0:
        print('FAIL capture harness exited non-zero')
        tail = (capture.stdout + capture.stderr).strip().splitlines()
        print('\n'.join(tail[-25:]))
        if not args.keep:
            import shutil
            shutil.rmtree(workdir, ignore_errors=True)
        return 2

    results = {}
    for baseline_png in baseline_pngs:
        key = baseline_png.stem
        results[key] = compare_row(baseline_png, regen / (key + '.png'))

    core_fail, review_diff, errors = [], [], []
    print(f'\n{"row":<24}{"status":<9}{"diff":>10}{"of":>9}{"pct":>8}')
    print('-' * 60)
    for key in sorted(results):
        status, diff, total = results[key]
        pct = f'{100.0 * diff / total:.3f}%' if total and status == DIFF else ''
        marker = '' if status == MATCH else '  <-- ' + (
            'core row must match' if key in CORE_ROWS else 'icon-theme dependent')
        print(f'{key:<24}{status:<9}{diff:>10}{total:>9}{pct:>8}{marker}')
        if status != MATCH:
            if key in CORE_ROWS:
                core_fail.append(key)
            else:
                review_diff.append(key)
            if status == ERROR:
                errors.append(key)

    extra = sorted(p.stem for p in regen.glob('*.png')) if regen.is_dir() else []
    unexpected = [k for k in extra if k not in results]

    print('\nSummary')
    print(f'  core rows matched : {len(CORE_ROWS) - len(core_fail)}/{len(CORE_ROWS)}')
    print(f'  review rows differ: {len(review_diff)} (icon-theme dependent)')
    if errors:
        print(f'  errors            : {errors}')
    if unexpected:
        print(f'  unexpected extra  : {unexpected}')

    if args.keep:
        print(f'  regenerated captures kept in {regen}')
    else:
        import shutil
        shutil.rmtree(workdir, ignore_errors=True)

    if core_fail or errors or unexpected:
        print('\nVERDICT: FAIL — core artwork pixels changed or capture errored.')
        if core_fail:
            print('  core rows needing investigation: ' + ', '.join(core_fail))
        return 1

    print('\nVERDICT: PASS — the optimized artwork provider renders the qualified')
    print('pixels exactly on every deterministic row.')
    if review_diff:
        print('Note: icon-theme-dependent review rows differ '
              f'({", ".join(review_diff)}); this is expected when the host icon')
        print('theme differs from the capture machine and is not an artwork bug.')
    return 0


if __name__ == '__main__':
    sys.exit(main())