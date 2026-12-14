# AppInstall v2.0.0 — M1 Performance Foundation: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Cut startup/import cost and GUI-thread blocking in the frozen v1.10.4
codebase — lazy imports, async metadata/icons on bounded workers, an inventory
cache, and disk-backed bounded staging — with measured improvements and no
feature loss.

**Architecture:** Keep Python + Qt/QML and every v1.10.4 behavior contract
(journaled transactions, signed-manifest verification, ownership/hash rules).
Change only *when* modules load, *which thread* catalog/icon work runs on, and
*where* staging/cache bytes live. Every task re-runs the committed benchmark
harness and the isolated unittest suite before committing.

**Tech Stack:** Python 3.14, PySide6/Qt6 (PyQt6 fallback via `qt_compat.py`),
unittest (1068 tests at baseline), git worktrees, isolated XDG profiles for
all local measurement.

**Spec:** `docs/V2_MASTER_PLAN.md` §2 (targets), §3 (debt), §7 M1 row;
`docs/V2_M0_BASELINE.md` (all baseline numbers below are M0 medians).

## Global Constraints

- Preserve Python and Qt/QML. No Electron, no rewrite, no Rust helper without
  demonstrated, measured performance benefit on a profiled hot spot.
- Targets (master plan §8, not guarantees): interactive startup < 1 s; idle
  GUI < 100 MiB; CLI < 30 ms and < 15 MiB; idle CPU < 1 %; portable
  ≤ 250 KiB where practical. Offscreen smoke is never interactive readiness.
- No new-format mutating backend in M1 (M6 is gated on M4 acceptance).
- Destructive tests only in disposable hosted environments; local measurement
  only in isolated profiles. Never touch production data, signing keys,
  installed applications, or existing containers while benchmarking.
- Carry every v1.10.4 limitation in `docs/V2_M0_BASELINE.md` §4 forward
  without claiming its test status improved unless genuinely retested.

## Review Focus

- Populated-profile startup: M0 measured an *empty* isolated profile
  (smoke warm 1.151 s, idle 140.5 MiB). A profile resembling the owner's
  (registry + icons + catalog caches) may behave differently — M1 Task 1
  must add a synthetic populated-profile fixture (generated, disposable),
  never the production profile.
- Malformed icon bytes on a worker thread must degrade to the deterministic
  fallback, never crash the GUI thread or poison the cache.
- Timer duplication: `manager_qml.py` update timers (:914,:925) must remain
  exactly single-instance after import restructuring; idle CPU re-measured
  with the timer *enabled* in Task 4.
- Cache staleness vs ownership: an inventory cache must never resurrect
  registry entries whose files/hash no longer verify (M0 §3 ownership rule).
- Circular imports: `manager_qml` imports `manager`; deferring sibling
  imports must not create import-order fragility on the PyQt6 fallback path.

---

### Task 1: Committed reproducible benchmark harness

**Files:**
- Create: `tools/benchmark_m0.py`
- Test: harness self-check mode (no GUI test needed)

**Interfaces:**
- Consumes: entry points `appinstall --version`, `python3 manager_qml.py --smoke`,
  `python3 -X importtime` per module.
- Produces: `benchmark_m0.py [--json OUT] [--runs N] [--populated]` printing the
  M0 table (CLI/smoke cold+warm wall & peak RSS, idle RSS/CPU, import medians,
  footprints) with fresh isolated profiles per run; non-zero exit on harness
  failure. Later tasks consume its JSON for before/after deltas.

- [ ] **Step 1: Port the M0 measurement method** (isolated HOME/XDG per run,
  `__pycache__` clean for cold first run, `ru_maxrss` wrapper, offscreen +
  `APPINSTALL_DISABLE_UPDATE_TIMER=1`, importtime median-of-3) into
  `tools/benchmark_m0.py`; make it cwd-independent (the v1.10.4 gate
  PYTHONPATH lesson, M0 §1: resolve repo root from the script location).
