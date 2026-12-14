# Owner desktop acceptance — short checklist

Candidate: v1.10.4 at the approved commit. One operation at a time.
Record PASS, FAIL or NOT TESTED for each line. Nothing below modifies your
production installation, containers, MIME defaults or trust state.

Do **not** run Step 4b (legacy migration copy) or the old Step 6 (production
desktop-entry replacement) from earlier drafts. This checklist replaces them.

## Before you start

- [ ] Confirm the candidate commit and archive SHA-256 (Step 3 of
      M4_OWNER_ACCEPTANCE.md). Approval given: ______

## Isolated profile (disk-backed)

- [ ] Create a fresh `mktemp -d "$HOME/.cache/appinstall-m4.XXXXXX"` work dir.
- [ ] Install the candidate only into an isolated `HOME` under it.
- [ ] `--version` prints `appinstall 1.10.4`; native v1.10.3 still runs.

## Fixtures (downloaded CI artifacts, nothing built locally)

- [ ] AppImage: install → check name/icon/destination → launcher runs → uninstall.
- [ ] DEB: install in the isolated profile only if `require_space` passes (≥3 GiB free).
- [ ] RPM: same disk rule.
- [ ] Flatpak: only the genuine bundle; skip if the 24.08 runtime is absent.

## Desktop surfaces (candidate entry, temporary)

- [ ] Dolphin: Open With → AppInstall opens the preview.
- [ ] KRunner: AppInstall launches.
- [ ] Taskbar: window groups under one entry.
- [ ] Application menu: entry launches the manager.
- [ ] Restore your original desktop entry and MIME defaults from the backup.

## Measurements

- [ ] Interactive startup time (stopwatch): ______ s
- [ ] Idle RSS after 10 s: ______ MiB at ______ % CPU
- [ ] Temperature during tests: max ______
- [ ] Free disk before/after: ______ / ______

## Session tests (you personally)

- [ ] Breeze Light  [ ] Breeze Dark
- [ ] Scaling 100 % [ ] 125 % [ ] 150 % [ ] 200 %
- [ ] Logout/login  [ ] Reboot  [ ] Suspend/resume

## Afterwards

- [ ] Remove only the temporary candidate profile (with approval).
- [ ] Native v1.10.3 verified intact: `--version` and `--list`.
- [ ] Return this checklist with every line marked.

Destructive and rollback tests are already covered in disposable hosted CI;
do not repeat them on this device.
