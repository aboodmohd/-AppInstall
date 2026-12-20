# AppInstall v2.0.1 — Ember Split Production Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ship the approved Prototype A installation experience for all 13 package formats on the development branch, stopping for owner acceptance.

**Architecture:** A native QDialog hosts a Qt Quick scene via QQuickWidget. Python owns metadata, policy, jobs and outcomes; QML draws the current state and requests actions. Keep the existing dispatch boundaries, including separate review subprocesses, and use the same scene for progress and results without rerunning an installation.

**Tech Stack:** Python 3, Qt 6 Quick/QML, PySide6 6.12.1 preferred, PyQt6 fallback through `qt_compat.py`, Bash, unittest.

**Spec:** [Program plan](../../V2_0_1_PLAN.md), [prior milestones](../../V2_0_1_PROGRESS.md), [approved A](../../../prototypes/v201_ui/PrototypeA.qml), [reference captures](../../../evidence/v201-ui-prototypes/index.html). Owner selection of A supersedes the pending direction decision and M3/M4 visual treatment. Execute inline using `executing-plans` after owner plan confirmation.

## Global Constraints

- Work only on `v2.0.1-development` from `1991294`; preserve `main`, `origin/main`, signed v2.0.0, sequence 101 and release assets. No merge, release bump, signing, tagging or publication.
- Python + Qt/QML retained; no Electron, no rewrite, no Rust. Preserve the unified engine, architecture/backend checks, staged hashes, warnings, explicit approvals, cancellation rules and signed-release security architecture.
- Keep My Applications, duplicate detection/migration, and desktop shortcut behavior intact. No production dependency on prototypes, gallery assets, synthetic metadata, progress timers or stage switchers.
- Default 940 × 620 logical pixels; native decorated, resizable Linux windows. Retain split artwork rail, glow, typography, amber accent, custom controls, focus indication and native light/dark selection.
- Run every test, capture and benchmark with fresh disposable HOME, XDG_CONFIG_HOME, XDG_DATA_HOME, XDG_CACHE_HOME, XDG_STATE_HOME, XDG_RUNTIME_DIR (0700) and TMPDIR. Clear inherited AppInstall path overrides and host desktop/session sockets. Stub external mutations, authentication, package tools, launchers and network locally. Never touch live applications, containers, packages, settings, launchers or trust state.
- Commands below assume repository root and that isolation. Use `QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software` for GUI tests. One QApplication per child process; finish workers and dispose windows before teardown.
- For each RED step record the intended failure and checkpoint only its tests. For GREEN refresh the affected `PKGBUILD` BLAKE2b entries in source order, run `python3 -m unittest discover -s tests -p test_pkgbuild_source_checksums.py`, review the scoped diff and commit only the task files. Record both checkpoints in the progress log. Never weaken a behavioral assertion to pass.
- Physical KDE Wayland, hardware rendering, real window management and real HiDPI/fractional scaling remain **NOT TESTED** until owner verification.

## Review Focus

1. Broken QML or unavailable Qt must never turn into approval, including URL review (Tasks 1, 3, 6).
2. Long localized names, missing icons and markup-like descriptions must not hide warnings or actions or load external content (Task 3).
3. A declined extraction, unknown Flatpak ID or unverified remote must not display success even with exit zero (Task 5).
4. Rapid activation, Escape or window close while a job finishes must not duplicate work, release a live engine or delete an in-use download (Tasks 4, 6).
5. A deployment missing one scene file must fail before writing; uninstall must preserve modified and unrelated files (Task 2).

---

## File map and test conventions

`ember_ui.py` owns the Qt host and presentation updates; `install_ui/EmberSplit.qml` owns layout and stages, `Glow.qml` the artwork wash and `Action.qml` the accessible button/link variants. `confirm.py` maps passive metadata. `result_ui.py` adapts result callbacks. `container_ui.py`, `appinstall`, `install_ui_flow.py` and `url_dialog.py` connect their existing workflows. `integration.py` and `PKGBUILD` ship the assets. `tools/` and `evidence/v201-ember/` hold reproducible measurements and captures.

For each task run the stated unittest command twice, before and after implementation. Test snippets below are method names and assertions; use `unittest.TestCase`, `unittest.mock`, temporary files and real Qt events. Bind `root` to the loaded scene, `dialog` to its host, and mocks to the actual boundary named in each step. Do not expose test-only production actions.

### Task 1: Render the four stages in a native dialog

