# Adversarial reliability, security and performance audit — v1.10.0

Branch: `audit/adversarial-reliability-performance`, starting at published tag
`v1.10.0` (`8ac6d15ab6c7088bc14656dcc5760bc1fc7dae12`).

Methods used: full source review by three independent agents (security,
reliability, architecture/uninstall-independence) plus a fourth performance
review; targeted reproduction scripts run only in disposable `/tmp` XDG
profiles; a real Premium UI walk in an isolated profile at 940x680, 800x600
and 1920x1080 in light and dark themes; measured import/startup microbenchmarks.
No live CachyOS application, setting, record or container was modified. No
arbitrary untrusted application was executed.

Severity is assigned to the v1.10.0 code, before the fixes below.

## Confirmed findings and fixes

### CRITICAL — native package removal broke every managed launcher

`diagnostics_core.py`/`launch_monitor.py`: AppImage and containerized DEB/RPM
desktop entries use `Exec=<python> /usr/lib/abood-appinstall/launch_monitor.py
--launch <key> ...` (`launch_monitor.py:213`). The existing detach primitive
was called only by the product's own uninstall flows (`install.sh:862-868`,
`integration.py:124`). Pacman, APT and DNF removal scriptlets did not call it,
so removing the package deleted the helper while user launchers still pointed
at it. Payloads and data survived; launchers did not.

Reproduction: on a disposable profile, `wrap_desktop()` then delete the helper
path; the resulting Exec is a dead absolute path (static reproduction, helper
deletion simulated because live files must not be touched).

Fix: added `tools/detach_native_launchers.sh`, packaged into
`/usr/lib/abood-appinstall/`, and wired `pre_remove()` (`appinstall.install`),
`DEBIAN/postrm` (`tools/build_deb.sh`) and `%preun`
(`packaging/appinstall.spec.in`) to call it before package files disappear. It
runs as each desktop user via `runuser`; no user-owned code runs as root and no
AppInstall copy is left behind. Regression:
`tests/test_adversarial_hardening.py::NativeRemovalSafetyTests`.

### HIGH — detach retry deadlock after an interrupted uninstall

`launch_monitor.py:*restore_launchers*`: with `preserve_records=True` the
rewritten launcher's `desktop_hash` was never persisted. A retry after a failed
package removal classified every already-detached launcher as
`skipped_modified`, the CLI exited non-zero, and both uninstallers refused to
finish.

Reproduced in an isolated profile: first detach restored `/bin/true %U`, second
detach returned `skipped_modified=['Repro']`.

Fix: after a successful restore, update `spec['desktop_hash']` and write the
record back; treat an already-detached Exec as the desired end state instead of
a modification. Regression: `tests/test_monitor.py::test_detach_retry_is_idempotent`.

### HIGH — missing launch registry silently abandoned wrapped launchers

`launch_monitor.py:*registry*` returns `{}` when `launchers.json` is missing;
detach iterated nothing and the package was removed with dead launchers.

Fix: `recover_registry_from_backups()` rebuilds records from
`X-AppInstall-LaunchID` in desktop entries and the private launcher backups,
then detaches normally. Regression:
`tests/test_monitor.py::test_missing_registry_recovers_launchers_from_backups`.

### HIGH — overlapping inventory refresh could crash the QML manager

`manager_qml.py:*Bridge.refresh*` replaced a running `QThread` wrapper with a
new one; PySide6 destroyed the wrapper while the native thread ran, aborting the
process. Stale results could also overwrite newer inventory.

Fix: keep one loader, queue one pending refresh, parent the loader to `Bridge`,
and drain the pending refresh after load/failure. Regression:
`tests/test_manager_qml.py::InventoryLoadTests::test_overlapping_refresh_does_not_replace_running_loader`.

### HIGH — self-update install had no timeout and blocked window close

`manager_qml.py`/`manager.py`: only self-update *checks* started the 150 s
timer; `installUpdate()` started none, while `allowClose()` refused to close
during `install`. A hung helper made the window permanently unclosable.

Fix: start the timer for install too; `_update_timed_out()` handles both
operations, kills the process tree, clears the operation and shows actionable
details. Parity applied to the Widgets manager. Regression:
`tests/test_manager_qml.py::BridgeUpdateTests::test_install_update_has_a_timeout_and_recovers`.

### HIGH — container UI leaked the exclusive registry lock

`container_ui.py:*Workflow*` created `container_backend.Engine()` but never
closed it; the process held `flock` after the dialog finished, blocking later
repository operations and launcher synchronization.

Fix: `_release_engine()` closes the engine on success, failure, reject and
close, and before replacing an engine. Regression (source-level):
`tests/test_adversarial_hardening.py::test_container_workflow_releases_its_lock`.