- [ ] **Step 2: Run it at baseline** and verify the table reproduces
  `docs/V2_M0_BASELINE.md` §2 within ±20 % on this host (record host/load).
- [ ] **Step 3: Add a synthetic populated-profile fixture** (generated
  registry/icons/catalog cache in a temp profile; deterministic sizes) and a
  `--populated` mode measuring smoke + idle against it.
- [ ] **Step 4: Commit** `tools/benchmark_m0.py` (+ fixture generator).
  Acceptance: harness reproduces M0 §2 table ±20 %; populated fixture exists.

### Task 2: Lazy imports — manager_qml entry chain

**Files:**
- Modify: `manager_qml.py` (top imports :23,:25,:36–46), possibly `qt_compat.py`
- Test: existing import/smoke tests + new `tests/test_lazy_imports.py`

**Interfaces:**
- Consumes: harness JSON from Task 1.
- Produces: deferred loading of `flathub_catalog`, `repository_catalog`,
  `catalog_metadata`, `catalog_artwork`, `catalog_browse`, `update_engine`,
  `repository_upgrades`, `appimage_updates` behind first-use accessors;
  `--smoke` behavior identical.

- [ ] **Step 1: Failing characterization test** — import `manager_qml` in a
  subprocess with an import hook asserting the deferred modules are absent
  from `sys.modules` after import but present after first catalog use.
- [ ] **Step 2: Run it, confirm failure** at baseline.
- [ ] **Step 3: Implement deferred imports** (module-level `__getattr__` /
  lazy loader objects); keep QtCore/QtQml eager (the engine needs them),
  defer QtGui/QtWidgets only if the smoke path proves they are unused
  pre-window.
- [ ] **Step 4: Measure** — acceptance: `manager_qml` import median <= 225 ms
  (half of M0 447 ms); smoke warm median <= 1.05 s and no worse than M0
  1.151 s by >5 %; `python3 -m unittest discover -s tests` in an isolated
  profile green (>=1068 tests, 0 failures).
- [ ] **Step 5: Commit.**

### Task 3: Lazy imports — manager.py backend chain

**Files:**
- Modify: `manager.py` (top imports :25–27), `repository_catalog.py` (:19)
- Test: `tests/test_lazy_imports.py` (extended), existing manager tests

**Interfaces:**
- Consumes: Task 2 patterns.
- Produces: `container_backend`, `diagnostics_core` loaded on first backend
  use in `manager.py`; `container_backend` deferred in `repository_catalog`
  until a container-backed query runs. `launch_monitor` stays eager only
  where registry reads are on the startup path (prove by test).

- [ ] **Step 1: Failing test** mirroring Task 2 for `import manager` and
  `import repository_catalog`.
- [ ] **Step 2: Implement; measure.** Acceptance: `manager` import median
  <= 135 ms (half of M0 267 ms); `repository_catalog` <= 60 ms (half of
  117 ms); suite green; no circular-import failures on PySide6 *and* PyQt6
  fallback import paths (subprocess import probes).
- [ ] **Step 3: Commit.**

### Task 4: Bounded async metadata/icons + idle-CPU proof

**Files:**
- Create: `workers.py` (bounded executor helper: caps, timeouts, owner-thread callbacks)
- Modify: `repository_catalog.py` (:411 pool -> helper), `catalog_artwork.py`
  (all icon paths; decode pattern at :170), `catalog_metadata.py`,
  `flathub_catalog.py`, `manager_qml.py` (timer sites :914,:925,:1633,:1645
  stay single-instance)
- Test: `tests/test_workers.py`, icon-path tests

**Interfaces:**
- Consumes: `ThreadPoolExecutor(max_workers=4)` precedent at
  `repository_catalog.py:411`; `QImageReader` decode at `catalog_artwork.py:170`.
- Produces: `workers.submit_bounded(fn, *, max_workers, timeout)` used by all
  catalog network/decode paths; every icon path decode-validates bytes with
  deterministic fallback on malformed input.