**Files:** Create `ember_ui.py`, `install_ui/{EmberSplit,Glow,Action}.qml`, `tests/test_ember_ui.py`; modify `qt_compat.py`.

**Interfaces:**
- Consumes: `qt_compat.QtCore`, `QtGui`, `QtWidgets`, `Signal`, `Slot`; `ui_style.maybe_dark(app)`.
- Produces: `qt_compat.quick_widgets() -> module` lazily using the selected binding; `EmberDialog(parent=None)` with `scene: QQuickItem`, `requested = Signal(str)`, `present(stage: str, data: dict) -> None`, inherited `exec/show/accept/reject/grab`. `data` is a replacement map: strings `name, description, iconSource, format, size, warning, technical, headline, category, logs, stageText, primaryLabel`; `facts` list of `{label, value}` strings; `actions` list of enabled action IDs; `fraction` float or None. Missing keys default empty/None.

- [ ] Write `test_native_scene`, `test_no_synthetic_completion`, `test_missing_scene`:
  ```python
  self.assertEqual(dialog.size(), QtCore.QSize(940, 620))  # roomy virtual screen
  self.assertFalse(dialog.grab().isNull())
  self.assertEqual(root.property("stage"), "installing")  # after 100% and event processing
  self.assertTrue(root.property("indeterminate"))  # after replacing fraction with None
  with self.assertRaises(RuntimeError): EmberDialog()  # patched missing QML path
  ```
- [ ] RED: `python3 -m unittest discover -s tests -p test_ember_ui.py -v` → missing host.
- [ ] Adapt A and its glow; split out controls. Bind `stage`, `data`, `dark`, `indeterminate`; emit `requested(string action)` only for current visible enabled controls. Use plain text, bounded scrolling content, persistent warning and footer, compact rail on narrow screens. Preserve keyboard traversal, Enter/Space, Escape through host policy, visible focus and Accessible names/roles/actions. Move focus on stage changes. No fake checklist, countdown, launch flash or auto-advance.
- [ ] Implement host using zero-margin QQuickWidget, `SizeRootObjectToView`, local absolute source beside the module, available-screen bounds and palette change notifications. Keep desktop acceleration default; select software before Quick initialization for headless platforms, honor explicit renderer settings. On initialization failure allow one software restart **only before any action** in a standalone process; otherwise fail closed. Never restart a running transaction. Reject missing roots and load errors.
- [ ] GREEN: rerun Task 1 command under both bindings in separate environments → four stages render, no QML warnings; test keyboard activation once, hidden controls unfocusable, resize and palette change. Verify desktop selection logic with mocked environment only.
- [ ] Commit `feat(ui): host Ember Split in a native Qt Quick dialog`.

### Task 2: Deploy the complete scene

**Files:** Modify `integration.py`, `PKGBUILD`, `tests/test_qml_resources.py`, `tests/test_installer.py`; create root symlinks `install-ui-EmberSplit.qml`, `install-ui-Glow.qml`, `install-ui-Action.qml`.

**Interfaces:** Consumes Task 1 files. Produces identical relative `install_ui/` paths beside `ember_ui.py` under `$XDG_DATA_HOME/appinstall` and `/usr/lib/abood-appinstall`.

- [ ] Add `test_ember_deployed`, `test_missing_glow_atomic`, `test_modified_scene_survives_uninstall` to isolated source install fixtures:
  ```python
  self.assertEqual((state / rel).read_bytes(), (ROOT / rel).read_bytes())
  self.assertNotEqual(incomplete.returncode, 0)
  self.assertFalse(deployment.exists())  # fresh profile
  self.assertEqual(modified.read_bytes(), user_bytes)
  self.assertTrue(unrelated.exists())
  ```
- [ ] RED: `python3 -m unittest discover -s tests -p test_qml_resources.py -v` → scene absent.
- [ ] Extend `modules`, `qml_sources`, derived destinations/required/transaction manifest and empty-directory cleanup. Mirror manager symlink convention, source entries, checksums and package install destinations; keep prototype tree out of payload.
- [ ] GREEN: rerun Task 2 plus `python3 -m unittest discover -s tests -p test_installer.py`; load from deployed copy outside checkout, verify package staging and manifest ownership → pass.
- [ ] Commit `build: deploy installer Quick resources in native and portable layouts`.

### Task 3: Bind real review data and preserve decisions