### MEDIUM-HIGH — uninstall erased the record when the launcher could not be removed

`diagnostics_core.py:*remove_owned_launcher*` silently no-op'd on a hash
mismatch; `uninstall()` still unregistered the app, leaving an orphaned desktop
entry with a stale manifest.

Fix: `remove_owned_launcher()` returns success; the registry record is kept and
a "kept for review" message is returned when the launcher was modified.
Regression: `tests/test_adversarial_hardening.py::test_modified_launcher_keeps_registry_record`.

### MEDIUM — arbitrary directory deletion via crafted AppImage manifest

`diagnostics_core.py:*uninstall*` accepted any `generation` path whose basename
started with `.appinstall-`, while `appinstall`'s own removal verifies
`generation.parent == ~/Applications`. A crafted manifest could steer
`shutil.rmtree()` to any user-writable directory.

Fix: resolve the manifest generation and require its parent to equal
`$APPINSTALL_APPIMAGES` (default `~/Applications`), plus the existing symlink
and prefix checks. Regression:
`tests/test_adversarial_hardening.py::test_foreign_generation_directory_is_not_deleted`.

### MEDIUM — predictable state-file writes followed symlinks

`container_backend.py` used fixed `operation.lock` (`open('w')`), `registry.new`
and `packages/<sha>.<kind>` writes; a same-UID symlink could redirect a write to
an unrelated user file. `appimage_backend.py` also used fixed `.new` names.

Fix: `O_NOFOLLOW` lock open, `tempfile.mkstemp` + atomic replace for registry
and staged manifest/entry, and `O_CREAT|O_EXCL|O_NOFOLLOW` for staged packages.
Regressions: source assertions and the adapted
`tests/test_appimage.py::test_install_coexistence_and_failure`.

### MEDIUM — malformed AppImage desktop Exec quoting

