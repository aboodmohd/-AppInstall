# v1.10.2 incomplete installation recovery audit

## Observed live evidence

Two live failures were reported while installing the genuine OpenCode RPM:

1. first attempt: `[Errno 2] No such file or directory:
   '/home/abood/.local/share/applications/net.ffkkinos.Wildcard.desktop'`;
2. retry through Dolphin: `An unrelated or modified launcher already exists:
   /home/abood/.local/share/applications/fedora-apps-ai.opencode.desktop.desktop`.

Live read-only inspection showed:

- `rpm -q opencode` inside the `fedora-apps` Distrobox container reports
  `opencode-2.4.3-1.x86_64` — the package **was** installed;
- container registry key `rpm:opencode` had `status: needs-repair`,
  `exports: []` and `icons: []`;
- `fedora-apps-ai.opencode.desktop.desktop` existed in the user applications
  directory but was absent from the registry (untracked);
- `net.ffkkinos.Wildcard.desktop` was a **broken symlink** to a Flatpak export.

## Exact root cause

`container_backend.Engine._export()` built its baseline of existing desktop
entries with `p.is_file()`, which is false for a broken symlink, but then
scanned `apps.glob('*.desktop')` again for changed entries without that
predicate. The broken Wildcard symlink was therefore treated as a newly created
export, and `launch_monitor.desktop_values(path.read_text())` raised
`FileNotFoundError` — the first error. The failure happened after
`distrobox-export` had already written the OpenCode launcher but before the
registry recorded its hash, so `export()` only marked the record `needs-repair`
and kept `exports: []`. On retry, `_export()` saw the predicted launcher with no
recorded hash and refused it as "unrelated or modified" — the second error.

Both errors are one incomplete export transaction, not two independent bugs.

## Reproductions

Both failures were reproduced with disposable XDG profiles and mocked
`distrobox-export`:

- broken-symlink scenario raised the exact `FileNotFoundError`;
- an interrupted export produced a launcher, marked `needs-repair` with no
  exports, and the retry raised the exact "unrelated or modified launcher"
  message.

## Fixes

- Use one `managed()` predicate (`is_file() and not is_symlink()`) for both the
  baseline and changed-entry scans; guard per-file reads with `OSError`.
- Keep a verified AppInstall-generated launcher after an interrupted export and
  record its hash (and any newly created icons) as owned; delete unverified
  partial files.
- Adopt an existing verified generated launcher on retry instead of refusing
  it; genuinely unrelated or hash-modified launchers are still refused and
  never overwritten.
- Skip package installation when the exact package version is already reported
  by `rpm -q`/`dpkg-query` inside the container; only re-export is performed.
- Scan the icon directory once instead of twice.

## Measured performance

Baseline `Engine.export()` with 3000 cached icons and 300 desktop entries,
median of three runs: **0.1233 s**. After the single-scan change:
**0.1054 s** (~14% faster). The dominant cost of the original live first
attempt was the package-manager transaction itself, not launcher export.

## Independent review corrections

An independent adversarial review of the first fix found three HIGH defects,
all reproduced and corrected:

- forged launchers containing the strings `distrobox-enter` and the container
  name in a comment or a shell pipeline were adopted as owned; verification now
  parses `Exec`, requires `distrobox-enter -n <container>` as the exact command,
  and rejects shell metacharacters;
- recovery laundered a tampered hash by replacing recorded exports with the
  current file hash; recovery now only adopts untracked launchers or ones whose
  hash still matches the record;
- an interrupted export before the icon baseline was set claimed every
  pre-existing icon, and uninstall then deleted unrelated icons — real data
  loss. The baseline is now captured at the start of export, and icons are
  claimed only when a verified launcher was recovered;
- a fresh install aborted because `rpm -q` exits non-zero when the package is
  absent and `command()` raised `RuntimeError`; `_installed_version()` now
  catches it and validates the single-line version output.

The full suite briefly segfaulted in shiboken during interpreter shutdown:
`QmlManagerBase` left bridge wrappers to garbage collection after the test
application had finished. The teardown now deletes the bridge and anchor while
the `QApplication` is still alive; 852 tests then pass without disabling GC.

## User-confirmed manual acceptance (v1.10.2 final candidate)

The user reported passing all six manual OpenCode acceptance tests on their
live CachyOS desktop: the original RPM installed through Dolphin without
either previous error, OpenCode launched from the KDE application menu, and
its AppInstall entry was correct.

## Earlier host checks and mocked recovery

With snapshot 183/186 and a verified backup, the live host was upgraded to the
checksum-verified v1.10.2 candidate (`pacman -Qkk`: 96 files, 0 altered). The
existing OpenCode package was confirmed installed in `fedora-apps`
(`opencode-2.4.3-1.x86_64`) before any change. The recovery exercise used the
shipped backend on the host filesystem with mocked `Engine.enter` responses:

- status changed `needs-repair` → `installed`, exports `[]` → 1;
- the mock recorded no `dnf`/reinstall command when it reported the exact
  installed version;
- the recovered launcher points to a standalone script whose fallback is
  `/usr/bin/distrobox-enter -n fedora-apps -- /opt/OpenCode/ai.opencode`;
- opening that desktop launcher produced a running monitored launch
  (`running_unverified`, no error);
- opening the original 218 MB RPM through the desktop handler reached the
  package-review screen with correct metadata and no error; the retry path
  left the registry `installed` with one export. A headless harness did not
  drive the final GUI transaction button to completion, so the full dialog
  flow is not claimed as verified end to end.

Broken Flatpak symlinks did not interrupt the live recovery; nine MIME
defaults, all application records, Flatpaks and containers remained intact.
Premium UI pages and Check for Updates worked, with credential redaction on
forced failure.

## Measured DNF stages (disposable Fedora 44 container)

| Stage | Time |
|---|---:|
| metadata refresh (`dnf makecache`) | 14.4 s |
| transaction preview (`dnf --assumeno install hello`) | 3.4 s |
| package install (`hello`) | 2.8 s |
| installed version check (`rpm -q`) | 0.014 s |
| container start (`podman start`) | 0.078 s |
| container query (`podman exec rpm -q`) | 0.34 s |

These are individual measurements, not an OpenCode before/after comparison.
Preview includes dependency resolution; there is no separate measured
resolution time or verified cold-start time. The matching-version retry
skips a package-manager transaction, but no end-to-end speedup was measured.

## Open ownership review

When no installed-file list is available, `_verified_generated()` still
accepts an absolute executable path based on command shape. Even with that
list, membership does not verify the package desktop entry's original
command and arguments. Recovery also uses icon-name matching, which does not
by itself prove ownership. Manual OpenCode acceptance does not close these
review findings.

## Regression tests

`tests/test_containers.py` now covers: broken symlink export, partial-export
recovery with idempotent retry, adoption of a verified orphan launcher,
continued refusal of unrelated launchers, and skipping reinstall when the
package is already present.