**Files:** Modify `confirm.py`, `tests/test_preview_contrast.py`, `tests/test_redesign_robustness.py`, `tests/test_security.py`; create `tests/test_ember_review.py`.

**Interfaces:** Consumes Task 1 host. Produces `review_data(file: Path, kind: str, ref: dict, name: str, description: str, icon: str, details: str) -> dict` and existing `review_window(file, kind, ref, name, description, icon, details) -> EmberDialog`.

- [ ] Add `test_literal_metadata`, `test_review_decisions`, `test_review_load_failure`:
  ```python
  self.assertEqual(data["description"], "<img src='https://invalid.example/x'>" + "文" * 500)
  self.assertIn("containers are not security sandboxes", data["warning"])  # DEB/RPM
  self.assertEqual(data["primaryLabel"], "Add repository")  # flatpakrepo
  self.assertEqual((approved, cancelled, broken_scene, missing_qt), (0, 1, 2, 3))
  ```
- [ ] RED: `python3 -m unittest discover -s tests -p test_ember_review.py -v` → missing mapper.
- [ ] Reuse `display_metadata`, existing bounded enrichment, size, format, strategy, source, destination, architecture, backend and technical facts. Keep full warning strings verbatim and all policy-relevant facts visible before approval. Resolve vetted local/themed icons to PNG data in Python, else deterministic letter tile; never bind package URLs as QML sources. No invented version, publisher, trust or sandbox claims.
- [ ] Set `packageReviewDialog`, title AppInstall, initial Install focus; map `install`, `cancel`, `diagnostics` to accept, reject, existing diagnostics invocation. Preserve `--probe` without Qt, `--question`, `--error`, `--screenshot` and `entry()` mappings; failed capture is an error. Preserve explicit shell fallback on 3 and fail closed on 2.
- [ ] GREEN: rerun Task 3 and `python3 -m unittest discover -s tests -p 'test_*contrast*.py'`. Replace obsolete widget source checks with actual text/contrast and geometry checks for both palettes at 940×620 and 640×480, simulated scale 1/1.25/1.5/2, long RTL/CJK, absent icons, expanded details and warning/footer reachability. Keep other surfaces' checks until migrated.
- [ ] Commit `feat(ui): bind Ember review to passive package metadata and approval`.

### Task 4: Connect container review, progress and shared results

**Files:** Modify `result_ui.py`, `container_ui.py`, `tests/test_failure_dialog_ux.py`, `tests/test_preview_contrast.py`, `tests/test_redesign_robustness.py`; create `tests/test_ember_container.py`.

**Interfaces:** Consumes `EmberDialog.present`, `Job.done/failed/progress/finished`, `failure_context(args, info)`. Produces compatible `Workflow(args, shot=None)`, `SuccessDialog(name, description='', open_action=None, parent=None, icon='')`, `FailureDialog(name, category, explanation='', technical='', logs='', retry=None, parent=None, headline=None, icon='')`, `show_success_blocking` and existing `ProgressPanel` API.

- [ ] Add `test_transaction_gate`, `test_close_during_job`, `test_unverified_record`, `test_batch_codes`:
  ```python
  engine.install.assert_not_called()  # preparation alone
  engine.install.assert_called_once()  # two rapid Install activations
  engine.close.assert_not_called()  # Escape and close while running
  success.assert_not_called()  # empty record or status != installed
  self.assertEqual((cancel_rc, installed_rc, failed_rc, export_failure_rc), (75, 0, 1, 0))
  ```
- [ ] RED: `python3 -m unittest discover -s tests -p test_ember_container.py -v` → missing scene/status gate.
- [ ] Wire results to `open`, `done`, `logs`, `copy`, `retry`, `close`; keep `.details`, validation headline, category and read-only logs. Clear callbacks before single invocation. Offer Retry only for caller-proved safe actions; restart validation through `work`, never retry a mutation automatically. Preserve progress API including stage/bar aliases and real cancel callbacks. Show only reported stages and measured fractions or busy state.
- [ ] Adapt Workflow to the scene. Keep info, repository, removal and launch paths, sandbox and unsupported-feature notices, explicit preparation question, visible full transaction text, separate Install decision, chooser/export, monitored launch and user verification. Dispatch by current state, disable duplicate actions, gate close/reject until jobs finish. Require installed status before success; retain batch 0 after recorded install even if later export fails, report export failure separately. Preserve screenshot and thread cleanup paths.
- [ ] GREEN: rerun Task 4 and `python3 -m unittest discover -s tests -p 'test_*dialog*.py'`; migrate widget-only assertions to scene behavior. Verify no Open without exports, no Retry after mutation, correct batch codes and clean repeated shutdown.
- [ ] Commit `feat(ui): connect Ember results and guarded container transactions`.

