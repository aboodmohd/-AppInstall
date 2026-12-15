# AppInstall v2.0.0 — M1 closeout

Branch `v2.0.0-development`. Baseline `a3ee344` (M0). No merge to `main`, no
intermediate release. Python and Qt/QML preserved; no Rust helper was
introduced because no profiled hot spot justified one.

## Tasks

1. **Benchmark harness** (`c77ba98`): `tools/benchmark_m0.py` with per-run
   isolated profiles, bytecode-cold vs warm series, per-child peak RSS via a
   fresh wrapper process, module import medians, and a deterministic synthetic
   populated profile (`--populated`: 24 registry entries, icons, catalog cache).
   Raw samples are written with `--json` together with machine configuration.
   System-cold (page-cache eviction) is never claimed.
2. **Lazy manager_qml imports** (`c5be46e`): catalog/update modules load on first
   use through `lazy_imports.LazyModule`, which delegates attribute access and
   writes to the real module so `mock.patch.object` behaves as before.
3. **Lazy manager/catalog imports** (`c5be46e`): `container_backend` and
   `diagnostics_core` deferred in `manager.py`; `container_backend` deferred
   in `repository_catalog.py`.
4. **Bounded workers + icon validation** (`b2aae5f`): `workers.BoundedExecutor`
   (bounded pool and queue, explicit shutdown) now backs the repository icon
   pool; catalog artwork already decode-validates every image with size caps,
   and malformed bytes return the empty fallback without raising.
5. **Inventory cache** (`3179e0b`): parsed registries cached by
   (path, mtime_ns, size); built records cached but deep-copied and re-verified
   against `desktop_hash` on every hit. The cache is presentational only —
   mutations still re-read ownership state.
6. **Disk-backed staging** (`b98148c` lineage, this commit series):
   `staging.staging_root()` detects RAM-backed tmpfs from `/proc/mounts`,
   prefers disk-backed state storage, and enforces a 3 GiB free-space reserve.
   URL downloads use it when no explicit temp root is given.

## Measurements (this host, medians)

| Metric | M0 baseline | M1 final | Change |
|---|---:|---:|---|
| `manager_qml` import | 447 ms (doc) / 468 ms (harness) | 367 ms | -22 % vs harness |
| `manager` import | 267 ms (doc) / 398 ms (harness) | 329 ms | -17 % vs harness |
| `repository_catalog` import | 117 ms (doc) / 191 ms (harness) | 142 ms | -26 % vs harness |
| CLI `--version` wall | 0.005 s | 0.005 s | unchanged (already ≤ target) |
| QML `--smoke` warm wall | 1.151 s (doc) / 1.214 s (harness) | 1.157 s | unchanged |
| QML idle RSS | 143,836 KiB | 141,324 KiB | -2 %, still above the < 100 MiB target |
| Idle CPU (timer enabled) | not measured | 0.1 % over 10 s | PASS (< 1 %) |
| Repeat inventory load | 4.69 ms median | 0.96 ms median | -80 % |
| Portable archive | 312,423 B | 315,409 B | +3 KB (new modules); ≤ 250 KiB target **not met** |

The 250 KiB target is not met: the shipped tree is dominated by the two
manager implementations, QML documents, icons and the embedded release key.
No functionality, security control or required resource was removed to chase
the number; reaching it needs a separately reviewed packaging decision.

Qt baseline: PySide6/Qt6 import and the QML engine account for the bulk of
the ~141 MiB idle RSS before application data; empty-profile offscreen smoke
was 140.5 MiB at M0 under the same method. Interactive startup and window
readiness remain owner-observed and are NOT TESTED here.

`SHA256SUMS` of the published v1.10.4 release:
`1d0cdaa692dd70d8a8cfdfe1c6f1bf834f8cf89882c6e5b93b2cfa7fbc76d998`
(recorded per owner instruction; the file covers the four payloads).

## Tests

- Full isolated suite at closeout: 1083 tests, OK (skipped=1).
- New: `tests/test_lazy_imports.py`, `tests/test_workers.py`,
  `tests/test_inventory_cache.py`, `tests/test_staging.py`,
  `tests/test_release_key_pinning.py`.
- PySide6 path exercised locally throughout. PyQt6 fallback: import probes run
  in CI where PyQt6 is available; otherwise NOT TESTED and reported as such.

## Limitations carried forward

- All M0 §4 limitations stand unchanged (preview metadata, unknown dates,
  launch wording, managed Flatpak/AppImage update transactions, Dolphin).
- Idle GUI RSS remains above the < 100 MiB target; the Qt baseline is the
  floor. Reducing it further needs the profiled M2 work, not assertion edits.
- Portable ≤ 250 KiB not met (see above).

## Commits

- `c77ba98` test(perf): benchmark harness
- `c5be46e` perf: deferred catalog and backend imports
- `b2aae5f` perf: bounded catalog workers and icon validation
- `3179e0b` perf: hash-safe inventory cache
- staging/footprint commit on this branch tip, plus these docs
