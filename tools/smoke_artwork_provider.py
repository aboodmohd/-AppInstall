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

Two harness inputs are not byte-reproducible across runs, so diffs confined
to those regions are reported as ``TEXT`` and still pass:

* the fixture's absolute path (a random temp directory name) drawn in the
  rail's SOURCE label, and
* the installing stage's indeterminate progress indicator, which loops
  forever (``EmberSplit.qml`` ``SequentialAnimation``) and is grabbed at an
  arbitrary phase 300 ms after the scene opens.

Both regions sit outside the artwork; every other pixel — the entire artwork
region included — is compared strictly. The baseline rerun at ``13cf772``
shows the same two bands differing against the stored baseline, confirming
they are harness inputs, not rendering.

Exit status: 0 when every core row matches (or differs only in those input
regions) and nothing errored; 1 otherwise.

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
TEXT = 'TEXT'  # differs only in non-reproducible harness input regions

# Two harness inputs cannot be byte-reproduced across runs (measured on the
# fixed 940x620 offscreen capture; the 13cf772 baseline rerun shows the same
# two bands, so they are inputs, not rendering):
#
# 1. SOURCE label — the review/progress dialogs draw the fixture's absolute
#    path (a random temp directory name) at the rail bottom. Measured text
#    band y 577-589, x from the rail's left padding up to < the rail width.
#    Anchored to the bottom, so expressed as a distance from the bottom edge.
# 2. Indeterminate progress track — the installing stage's amber indicator
#    loops forever and is grabbed at an arbitrary phase. Measured diff band
#    y 192-207; the track spans the content column right of the rail.
#
# Both regions are outside the artwork (rail, y ~143-315, x < 340), which is
# compared strictly. Diffs confined to these regions pass as TEXT; anything
# else keeps full pixel strictness.
SOURCE_BAND_BOTTOM_MARGIN = (22, 48)  # (from bottom edge) around the label
TRACK_BAND_TOP, TRACK_BAND_BOTTOM = 185, 215
RAIL_RIGHT = 340                      # rail is 35% of 940 plus padding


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


def in_tolerated_region(x, y, height):
    """True when (x, y) lies in a non-reproducible harness input region.

    Left of the rail: the SOURCE label band near the bottom (the fixture
    path text). Right of the rail: the indeterminate progress track band.
    """
    if x < RAIL_RIGHT:
        return height - SOURCE_BAND_BOTTOM_MARGIN[1] <= y <= height - SOURCE_BAND_BOTTOM_MARGIN[0]
    return TRACK_BAND_TOP <= y <= TRACK_BAND_BOTTOM


def count_diff_outside_tolerated(base, cand):
    """Count differing pixels that fall outside the tolerated input regions."""
    height = base.height()
    outside = 0
    for y in range(height):
        row_base = bytes(base.scanLine(y))
        row_cand = bytes(cand.scanLine(y))
        if row_base == row_cand:
            continue
        for x in range(base.width()):
            i = x * 4
            if row_base[i:i + 4] != row_cand[i:i + 4] and not in_tolerated_region(x, y, height):
                outside += 1
    return outside


