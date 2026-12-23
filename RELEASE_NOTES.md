# AppInstall v2.0.2 — Update recovery and reliable manager shutdown

**Update recovery.** If a recorded trust floor is behind the installed
version, `install.sh --reanchor-trust` (native) or
`portable_update.py --reanchor-trust TAG` (portable) can verify the official
signed release against the installed files without reinstalling. Recovery
rejects older sequences and conflicting manifests. Doctor also flags
unfinished upgrades for review.

**Installation.** CLI installs require confirmation. Native DEB and RPM
checks use the installed version to reject downgrades. An identical AppImage
no longer silently creates another shortcut. Package inspection streams
archive contents with size limits, and stalled container commands time out.

**Manager.** Diagnostics and uninstall work run outside the UI thread.
Closing the manager interrupts in-flight repository commands and keeps any
worker that misses the shutdown deadline alive until it finishes.

### Verification

Before the version bump, [PR #106](https://github.com/aboodmohd/-AppInstall/pull/106)
passed 45 checks and both manual workflows at `b0794a7`. The local suite
passed 1,463 tests with two skips. Combined statement and branch coverage
was 77% overall and 86% for `integration.py`. Virtual KWin and X11 smoke
tests do not establish full physical Plasma desktop acceptance.

### Packages

- Arch Linux / CachyOS: `abood-appinstall-2.0.2-1-any.pkg.tar.zst`
- Debian / Ubuntu / Linux Mint: `abood-appinstall_2.0.2-1_all.deb`
- Fedora 44: `abood-appinstall-2.0.2-1.noarch.rpm`
- Portable: `appinstall-2.0.2-portable.tar.gz`

Release label upon publication: AppInstall v2.0.2 (published stable release).
Check [GitHub Releases](https://github.com/aboodmohd/-AppInstall/releases/latest)
for the latest signed downloads.

## Previous release notes

# AppInstall v2.0.1 — Ember Split Install Experience & Hardening (published stable release)

AppInstall v2.0.1 is the current published stable release. It rebuilds the
installation experience around the approved Ember Split design: every native
stage — review and approval, progress, success and failure — is hosted in a
Qt Quick dialog, and no success is ever reported before the installed version
is verified. It adds duplicate-installation detection with a safe migration,
hardened desktop-shortcut management whose shortcuts are removed again on
uninstall, and a faster, leak-free Ember artwork path. The approved design is
preserved exactly; all package formats and security safeguards are unchanged.

- Ember Split install flow in native Qt Quick dialogs: literal package
  metadata and approval are presented before anything is installed, container
  stages are guarded, and results report the verified installed version.
- URL downloads run through the same verified Ember workflow, including
  approval, replacement and cleanup handling; all thirteen format routes are
  qualified with paired benchmark samples.
- Duplicate-installation detection with a doctor check and safe migration of
  existing records.
- Desktop shortcuts are created through the XDG desktop directory with
  ownership safety, atomic writes and complete Exec escaping; uninstalling an
  application removes its managed shortcut.
- Ember artwork is delivered as a cached image: first paint improves by
  42–66 ms per dialog and idle/peak memory drops by roughly 9.5 MiB on the
  static dialogs; unique artwork keys stop cross-dialog pixel leaks.

## Release assets

- Arch Linux / CachyOS: `abood-appinstall-2.0.1-1-any.pkg.tar.zst`
- Debian / Ubuntu: `abood-appinstall_2.0.1-1_all.deb`
- Fedora 44: `abood-appinstall-2.0.1-1.noarch.rpm`
- Portable: `appinstall-2.0.1-portable.tar.gz`
- `appinstall-release.json`, `appinstall-release.json.asc` and `SHA256SUMS`
  verify the four artifacts

---

# Historical: AppInstall v2.0.0 — Unified Engine, Recovery & Diagnostics (published stable release)

AppInstall v2.0.0 is the previous published stable release. (Candidate
status and qualification evidence: `docs/V2_RELEASE_CANDIDATE.md`.) It adds the unified content-detected
installation engine (including Arch packages and portable archives),
canonical application identity with validated icons, transactional
recovery, `appinstall doctor`/`repair` diagnostics, resumable downloads
and managed updates — on the unchanged signed-release trust foundation
(pinned production key, monotonic anti-replay sequence, launch independence).

Install the v2.0.0 release artifacts (`appinstall-2.0.0-portable.tar.gz`
and the native Arch/DEB/RPM packages) from the owner-verified
v2.0.0 publication.

---

# Historical: AppInstall v1.10.4 — Signed Releases & Trust Recovery (published stable release)

AppInstall v1.10.4 is the previous published stable release. This release makes
AppInstall's own installs and updates authenticate a signed release manifest
before anything is installed, and makes interrupted trust recording recoverable
without ever weakening the anti-replay floor.

- The production release public key is pinned in every verifier. Its primary
  fingerprint is `CD608392ABEF4574601F4F49C0DB2D1FC75C80DE` (Ed25519 signing
  subkey expires 2028-12-08); confirm it independently before trusting a
  download.
- Stable releases now publish `appinstall-release.json`, a detached GPG
  signature and `SHA256SUMS`. The installer and updater verify the signature
  over the exact manifest bytes with an isolated, pinned keyring before parsing
  it, then check every artifact's name, size and SHA-256.
- The highest trusted release sequence is recorded in a private trust-state
  file and is never lowered. A marker records that the signed-update policy was
  adopted, so a missing floor is reported as recovery required instead of being
  silently reset to zero.
- Unsigned-era installations (v1.10.3 and older) migrate through an explicit,
  unauthenticated zero floor backed by validated legacy evidence. Signed-era
  installations with missing trust state refuse automatic bootstrap.
- Fresh portable installations verify the signed manifest, signature, archive
  size, SHA-256 and release identity first, then record their verified sequence
  only after the source transaction commits.
- Interrupted native and portable updates retain local signed evidence.
  Recovery re-verifies it and refuses if installed files do not match; the
  previous floor still blocks older releases. The installer reports
  `APPINSTALL_UPDATE_ERROR=recovery-required` with exit code 6, and the desktop
  manager shows a recovery action instead of a retry.
- Signing-key rotation requires a transition manifest signed by both the
  current key and `next_key`. The verified replacement key is stored in trust
  state and the original signing authority is retired afterwards.
- Release builds are attested with GitHub artifact attestations; verification
  pins the repository, workflow, source ref and source digest. A manual
  owner-only publication gate verifies the signed tag's owner key, the exact
  build run, every artifact against the authenticated manifest and the
  attestations before anything is published.
- User-facing trust documentation is in `docs/TRUST.md`; owner key handling is
  in `docs/OWNER_KEY_SETUP.md`.

## Release assets

- Arch Linux / CachyOS: `abood-appinstall-1.10.4-1-any.pkg.tar.zst`
- Debian / Ubuntu: `abood-appinstall_1.10.4-1_all.deb`
- Fedora 44: `abood-appinstall-1.10.4-1.noarch.rpm`
- Portable: `appinstall-1.10.4-portable.tar.gz`
- `appinstall-release.json`, `appinstall-release.json.asc` and `SHA256SUMS`
  verify the four artifacts

## Previous release notes

# AppInstall v1.10.3 — Lifecycle Reliability & Cleanup (published stable release)

AppInstall v1.10.3 is the latest published stable release. This release makes
installed applications independent of the AppInstall manager lifecycle: verified
launchers survive manager removal, uninstall fails closed rather than corrupting
applications, and multi-file source updates are journaled, preflighted and
recoverable.

- Application runtime assets are separated from AppInstall manager files.
  AppImage launchers live with their managed AppImage generation; DEB/RPM export
  launchers live under `$XDG_DATA_HOME/appinstall-apps/launchers`.
- Existing v1.10.2 launchers migrate on the next registration. Only AppInstall
  generated, hash-verified entries are moved; customized desktop entries are
  skipped and never overwritten.
- Source uninstall removes manager-owned executable files verified by a
  deployment manifest, while preserving installed applications, containers,
  registries, settings, launch logs and launcher backups.
- Uninstall during an active container operation returns a clear retry state
  instead of a traceback, and leaves all files untouched until it can proceed
  safely.
- Corrupt source-transaction journals are quarantined, not executed. Recovery
  stops rather than guessing when a journal is unverifiable; backups and
  partially published files are preserved.
- Failed extracted AppImage installs roll back newly created shared icons.
- Malformed AppImage desktop metadata falls back instead of raising raw
  parser exceptions.
- Added verified DEB/RPM launcher migration through the same transactional
  export machinery as normal exports, including migration of the v1.10.1 and
  v1.10.2 launchers.
- Release metadata is gated by CI so a shipped version cannot describe itself as
  an unpublished candidate.