`appimage_backend.py:*quote*` quadrupled backslashes and double-escaped
`"`, `` ` ``, `$`, producing invalid quoted Exec tokens for paths containing
those characters.

Fix: delegate to the tested `launch_monitor.desktop_quote()`. Regression:
`tests/test_adversarial_hardening.py::test_quote_uses_the_shared_desktop_escaper`.

### MEDIUM — failed AppImage install left a themed icon behind

Rollback removed the generation, manifest and entry but not a themed icon
published into the shared hicolor namespace.

Fix: record the `O_EXCL`-created themed icon path and unlink it on rollback.
Regression: source-level coverage plus the existing rollback test updated for
unique temp names.

### LOW — Premium UI menu mnemonic

`manager_ui/main.qml:289`: `Tools & diagnostics` rendered as
`Tools _diagnostics` because Qt menus interpret a single `&` as a mnemonic.
Observed in a real screenshot. Fixed by escaping to `Tools && diagnostics`;
re-screenshot confirms correct text. Regression:
`tests/test_manager_qml.py::test_buttons_route_to_existing_bridge_and_real_settings`.

### LOW — hardcoded `/usr/bin/bash` for shell update helpers

`manager_qml.py:*update_process_command*` would fail to start on non-FHS
systems. Not reproduced (analysis only); left unchanged to avoid altering
update-helper security semantics.

### LOW — manual re-check after a failed self-update install

`checkUpdates()` still early-returns while `_update_tag` is set, so a failed
install can only be retried, not re-checked. Not changed in this pass.

## Performance

Measured on this host (median of three runs unless noted), before optimization:
- `manager_qql` import cumulative: **0.323 s** (0.318–0.328); dominated by
  PySide6/shiboken (~0.10–0.13 s).
- `settings.read()` 1000 calls: **0.0259 s** (~26 µs/call).
- `install_mode.native_installation()` first call: **0.0914–0.1051 s** on the
  UI thread (package-ownership subprocess).

Change: memoize `native_installation()` per process with
`functools.lru_cache(maxsize=1)`. After: first call still ~0.105 s, next 1000
calls **0.000253 s** total (~0.25 µs/call). No other optimization was applied;
the remaining candidates from the performance review are documented in the
review output but were not measured as bottlenecks here, so no speculative
changes were made.

## Uninstall independence results

Verified by static mapping plus isolated detach reproduction in this pass:
Flatpak, native DEB/RPM, icons, data, container payloads and registries do not
depend on AppInstall-owned files at runtime. AppImage and containerized DEB/RPM
launchers do depend on `launch_monitor.py`; the detach primitive restores the
original Exec from records/backups. With the new removal scriptlets, official
uninstall, pacman removal, APT removal/purge and DNF removal now all detach
first. Portable uninstall already detached. No hidden AppInstall copy is
created. Interrupted uninstall retry and missing-registry cases are now covered.

Not executed in this pass: real install/launch/data-creation/uninstall cycles
for every format across all removal methods, VM restart, and reinstall/adopt
checks. Those remain limitations, not passed tests.

## Security, architecture and UI checks

- Independent security review found no command injection, `shell=True`,
  argument injection, TLS/proxy bypass or checksum bypass. The two destructive
  paths above were fixed.
- Architecture gates remain x86_64/aarch64 only; no binfmt/QEMU or
  `--platform` emulation exists in product code. Native ARM64 CI runs on real
  `ubuntu-24.04-arm` hosts (39 checks at v1.10.0).
- Premium UI walk: My apps, Discover, Updates and Menu open with readable type
  and no clipping at 940x680, 800x600 and 1920x1080 in both themes. Discover
  showed "Searching Flathub…" in the isolated profile (catalog prerequisites
  absent), not a verified catalog failure. A suspected dark-theme status-bar
  contrast issue was not reproducible when re-probed; left unchanged.

## CI and tests

- Regression tests added: 8 new tests across `test_adversarial_hardening.py`,
  `test_monitor.py`, `test_manager_qml.py`, `test_install_mode.py` and the
  updated AppImage test, plus the QML mnemonic assertion.
- Full suite: **828 tests, OK (1 skipped)** on the final working tree.
- All GitHub checks must be green before this branch is marked ready; results
  are recorded in the draft PR.

## Priority 1 — real removal proofs in disposable containers

All three native formats were tested with rootless Podman using the branch
candidate package and a real third-party application, without touching the live
desktop:

- Debian 13: built the candidate `.deb`, installed it with
  `dpkg --force-depends -i`, wrapped a launcher for `/usr/bin/hello` as a test
  user, ran `apt-get purge abood-appinstall`, and confirmed `prerm` restored
  `Exec=/usr/bin/hello` and `/usr/bin/hello` still ran after
  `/usr/lib/abood-appinstall/launch_monitor.py` was gone.
- Fedora 44: built the candidate `.noarch.rpm`, installed with `rpm -i
  --nodeps`, wrapped `/usr/bin/hello`, ran `dnf -y remove abood-appinstall`,
  and confirmed `%preun` restored the launcher and the app still ran.
- Arch: built the candidate `any` package with `makepkg --nodeps`, installed
  with `pacman -U`, wrapped `/usr/bin/bc`, ran `pacman -R --noconfirm`, and
  confirmed `pre_remove()` restored the launcher and `echo 1+1 | bc` still
  worked.

Not executed: `pacman -Rs` dependency-cleanup behavior, portable uninstaller
with a full real application set, FUSE/extracted AppImage relaunch after
removal, legacy wrapped Flatpak relaunch, adopted/URL/Discover installs,
multi-user and interrupted-removal scenarios. These remain limitations.

## Priority 3 — remaining concerns resolved

- Extracted AppImages: `restore_launchers()` now restores
  `APPIMAGELAUNCHER_DISABLE`, `APPDIR`, `APPIMAGE` and `Path` from the recorded
  manifest; regression in `tests/test_monitor.py`.
- Manual re-check after a failed self-update install is now allowed in both
  managers; regression in `tests/test_manager_qml.py`.
- `diagnostics_core.uninstall()` now keeps the record when a managed DEB/RPM
  desktop launcher was modified.
- Discover loading was exercised by the existing catalog jobs and the native
  ARM64 repository-metadata job; no new failure found.

## Priority 4 — performance stress

Synthetic libraries of 10, 50, 100, 500 and 1000 records, median of three
runs, identical isolated profiles, published v1.10.0 source vs candidate:

| Records | load baseline / candidate (s) | search baseline / candidate (s) | role scan baseline / candidate (s) |
|---:|---:|---:|---:|
| 10 | 0.0000 / 0.0000 | 0.0000 / 0.0000 | 0.0008 / 0.0007 |
| 50 | 0.0000 / 0.0001 | 0.0000 / 0.0001 | 0.0038 / 0.0040 |
| 100 | 0.0002 / 0.0001 | 0.0001 / 0.0001 | 0.0080 / 0.0072 |
| 500 | 0.0002 / 0.0003 | 0.0003 / 0.0002 | 0.0076 / 0.0073 |
| 1000 | 0.0005 / 0.0004 | 0.0004 / 0.0004 | 0.0081 / 0.0073 |

Cold/warm QML load across five open/close cycles: median **0.116 s baseline**
vs **0.1156 s candidate**, worst case 0.4609 s vs 0.3337 s (noisy); peak RSS
176,472 kB vs 177,104 kB. `install_mode.native_installation()` memoization
remains the only measured improvement (1000 cached calls 0.000253 s total).

No genuine 1/2/4 GiB AppImage was available; `/tmp` has 3.7 GiB free, so a 4
GiB test was not possible and synthetic padding would not be a real AppImage.
Not executed: idle CPU over a long session, HiDPI scaling, GNOME session.

## Independent re-review and bypass attempts

A second reviewer attempted to defeat each new protection on disposable
profiles. Results against the first fix set, and the corrective follow-up:

- **BYPASSED (critical)** — `tools/detach_native_launchers.sh` and
  `appinstall.install` read `home` from passwd field 5 (GECOS) instead of field
  6, so no desktop user was processed. Corrected to
  `read -r user _ _ _ _ home _` in both files. Debian `postrm` also runs after
  package files are removed; the hook is now `prerm`.
- **BYPASSED** — registry recovery required a matching private backup; a lost
  backup left a wrapped launcher. Recovery now falls back to
  `X-AppInstall-Exec` recorded in the AppImage desktop entry.
- **BYPASSED** — `container_backend.py` preview icon `write_bytes()` followed
  symlinks. Now written with `O_CREAT|O_EXCL|O_NOFOLLOW`.
- **BYPASSED (regression)** — `container_ui.verify_launch()` ran after the
  engine was released and crashed on `None`. It now reacquires an engine and
  closes it after saving.
- **HELD** — generation path validation, QML refresh guard, install timeout,
  lock release on success/failure/close, and modified-launcher uninstall all
  withstood the attempted bypasses.
- **Not independently bypassed** — deb/rpm `diagnostics_core.uninstall()`
  delegates to `engine.uninstall()` and has no modified-launcher check;
  TOCTOU on the generation path was not tested.

Corrective commit: `3efac8f` plus the follow-up hardening on this branch.

## Launcher independence by design

Newly generated managed launchers now use a standalone per-app shell script in
the user-owned `$XDG_DATA_HOME/appinstall/launchers/` directory. It invokes
AppInstall's `launch_monitor.py` when that file exists (preserving launch
monitoring, history and repair), and otherwise executes the originally recorded
command directly. No AppInstall program files are copied into the app, and no
package-removal hook is required for normal launching to keep working. Desktop
entries keep `Path=`/`Env=` metadata for extracted AppImages.

Real survival evidence (disposable profiles/containers, no live host changes):

- a genuine 1.1 GiB AppImage generated by `appimagetool` installed through
  `appimage_backend.install()` in **5.2 s** and launched from its standalone
  launcher after the monitor path was replaced with a nonexistent path
  (`LARGE_APPIMAGE_OK`);
- a real Flatpak installed into an isolated user Flatpak directory launched
  (`gnome-calculator 51.1`) with the monitor path removed;
- a real `hello` DEB in a disposable Debian container and a real `hello` RPM
  in a disposable Fedora 44 container each launched from their standalone
  launchers after `/usr/lib/abood-appinstall/launch_monitor.py` was deleted;
- a genuine extracted AppImage installed with `fallback=True` launched after
  both the monitor and `appimage_backend.py` paths were made nonexistent, with
  `APPDIR`/`APPIMAGE` exported by the standalone script;
- native DEB/RPM/Arch package removals had already been proven to detach via
  `prerm`/`%preun`/`pre_remove()`.

Standalone launcher overhead measured over 10 runs: median **0.0191 s** vs
0.0007 s for a direct command (Python interpreter startup); no UI-level
regression observed.

## Final independent re-review (3313d94)

All seven areas were re-reviewed with executed probes in disposable profiles:
passwd-field/home selection (HELD: correct users, parent XDG overridden,
symlinks skipped), `prerm` ordering and syntax (HELD), recovery and manifest
metadata injection (HELD; no shell, field codes rejected), deb/rpm modified
launcher guard (HELD; no false block), manual re-check (HELD; no loop), icon
`O_NOFOLLOW` (HELD), and `lru_cache` staleness (HELD in practice; only caller
is a one-time Bridge construction, all other callers are fresh processes).

The review found one new HIGH regression: `container_backend.inspect_package()`
used `O_EXCL` for the SHA-named preview icon without an existence check, so
re-opening the same DEB/RPM crashed with `FileExistsError`. Fixed by reusing an
existing regular cached icon and refusing symlinked cache paths; regression:
`tests/test_containers.py::test_deb_icon_cache_reuses_cached_preview`.

## Final review of the standalone launcher design

The reviewer attempted injection through desktop Exec fields, symlink races in
`$XDG_DATA_HOME/appinstall/launchers/`, missing registries, repeated wrap and
restore, and multi-user paths. Injection, script permissions, symlink overwrite
of the `.sh`, monitor invocation and restore idempotency held. Four functional
gaps were found and corrected:

- the fallback used the original desktop Exec instead of the recorded
  `command_override`, so AppImage installs still called AppInstall's own
  `appimage_backend.py --run`; it now uses the override (a real AppImage path);
- a missing `launchers.json` still invoked the monitor and failed; the script
  now requires the registry to contain the key before invoking the monitor;
- Desktop Action Exec lines still pointed only at the monitor; each action now
  gets its own standalone fallback script;
- a pre-existing `launchers/` directory was not hardened and symlinks were
  followed; the directory is now rejected if it is a symlink and chmod'ed to
  0700; re-wrapping regenerates a deleted script.

Also corrected `desktop_quote()` double-escaping backslashes, which made a
path containing `"` unparseable. Regression tests cover all of the above,
including a real recorded override executed after the monitor path is removed.