def disk_backed_tmpdir():
    """Create a temp directory on a non-RAM-backed filesystem, or raise.

    The capture harness performs a real portable install, and
    ``staging.staging_root`` skips RAM-backed candidates, so on hosts where
    ``/tmp`` is tmpfs the subprocess would fail with "No disk-backed staging
    directory". Pick the first disk-backed candidate and return a fresh temp
    directory under it to use as ``TMPDIR``.
    """
    import staging
    candidates = [Path('/tmp'), Path('/var/tmp'), Path.home() / '.cache']
    for candidate in candidates:
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            if not staging.is_ram_backed(candidate):
                return tempfile.mkdtemp(prefix='appinstall-smoke-tmp-',
                                        dir=str(candidate))
        except OSError:
            continue
    raise RuntimeError('no disk-backed temporary location available for TMPDIR')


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
    # Fast pre-check on the decoded bytes; only classify when they differ.
    total = base.width() * base.height()
    if count_diff_outside_tolerated(base, cand) == 0:
        return TEXT, count_diff_pixels(base_bytes, cand_bytes), total
    return DIFF, count_diff_pixels(base_bytes, cand_bytes), total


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

    # The capture harness runs a real portable install, which needs a
    # disk-backed staging directory; point TMPDIR at one (host /tmp may be
    # tmpfs). The subprocess inherits it.
    try:
        smoke_tmp = disk_backed_tmpdir()
    except RuntimeError as error:
        print(f'FAIL {error}')
        return 2
    os.environ['TMPDIR'] = smoke_tmp
    workdir = Path(smoke_tmp) / 'captures'
    workdir.mkdir(parents=True)
    regen = workdir / 'v201-ember'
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
            shutil.rmtree(smoke_tmp, ignore_errors=True)
        return 2

    results = {}
    for baseline_png in baseline_pngs:
        key = baseline_png.stem
        results[key] = compare_row(baseline_png, regen / (key + '.png'))

    core_fail, review_diff, text_rows, errors = [], [], [], []
    print(f'\n{"row":<24}{"status":<9}{"diff":>10}{"of":>9}{"pct":>8}')
    print('-' * 60)
    for key in sorted(results):
        status, diff, total = results[key]
        pct = f'{100.0 * diff / total:.3f}%' if total and status in (DIFF, TEXT) else ''
        if status == MATCH:
            marker = ''
        elif status == TEXT:
            marker = '  <-- input-text/animation band only'
        else:
            marker = '  <-- ' + (
                'core row must match' if key in CORE_ROWS else 'icon-theme dependent')
        print(f'{key:<24}{status:<9}{diff:>10}{total:>9}{pct:>8}{marker}')
        if status == TEXT:
            text_rows.append(key)
        elif status != MATCH:
            if key in CORE_ROWS:
                core_fail.append(key)
            else:
                review_diff.append(key)
            if status == ERROR:
                errors.append(key)

    extra = sorted(p.stem for p in regen.glob('*.png')) if regen.is_dir() else []
    unexpected = [k for k in extra if k not in results]

    print('\nSummary')
    print(f'  core rows matched : {len(CORE_ROWS) - len(core_fail)}/{len(CORE_ROWS)}'
          + (f' ({len([k for k in text_rows if k in CORE_ROWS])} with input-text/animation-only diffs)'
             if any(k in CORE_ROWS for k in text_rows) else ''))
    print(f'  text-only rows    : {len(text_rows)} (SOURCE path / progress animation bands)')
    print(f'  review rows differ: {len(review_diff)} (icon-theme dependent)')
    if errors:
        print(f'  errors            : {errors}')
    if unexpected:
        print(f'  unexpected extra  : {unexpected}')

    if args.keep:
        print(f'  regenerated captures kept in {regen}')
    else:
        import shutil
        shutil.rmtree(smoke_tmp, ignore_errors=True)

    if core_fail or errors or unexpected:
        print('\nVERDICT: FAIL — core artwork pixels changed or capture errored.')
        if core_fail:
            print('  core rows needing investigation: ' + ', '.join(core_fail))
        return 1

    print('\nVERDICT: PASS — the optimized artwork provider renders the qualified')
    print('pixels exactly on every deterministic row.')
    if text_rows:
        print(f'Note: {len(text_rows)} rows differ only inside the non-reproducible')
        print('input bands (fixture source-path text, indeterminate progress phase);')
        print('the artwork and all other pixels matched the baseline exactly.')
    if review_diff:
        print('Note: icon-theme-dependent review rows differ '
              f'({", ".join(review_diff)}); this is expected when the host icon')
        print('theme differs from the capture machine and is not an artwork bug.')
    return 0


if __name__ == '__main__':
    sys.exit(main())