### Task 5: Cover non-container desktop dispatch

**Files:** Create `install_ui_flow.py`, `tests/test_ember_dispatch.py`; modify `confirm.py`, `appinstall`, `integration.py`, `PKGBUILD`.

**Interfaces:** Consumes approved `install_one` path, `install_engine.plan(path, preview=False)` and `install_engine.install_file(path, *, confirmer=None, chooser=None, extract=False, install_dir=None, confirm_plan=True) -> dict`, Task 3 mapper and Task 4 results. Produces `install_ui_flow.run_approved(path: Path, kind: str, destination: Path, review: dict, extract: bool, no_open: bool) -> int` via `install_ui_flow.py FILE KIND DEST REVIEW_JSON [--extract] [--nolaunch]`. Helper returns 0 verified, 1 failed, 75 cancelled; shell maps cancellation through `batch_cancelled`.

- [ ] Add `test_declined_extract`, `test_flatpak_identity_required`, `test_remote_readback`, `test_dispatch_once`:
  ```python
  install.assert_not_called()  # declined extraction
  success.assert_not_called()  # unknown ID, absent remote or verification exception
  self.assertEqual(install.call_count, 1)  # including post-install UI failure
  launch.assert_not_called()  # --nolaunch
  ```
- [ ] RED: `python3 -m unittest discover -s tests -p test_ember_dispatch.py -v` → missing approved-flow adapter.
- [ ] Add private `confirm.py FILE KIND DETAILS --review-record` mode for non-container callers. Take the plan before populating review, verify the file digest again before accepting, and emit only `{kind, sha256, backend}` as compact stdout JSON on explicit acceptance. Capture stdout and exit status separately. Reject missing, malformed or mismatched records; use argv without shell evaluation. Keep normal confirmation and probe output unchanged. Test `test_replaced_after_review` with `install.assert_not_called()` at the mutating backend.
- [ ] Route graphical installs after review through the helper; retain `ensure_flatpak` authorization, refusal/extraction question, already-installed checks, custom destination, limited-preview notice, menu refresh, monitored launch, multi-file, script `--yes` and non-Qt fallback semantics. Pass arguments as argv. Keep DEB/RPM in Workflow. Ship helper in both manifests. Never fall back to a second install on helper failure.
- [ ] Run the engine once off the GUI thread. Compare planned kind, hash and backend at the engine confirmer boundary against reviewed evidence, stop and require fresh review on drift. Preserve existing verification; additionally require exact installed Flatpak ID and user remote name/URL readback matching the reviewed source for repo addition. Unknown identity is an actionable “could not verify” outcome, never a green check or automatic retry. Show Open only for a proven launch target; no app-launch copy for repositories. Keep progress busy until actual evidence arrives.
- [ ] GREEN: rerun Task 5 plus `bash -n appinstall` and `python3 -m unittest discover -s tests -p 'test_*engine*.py'` → pass including changed-file rejection and zero-exit ambiguous results.
- [ ] Commit `feat(ui): report verified desktop installation outcomes in Ember Split`.

### Task 6: Integrate URL download and review

**Files:** Modify `url_dialog.py`, `tests/test_url_dialog.py`, `install_ui/EmberSplit.qml`.

**Interfaces:** Consumes `DownloadWorker.progress(dict)`, `downloaded(object)`, `failed(str)`, Task 5 approved flow and Task 4 Workflow. Produces existing `UrlInstallDialog(parent=None)`, `installed = Signal()`, `_review_and_install()`, `_install_file(path, temp_dir=None)` and `main(argv=None)`.

- [ ] Add `test_unknown_total_busy`, `test_failed_review_never_dispatches`, `test_cancel_completion_race`, `test_verified_signal_once`:
  ```python
  self.assertTrue(root.property("indeterminate"))  # percent=None
  dispatch.assert_not_called()  # review 1/2/3, missing module or checksum mismatch
  remove.assert_not_called()  # while worker consumes path
  self.assertFalse(download_dir.exists())  # after cancellation and worker finish
  self.assertEqual(len(installed_events), 1)  # verified completion only
  ```