## v1.10.1 release-readiness additions

Migration from v1.10.0: `migrate_standalone_launchers()` rewrites only
monitored launchers whose bytes still match the recorded hash, regenerates
missing launcher scripts, and reports customized entries as skipped. It is
called from `synchronize()`, the CLI manager launch and native package
`post_upgrade()` (as each desktop user). Regression test:
`tests/test_monitor.py::test_legacy_monitored_launcher_migrates_and_customized_is_skipped`.

Additional real evidence:

- a genuine extracted AppImage installed through `appimage_backend.install(...,
  fallback=True)` launched from its standalone script after both
  `launch_monitor.py` and `appimage_backend.py` paths were replaced with
  nonexistent paths; the script exports `APPIMAGELAUNCHER_DISABLE`, `APPDIR`
  and `APPIMAGE` and changes to the extracted directory;
- a real Flatpak and a 1.1 GiB FUSE AppImage had already launched without
  AppInstall program files; a real DEB app did so in a disposable container;
- failed monitored launches create exactly one attempt record and are not
  retried automatically;
- standalone scripts use only `python3` and shell builtins, with no AppInstall
  Python module or Qt import.

Version is prepared as v1.10.1 release candidate. README, INSTALL, UPGRADE,
CHANGELOG and RELEASE_NOTES describe standalone launchers, migration and the
remaining third-party runtime dependencies (Python 3, and Flatpak,
Podman/Distrobox or FUSE 2 where applicable). Qt/PySide6 is required only for
AppInstall's manager UI.

