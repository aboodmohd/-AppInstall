# Removing AppInstall and AppInstall-managed applications

This note is the normative contract for what each removal path deletes, what
it preserves, and what to do when removal cannot proceed safely. It is
deliberately not a “delete everything” escape hatch.

## Removing AppInstall itself

**Portable / source installs** — run `~/.local/bin/abood-appinstall-uninstall`.

**Package installs** — use the system package manager (`pacman -R`, `apt remove`, or
`dnf remove`). Do not run the source uninstaller against a package-managed
copy as a substitute for package removal.

In every case AppInstall:

- stops AppInstall integration and removes only the manager files it can
  authenticate (hash-verified against the deployment manifest);
- restores previous MIME defaults AppInstall still owns;
- removes AppInstall-specific service menus and desktop entries it created;
- keeps installed applications, their runtime assets, application data,
  containers, settings, launch logs and launcher backups;
- reports exactly which files it could not verify or remove, and exits non-zero
  in that case so nothing is silently half-uninstalled.

A file is deleted only when both its identity as an AppInstall-owned file and
its integrity are proven. Modified, legacy or otherwise unverified files are
**preserved and reported**, never deleted.

## Removing an individual application

Use `appinstall --remove <name>` (or the application’s own uninstaller). This
removes that application’s AppInstall registration and, where supported, its
runtime assets. It does not affect other applications or the AppInstall
manager.

## What is always preserved

- Installed applications themselves and their runtime assets (extracted
  AppImage directories, application icons, container volumes).
- Per-application data outside AppInstall’s own state tree.
- Application records, containers, settings, launch logs, launcher backups.
- Desktop entries AppInstall did not create or that were modified after
  installation.

## Interrupted or blocked operations

- A source transaction interrupted mid-publication is left in a verifiable
  state; recovery quarantines the corrupt journal instead of guessing. Backups
  and partially published files are preserved.
- The quarantine directory and adjacent `.appinstall-backup-*` and
  `.appinstall-stage-*` files must be preserved until the deployment is
  verified and repaired by someone qualified to do so.
- Do not delete or rewrite `.source-update/journal.json`, its quarantine
  directory, or AppInstall lock files to force a retry. Lock files are stable
  coordination rendezvous points and are never removed by uninstall.

## Unsupported operations

- No supported command erases application data, containers, or other
  applications as a side effect of removing AppInstall.
- Using `/usr/lib/appinstall*`, `~/.local/share/appinstall`, or a container root
  as a shortcut to “erase everything” bypasses verification and is not
  supported.
- `/usr/share` or `~/.local/share/appinstall` should not be removed manually; the
  supported paths are the ones documented above.

## If uninstall reports it kept files

Read the reported list. For each file, either verify it against the installed
AppInstall source (checksum/manifest) or leave it in place and contact support.
Do not remove files merely because they have an AppInstall-like name.