- [ ] RED: `python3 -m unittest discover -s tests -p test_url_dialog.py -v` → missing busy scene or false completion.
- [ ] Keep URL entry, optional checksum, validation, HTTPS warning, progress statistics and completed-file facts. Render download progress through Ember with actual cancel event. Keep URL review fail-closed including code 3; pass checksum, actual source and path details. Route supported downloads through the same guarded dispatch as local files, with exactly one approval per gate, never a blanket `--yes` for unreviewed kinds. Do not broaden URL format support.
- [ ] Run subprocesses asynchronously, retain file until stopped, use container batch status to distinguish cancellation, and emit `installed` only for verified completion. No duplicate result popup. Preserve page reset, close/reject, `appinstall-url-*` cleanup and screenshot contract.
- [ ] GREEN: rerun Task 6 and `python3 -m unittest discover -s tests -p 'test_url*.py'` → pass for cancel, late completion, failed startup and successful cleanup.
- [ ] Commit `feat(ui): connect URL downloads to verified Ember workflows`.

### Task 7: Qualify all formats and collect owner evidence

**Files:** Modify `tools/capture_v201_dialogs.py`, `docs/V2_0_1_PROGRESS.md`; create `tests/test_ember_matrix.py`, `tools/benchmark_ember.py`, `evidence/v201-ember/` (PNG, index, raw JSON, README). Reuse `tools/benchmark_m0.py`.

**Interfaces:** Consumes Tasks 1–6, `tools/benchmark_m0.py --populated --runs 5 --json FILE`. Produces `python3 tools/capture_v201_dialogs.py evidence/v201-ember` and `python3 tools/benchmark_ember.py --baseline BASE --runs 5 --json evidence/v201-ember/dialogs.json`.

- [ ] Write `test_all_format_routes` and `test_comparable_samples` using independent format rows and real fixture bytes:
  ```python
  self.assertEqual(set(rows), {".AppImage", ".flatpak", ".flatpakref", ".flatpakrepo",
      ".deb", ".rpm", ".pkg.tar.zst", ".pkg.tar.xz", ".tar.gz", ".tar.xz",
      ".tar.bz2", ".tar.zst", ".zip"})
  self.assertEqual(row["detected"], expected_kind)
  self.assertEqual(row["mutations_after_cancel"], 0)
  self.assertEqual(len(samples), 5)  # per revision and comparable scenario
  ```
- [ ] RED: `python3 -m unittest discover -s tests -p test_ember_matrix.py -v` → incomplete format/capture and measurement coverage.
- [ ] Extend fixtures for each row. Exercise review, cancel, guarded dispatch, failed verification and verified result with isolated backend doubles where needed; clearly label simulations. Capture parsed metadata for every review in both themes, plus actual in-flight, verified success, failure and expanded detail frames in both themes. Check nonblank PNGs, no prototype strings, no QML errors, no hidden warnings. Record fixture provenance, binding, scale and renderer.
- [ ] Export `4a2f36fb2f49e6673e552494d0e3adc0ad37a4e3` via `git archive` to disposable `BASE`. Use identical harnesses, interpreter, environment, fixture and alternating runs on exported baseline/candidate copies. Measure process start to first painted dialog (exclude screenshot delay), peak/idle RSS KiB and idle CPU % over equal 10-second intervals. Run M0 for both trees; retain raw samples, medians and deltas. Mark missing equivalent stages N/A; do not substitute manager startup for dialog latency or call bytecode-cold system-cold.
- [ ] GREEN: rerun Task 7, both evidence commands and `python3 -m unittest discover -s tests -v`; run `python3 -m coverage run --branch -m unittest discover -s tests` with subprocess coverage enabled, combine and check ≥80% changed Python coverage. Record skips, failures, regressions, manual visual comparison to A and exact revisions.
- [ ] Commit `test(ui): qualify all Ember formats and record comparative evidence`; push only `v2.0.1-development`.
- [ ] Run the existing non-publishing hosted matrix on that exact candidate: tests, portable, debian, fedora, arm64, release-candidate, stable-readiness, dolphin, wayland, x11, real-filesystem, arch, pyqt6. Verify each run's head SHA and conclusion. Record links and outstanding gaps; rerun after any code fix. Never dispatch release/signing jobs.
- [ ] Commit and push evidence-only `docs: record Ember qualification and pending owner checks`. Present candidate SHA, comparison, screenshots, tests, limitations and physical acceptance checklist. **Stop for final owner acceptance.**