## Final v1.10.1 release-readiness review

An independent reviewer checked migration, launcher environment, permissions,
removal hooks, recovery metadata, double-launch, privilege boundaries and test
isolation. All eight areas held, including a disposable Debian container
confirming `prerm` detaches on remove/purge but not upgrade, root-drop in
scriptlets, and a 284-entry snapshot proving the live user profile was
unchanged by the test suite.

Three MEDIUM integrity gaps were found and fixed:

- a malformed desktop entry aborted migration for all remaining apps; migration
  now skips bad entries individually;
- after registry loss, recovery could overwrite user customizations during
  migration; migration now compares Name/Icon/Comment/Categories/TryExec and
  StartupWMClass against the recorded original and skips customized entries;
- a non-dict manifest raised `AttributeError`; the handler now also catches
  `AttributeError` and `TypeError`.

Regression tests cover all three.

## Remaining risks and limitations

- No physical ARM64 desktop; ARM64 evidence is native GitHub runners and
  containers.
- A genuine 1.1 GiB AppImage was generated and installed, but 2 GiB and 4 GiB
  AppImages were not tested; no fuzz/property-based suite in this pass.
- Real container proofs covered native DEB/RPM removal, a real Flatpak and a
  FUSE AppImage. Extracted-AppImage relaunch, adopted/URL/Discover installs,
  multi-user and interrupted removal were not executed end to end.
- HiDPI scaling and a GNOME desktop session were unavailable; UI tests used
  KDE/offscreen at 800x600, 940x680 and 1920x1080.
- No real package-manager removal of the live installation (explicitly
  forbidden); removal scriptlets were validated by source assertions and
  isolated detach runs only.
- Extracted AppImage environment restoration is implemented and unit-tested,
  but a real extracted AppImage with an `AppRun` depending on those variables
  was not launched end to end.
- Legacy wrapped Flatpak launchers that were never migrated remain a low-risk
  theoretical case; the standalone fallback covers their command path.
- Hardcoded bash and the catalog's repeated `podman container exists` call
  remain known, unmeasured issues.