- [ ] **Step 1: Failing tests** — (a) malformed icon bytes through each icon
  path return the fallback, never raise on the caller thread; (b) audit test:
  no `urllib` fetch or `QImageReader` decode on GUI-thread call paths
  (instrumented probe or AST-level check); (c) single update-timer instance.
- [ ] **Step 2: Implement** the helper and route metadata/icon fetch+decode
  through it; keep result ordering/identity semantics identical.
- [ ] **Step 3: Measure idle with the update timer ENABLED** (offscreen,
  populated fixture from Task 1): acceptance idle CPU < 1 % over 10 s; idle
  RSS reported honestly (M0 offscreen/empty/timer-off floor was 140.5 MiB
  vs the < 100 MiB program target — itemize the Qt baseline cost before
  claiming pass/fail).
- [ ] **Step 4: Suite green; commit.**

### Task 5: Inventory cache with hash-safe invalidation

**Files:**
- Modify: `manager.py` (`load_inventory` path), `launch_monitor.py` (registry reads)
- Test: `tests/test_inventory_cache.py`

**Interfaces:**
- Consumes: ownership rule — manager-owned files deletable only after hash
  verification (M0 §3); registry under `$XDG_DATA_HOME/appinstall/`.
- Produces: cache keyed by (path, mtime_ns, size) + registry `desktop_hash`
  re-verification on hit; timing counters exposed to the harness.

- [ ] **Step 1: Instrument first** — add `load_inventory` timing behind the
  harness; record the uncached repeat-load median as this task's baseline.
- [ ] **Step 2: Failing tests** — mutated/deleted registry entry, changed
  `desktop_hash`, and corrupt cache file each invalidate correctly.
- [ ] **Step 3: Implement the cache.**
- [ ] **Step 4: Measure.** Acceptance: repeat inventory load median -50 % vs
  Step 1 baseline in the harness populated fixture; staleness tests green;
  full suite green.
- [ ] **Step 5: Commit.**

### Task 6: Disk-backed bounded staging + portable footprint

**Files:**
- Modify: `url_install.py` (staging), `source_transaction.py` (temp dirs),
  `portable_update.py` (download staging)
- Test: `tests/test_staging.py`
- Evidence: payload audit listing (largest files in the 1,023,968 B portable tree)

**Interfaces:**
- Consumes: M0 footprint table (portable compressed 312,423 B today).
- Produces: tmpfs detection (statvfs/mountinfo); when `/tmp` is RAM-backed,
  stage under `$XDG_STATE_HOME/appinstall/staging` (disk-backed), bounded by
  the size caps already present in `url_install.py`; payload cuts that
  remove bytes without removing features.

- [ ] **Step 1: Failing tests** — tmpfs detection true/false fixtures; staging
  path selection; size-cap refusal unchanged.
- [ ] **Step 2: Implement** staging selection + payload audit; apply only
  evidence-backed cuts (dead bytes, duplicate icons where a smaller set is
  provably sufficient — with theme/screenshot tests green).
- [ ] **Step 3: Measure.** Acceptance: portable archive <= 250 KiB (256,000 B)
  or a written, measured explanation of why not; staging tests green; suite
  green; extraction sizes re-reported in the M1 closeout.
- [ ] **Step 4: Commit.**

## M1 acceptance (whole milestone)

- All six tasks committed on `v2.0.0-development` (no merge to `main`, no
  intermediate release).
- Before/after table from `tools/benchmark_m0.py` in the M1 closeout doc:
  import medians halved for manager_qml/manager/repository_catalog; smoke
  warm median improved and reported cold+warm; idle RSS/CPU reported with
  timer enabled *and* disabled, populated fixture; CLI still < 30 ms /
  < 15 MiB; portable bytes reported against the 250 KiB target.
- `python3 -m unittest discover -s tests` isolated: >=1068 tests, 0 failures.
- M0 §4 limitations carried forward unchanged unless genuinely retested in a
  disposable hosted environment; interactive startup remains owner-observed.
- M2 does not start until the owner accepts M1 measurements.
