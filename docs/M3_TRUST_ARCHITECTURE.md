# M3 Trust Architecture

> **Implementation status (2026-12-07, `b581e37`):** M3.1-M3.5 are implemented.
> M3.6 (attestations/publication gates), M3.7 (key rotation), M3.8 (user trust
> docs) and M3.9 (final review) are **not implemented or enforced yet**.
> `next_key` is validated for shape only; it is not stored or required, and a
> dual-signed transition manifest is not yet accepted. `install.sh` carries an
> embedded copy of the verifier policy locked by parity tests, not the same
> function as `release_manifest.py`. No pinned production key exists, so every
> install and update currently refuses until the owner configures one.

Status: architecture only. No production behavior changed, no keys generated.
Baseline: v1.10.3/v1.10.4 development, commit `315b52f`.
Owner: Abood. Releasing authority always remains with the owner.

## 1. Existing trust-path audit (M3-A)

### 1.1 Paths that install or update AppInstall itself

| Path | Entry point | What is downloaded | Authentication today | Version / downgrade handling |
|---|---|---|---|---|
| One-command installer | `install.sh` (`api_get`, `resolve_release`, `verify_checksums`) | Native package + `SHA256SUMS` from `releases/latest` | HTTPS to `api.github.com`/`github.com`, exact asset URL bound to tag, stable-only (no draft/prerelease), one matching manifest line verified with `sha256sum --check --strict` | `version_relation()` compares with pacman `vercmp`, `dpkg --compare-versions` or `rpm.vercmp`; refuses to downgrade an installed newer version |
| Portable self-update | `portable_update.py` (`_fetch`, `parse_release`, `expected_digest`, `apply_update`) | Portable source archive + `SHA256SUMS` | HTTPS, host allowlist and redirect validation, manifest size and archive SHA-256, archive version must match launcher, refuses reinstall/downgrade | Refuses `<=` installed version; re-checks the installation did not change before publishing |
| Desktop update | `manager_qml.py` → `find_update_helper()` → `appinstall-installer`, `portable_update.py` or `install.sh --desktop-check/--desktop-update` | Same as above | Same as above; update tag must still be the latest | Same |
| Native package install | `install.sh` → `pacman -U` / `apt install` / `dnf install` | Local verified package | Checksum plus the system package manager; a local file is not repository-signed | Package metadata version checked before install |
| Native repository upgrade | pacman/apt/dnf | Repository packages | **Distribution** keyrings and repository metadata, not AppInstall | Managed by the distribution |
| Release build | `.github/workflows/release-candidate.yml`, `arm64-native.yml` | Source + artifacts | GitHub Actions identity only | `tools/ci_release_notes_gate.py` checks version consistency |
| Publication | `publish-v1.9.0.yml` (version-locked, manual phrase) | Artifacts from an exact build run | GitHub token, exact target SHA/tree, checksums re-verified, refuses existing tag/release | Explicit owner input |

### 1.2 Third-party application updates (not AppInstall self-update)

`update_engine.py`, `repository_upgrades.py`, `appimage_updates.py`, Flatpak updates, DEB/RPM reinstalls. These manage *installed applications* and already have their own ownership, hash and transaction checks. The M3 trust architecture does not change their trust model, except that the shared manifest verifier must not be reused to weaken them.

### 1.3 Guarantees that already exist

- HTTPS with a fixed host allowlist and exact release-asset URL binding (`install.sh`, `portable_update.py`).
- Stable-release-only selection; drafts and prereleases rejected.
- SHA-256 integrity of the selected asset against `SHA256SUMS`, and version consistency between tag, package filename and installed version.
- Refusal to reinstall or downgrade in the portable updater; native installer refuses to downgrade an installed newer version.
- Recovery-safe publication of source files (`source_transaction.py`) and re-verification of the installation before an update commits.
- Release metadata CI gate prevents a shipped version from describing itself as a candidate.

### 1.4 Remaining trust gaps

1. **No authenticity.** `SHA256SUMS` and the artifacts come from the same origin. Anyone able to modify the GitHub release (or the account/credentials) can replace both. The portable updater says so explicitly: "an integrity check, NOT a maintainer signature".
2. **No signed tags.** Tags are annotated but not cryptographically signed.
3. **No attestations.** No build provenance is available for the artifacts.
4. **No anti-replay floor.** Version comparison uses the currently installed version only; a replayed, older, *validly signed* release could be offered to a fresh installation.
5. **Bootstrap is TOFU** for `curl … | bash`: the script and its pinned values arrive over the same channel as the artifacts.
6. **Local native package installs** (`pacman -U` etc.) are checksum-verified but not signed by AppInstall; repository installs rely on the distribution's trust.
7. **No key rotation/revocation story** exists because there is no key.

## 2. Threat model (M3-B)

Legend: P = prevented, D = detected and refused, M = mitigated/limited, R = residual risk.

| # | Threat | Current | M3 control | Result |
|---|---|---|---|---|
| T1 | Modified artifact | SHA-256 vs same-origin manifest | Manifest signature covers every artifact hash and size | P |
| T2 | Modified `SHA256SUMS` | None beyond TLS | Signature covers the manifest; `SHA256SUMS` must be byte-consistent with it | P |
| T3 | Missing/invalid signature | n/a | Hard refusal before any download/install | D |
| T4 | Incorrect signing key | n/a | `gpgv` with an isolated pinned keyring and explicit fingerprint check | D |
| T5 | Compromised release-upload credentials | Full control of artifacts | Signing key is offline and never in CI; attestations bind artifacts to the reviewed workflow; signature mismatch refuses | D (unless the key is also compromised → R) |
| T6 | Older signed release substituted | Version vs installed only | Monotonic `sequence` + per-user high-water mark; interactive recovery only | M (fresh installs and local floor deletion remain R) |
| T7 | Version/filename substitution | Pattern checks | Manifest binds product, tag, version, channel, exact filenames and source commit; cross-check with `VERSION` and package metadata | P |
| T8 | Cross-format artifact substitution | Family-specific pattern | Each family appears exactly once with its expected name, size and hash; package metadata `name/version/arch` re-checked before install | P |
| T9 | Malicious redirects | Host allowlist + HTTPS-only redirects | Keep; additionally bind manifest/artifact URLs to `github.com/<repo>/releases/download/<tag>/<name>` | P |
| T10 | Truncated/malformed manifest | Size-limited JSON parsing | Bounded download; signature over exact bytes; strict schema parse only after verification; reject unknown fields, absolute paths, `..`, duplicate artifacts | D |
| T11 | Replayed release metadata | None | Signature + sequence floor + tag/commit consistency with the fetched release | M |
| T12 | Key rotation/revocation failure | n/a | Dual-signed transition, `next_key` pinning after verification, offline revocation certificate, documented recovery | M |
| T13 | Interrupted download/update | Staged transactions, no resume | Verify before publish; discard partial files; never resume into the install directory | P (existing) |
| T14 | Owner-authorized downgrade/recovery | Native installer refuses downgrade | Recovery only through the native package manager or an explicit interactive `--recover` with typed confirmation; never in unattended/desktop mode | Accepted |
| T15 | Attestation spoofing | n/a | Verify repository, workflow path, source digest and OIDC issuer; never trust an arbitrary workflow's attestation | D |
| T16 | TOCTOU between verify and install | n/a | Verify the exact file in a private `0700` temp dir and install that path immediately; package managers consume the path | M |
| T17 | Path traversal from manifest fields | n/a | Basename-only allowlist `[A-Za-z0-9._+-]+`, no separators, resolved inside the temp dir | P |
| T18 | Local same-user tampering with trust state | n/a | `0600` state file; a same-user attacker is outside the threat model but can reset the floor | R |

### What signatures and attestations cannot prevent

- A compromised **trusted signing key** (signs a malicious manifest).
- **Malicious approved source code** merged and released legitimately.
- A compromised **owner machine** where keys or approvals live.
- A compromised **GitHub/Sigstore** trust infrastructure for attestation-only claims.
- **Distro repository compromise** for native package upgrades.
- A user who runs an unsigned historic installer obtained from an untrusted mirror.

Signatures provide authenticity, not correctness or safety of the code.

## 3. Signing technology decision (M3-C)

| Criterion | GPG detached signature | Minisign | Sigstore/cosign |
|---|---|---|---|
| Cryptography | OpenPGP (Ed25519/ECDSA/RSA) | Ed25519 only | Keyless (Fulcio) + Rekor |
| Key custody | Offline master + signing subkey, smartcard possible | Single small secret key | No long-lived key (OIDC) |
| Offline verification | `gpgv` with pinned keyring | `minisign -Vm` | Needs trust root bundle; online for freshness |
| Signed Git tags | **Native** | Not supported by git | Not supported by git |
| Rotation/revocation | Subkeys + revocation certificates, mature | Replace key, manual | Fulcio identities/short-lived certs |
| Availability (Arch/Debian/Fedora) | `gnupg`/`gpgv` common | `minisign` packaged but not default | `cosign` not default |
| Dependencies | gnupg | minisign | cosign + Sigstore infra |
| Maintainability | Mature, conventional | Very simple | Complex trust roots |
| x64/ARM64 | Yes | Yes | Yes |

**Recommendation: GPG detached signature over the release manifest, with a pinned minimal keyring, plus Sigstore-backed GitHub artifact attestations for provenance and SSH/GPG-signed Git tags.**

Rationale: GPG is the only one of the three that also signs Git tags with the same owner identity, supports subkey rotation and revocation, and verifies fully offline on every supported distribution. Minisign is simpler but cannot sign tags and adds a less universal dependency. Sigstore is excellent for CI provenance but its keyless trust depends on online infrastructure and is unsuitable as the sole offline trust anchor for installed applications. The attestation layer is complementary, not a second trust anchor.

## 4. Release manifest schema

Files published per release: `appinstall-release.json` (exact bytes signed), `appinstall-release.json.asc` (detached armored signature), `SHA256SUMS` (compatibility), and the four artifacts.

```json
{
  "schema": 1,
  "product": "abood-appinstall",
  "repository": "https://github.com/aboodmohd/-AppInstall",
  "release": "1.10.4",
  "tag": "v1.10.4",
  "channel": "stable",
  "sequence": 24,
  "published_at": "2026-12-07T00:00:00Z",
  "source_commit": "<40 lowercase hex>",
  "next_key": null,
  "artifacts": [
    {"family": "arch",     "name": "abood-appinstall-1.10.4-1-any.pkg.tar.zst", "size": 0, "sha256": "<64 hex>"},
    {"family": "debian",   "name": "abood-appinstall_1.10.4-1_all.deb",          "size": 0, "sha256": "<64 hex>"},
    {"family": "fedora",   "name": "abood-appinstall-1.10.4-1.noarch.rpm",       "size": 0, "sha256": "<64 hex>"},
    {"family": "portable", "name": "appinstall-1.10.4-portable.tar.gz",          "size": 0, "sha256": "<64 hex>"}
  ]
}
```

Rules:

- The signature covers the **exact bytes**; clients verify first and parse second. Do not re-serialize before verifying.
- `schema`, `product`, `repository`, `channel`, `tag`, `release`, `sequence`, `source_commit` and exactly four unique artifact families are mandatory. Unknown top-level or artifact fields are rejected.
- `release` must equal `tag` without `v`, the running `appinstall VERSION`, and the version inside the selected package filename.
- `source_commit` must be 40 hex characters and is checked against the build provenance when attestations are available.
- `sequence` is a monotonically increasing release counter (never reused).
- `next_key` is the armored public key for a planned rotation, only honored after the current signature verifies.
- `SHA256SUMS` must contain exactly one line per manifest artifact with identical name and digest; extra or missing lines are a refusal. Old v1.10.3 clients keep reading `SHA256SUMS` unchanged during migration.

## 5. Public-key pinning and bootstrap (M3-E)

- The public release key is committed as `AppInstall-release-key.asc` and its full fingerprint is a constant in `release_manifest.py`, `install.sh` and `portable_update.py`. Verification uses an **isolated temporary keyring** containing only that key (`gpgv --keyring`), never the user's keyring.
- Trust does not come from the same download as the artifacts:
  1. **Preferred bootstrap:** install from the distribution package (pacman/apt/dnf), whose signature chain is the distribution's.
  2. **Source checkout:** the key fingerprint is reviewed in the repository history.
  3. **GitHub release / curl installer:** the installer script itself is TOFU. Users are told to verify its SHA-256 against the repository or docs through an independent channel. This cannot be fully solved when the same origin is compromised; it is documented, not hidden.
- **Migration classes:**
  1. *Existing unsigned v1.10.3:* cannot verify signatures. It updates to the first signed release through its existing checksum-verified channel; v1.10.4+ enforces signatures for every subsequent update.
  2. *Secure migration:* release notes publish the pinned fingerprint and the exact verification command; users may verify the downloaded first signed artifact out-of-band before installing.
  3. *Future upgrades:* mandatory signature verification, no bypass.
  4. *Historical/recovery:* an owner may reinstall a published older release manually (package manager), which is outside the normal update path.
- **No general bypass.** No environment variable or config disables signature checking. An explicit interactive `--recover VERSION` may be used for owner-authorized downgrade; it prints both versions, requires a typed confirmation and is refused in unattended/desktop-update modes.
- **Rollback protection:** the highest verified `sequence` is stored in `$XDG_STATE_HOME/appinstall/trust-state.json` (mode 0600) only after a successful install. A lower sequence is refused unless the interactive recovery path is used. The floor is best-effort against replay, not against a same-user attacker who can delete it.

## 6. Installer and updater verification flow

Shared implementation in `release_manifest.py`; both `install.sh` and `portable_update.py` call the same logic.

1. Fetch stable release metadata from the existing pinned GitHub API host.
2. Require assets `appinstall-release.json`, `appinstall-release.json.asc`, `SHA256SUMS` and the family artifact; refuse duplicates or URLs not bound to the tag.
3. Download manifest and signature into a private `0700` temp directory (bounded sizes).
4. Verify the signature with `gpgv` against the pinned isolated keyring and require the expected fingerprint.
5. Only then parse and validate the manifest (schema, fields, filenames, exactly four families, version/tag/product/channel consistency).
6. Check `sequence` against the local floor; check `source_commit`/tag when provenance is available.
7. Download the selected artifact; verify exact size and SHA-256 from the manifest.
8. Cross-check `SHA256SUMS`: every manifest artifact present exactly once with the same digest, no extras.
9. Re-check package metadata (name, version, architecture) before handing the exact path to pacman/apt/dnf or the source transaction.
10. On success, advance the trust-state floor. On any failure: delete temp files, refuse, print the reason, and never fall back to an unsigned artifact.

Interrupted downloads are discarded; partial files are never installed.

## 7. Build attestation architecture (M3-D)

- **Workflows:** the four build jobs in `release-candidate.yml` attest their own artifact (and the assemble job verifies them). Permissions required: `contents: read`, `id-token: write`, `attestations: write`, `actions: read` (for the build run).
- **OIDC identity:** the attestation records the repository, workflow ref (`refs/heads/main` for the merge commit), source digest, actor and runner environment via the Sigstore bundle signed by GitHub's OIDC issuer.
- **Trusted identity rule:** only attestations whose certificate identity is exactly `https://github.com/aboodmohd/-AppInstall/.github/workflows/release-candidate.yml@refs/heads/main` and whose source digest equals the release commit are trusted. Attestations from forks, other workflows or other repositories are rejected.
- **Subject binding:** the attestation subject is the SHA-256 of each artifact; verification compares it to the manifest hash.
- **Verification command (owner/support):**
  `gh attestation verify <artifact> --repo aboodmohd/-AppInstall --signer-workflow aboodmohd/-AppInstall/.github/workflows/release-candidate.yml --source-digest <merge commit> --source-ref refs/heads/main`
- **Publication gate:** the publish workflow downloads artifacts from the exact successful build run, verifies every attestation and the manifest signature, and refuses to create a tag or release otherwise.
- **Action pinning:** security-sensitive actions are pinned to reviewed commit SHAs:

| Action | Pinned commit |
|---|---|
| `actions/checkout@v5` | `fbc6f3992d24b796d5a048ff273f7fcc4a7b6c09` |
| `actions/setup-python@v6` | `ece7cb06caefa5fff74198d8649806c4678c61a1` |
| `actions/upload-artifact@v4` | `ea165f8d65b6e75b540449e92b4886f43607fa02` |
| `actions/download-artifact@v4` | `d3f86a106a0bac45b974a628896c90dbdf5c8093` |
| `actions/attest-build-provenance@v2` | `96b4a1ef7235a096b17240c259729fdd70c83d45` |

## 8. Key custody, rotation and revocation (M3-F)

**Production private keys remain exclusively under the owner's control. They are never committed, uploaded, logged, placed in GitHub Actions secrets, or given to an AI agent. CI and development use disposable test keys only.**

Owner runbook (summary; exact commands reviewed at implementation):

1. **Generate offline** on a trusted machine without network access:
   `gpg --quick-generate-key "AppInstall Release <release@localhost>" ed25519 cert 0`
   then a signing subkey `gpg --quick-add-key <fpr> ed25519 sign 2y`. Keep the master offline; put the signing subkey on a hardware token where possible.
2. **Fingerprint verification:** record the full 40-hex fingerprint and publish it in `docs/TRUST.md`, the README and release notes. Verify with `gpg --fingerprint` on two independent machines.
3. **Backup:** encrypted offline copies of the master key and the **revocation certificate** in two separate locations.
4. **Commit only the public key** (`gpg --armor --export`), never the secret key. A CI test fails if anything matching `PRIVATE KEY` appears.
5. **Release signing (owner only, explicit authorization each time):**
   - checkout the exact merge commit; verify `git tag -v` for the tag;
   - build/verify the four artifacts and generate the manifest;
   - `gpg --detach-sign --armor -u <signing-subkey> appinstall-release.json`;
   - verify with the pinned public key on a second machine;
   - create the signed tag `git tag -s vX.Y.Z -m …` and push;
   - upload manifest, signature, `SHA256SUMS` and artifacts in one release operation.
6. **Rotation:** add a new signing subkey, sign a manifest containing `next_key` (the new public key), keep the old key for the transition release; clients that verify the old signature store `next_key` and require it thereafter. Two-step, no silent swap.
7. **Revocation/compromise:** publish the revocation certificate, a security advisory, a newly signed release if the signing subkey is still trustworthy, or a manual bootstrap (distro package / out-of-band fingerprint) if the master key is compromised. Delete compromised keys from release tooling immediately.
8. **No agent access:** signing is a manual owner operation; agents may prepare unsigned manifests and verification, never touch the secret key.

## 9. Test matrix (M3-G)

All signature tests use real GPG signatures with disposable keys generated in the test; mocked cryptographic success is not primary evidence.

| Case | Method | Expected |
|---|---|---|
| Valid signature | Real manifest + real signature + pinned key | Accepted |
| Modified artifact | Flip one byte after signing | Refused at hash check |
| Modified manifest | Edit version after signing | Signature invalid → refused |
| Wrong signing key | Sign with a second disposable key | Refused by fingerprint |
| Missing signature | Omit `.asc` | Refused before parse |
| Version substitution | Manifest tag/version mismatch | Refused |
| Replay / downgrade | Lower `sequence` than the floor | Refused; interactive recovery only |
| Missing verification tool | `PATH` without `gpgv` | Clear refusal, no install |
| Interrupted verification/install | Kill between verify and install | Nothing partially installed |
| Key rotation | Old signature with `next_key` | Accepted once, next key required afterward |
| Signed release migration | v1.10.3 install updating to a signed release | Works once, then enforcement |
| Native update path | `install.sh --desktop-check/--desktop-update` | Same verifier |
| Portable update path | `portable_update.py` | Same verifier |
| Genuine attestation | Verify a real GitHub attestation for a test artifact | Accepted only for the exact repo/workflow/source |
| Attestation mismatch | Wrong source digest/workflow | Refused |

Acceptance requires the full isolated suite, native x64 and ARM64 checks, all registered workflows, and an independent security review.

## 10. Proposed source changes (implementation phase only)

| File | Change |
|---|---|
| `release_manifest.py` (new) | Manifest schema validation, pinned keyring verification, sequence floor, SHA256SUMS cross-check, shared by CLI and portable updater |
| `install.sh` | Require and verify manifest/signature; enforce floor; interactive recovery only; keep existing host/redirect/version protections |
| `portable_update.py` | Same verification; remove any implication that SHA256SUMS is authenticity |
| `manager_qml.py` | Classify signature/attestation failures in the existing update error UI; no layout change |
| `update_engine.py` | Only self-update error classification; third-party update behavior unchanged |
| `tools/verify_release.sh` (new) | Owner/support verification helper (signature + hashes + optional attestation) |
| `tools/ci_release_notes_gate.py` | Require a signature policy statement and reject claims inconsistent with the test matrix |
| `.github/workflows/release-candidate.yml` | Pin actions, add attestations, emit unsigned manifest + `SHA256SUMS`, verify before upload |
| `.github/workflows/publish-v1.10.4.yml` (new at release) | Manual owner-gated publication with signature and attestation verification |
| `PKGBUILD` | Ship the public key and `release_manifest.py`; add `gpgv`/`gnupg` to optional dependencies |
| `integration.py` | Add `release_manifest.py` to the deployed module list |
| `tests/test_release_manifest.py` (new), `tests/test_install_sh.py`, `tests/test_portable_update.py` | Real-signature tests and regression coverage |
| `docs/TRUST.md` (new) | User-facing fingerprint, verification commands and bootstrap guidance |

## 11. Known limitations

- A compromised signing key or owner machine defeats the scheme; revocation limits, but does not undo, the damage.
- Malicious source code approved and signed by the owner is indistinguishable from legitimate code to a verifier.
- Native repository upgrades are authenticated by the distribution, not by AppInstall's manifest; a local `pacman -U`/`apt install` of an unsigned package remains possible for the owner.
- The `curl | bash` bootstrap is TOFU if the GitHub account and the pinned key are both compromised; distro packages and independent fingerprint verification are the mitigations.
- The anti-replay floor lives in the user's state directory and can be deleted by that user; it protects against network/replay attackers, not a local same-user adversary.
- A fresh installation with no floor can still be tricked into installing an older signed release if the attacker can also replay the release metadata; sequence plus `releases/latest` reduce, not eliminate, this.
- Attestation verification depends on GitHub/Sigstore availability; offline verification needs a previously saved bundle.
- GPG is less user-friendly than minisign; the owner-facing runbook is therefore explicit.

No production keys were generated and no production behavior was changed in this phase.

---

# M3 architecture amendments (owner-approved, supersede earlier text where they conflict)

These amendments are normative. They were required before implementation.

## A1. Bootstrap corrections

- **The downloaded installer is itself unauthenticated on first contact.** If `install.sh` is modified in transit, its embedded key and verification logic can be replaced together; signature checking inside that script cannot defend against that. This is a TOFU limit, stated plainly.
- **Independently authenticated installation** means the user obtained AppInstall through a channel with an independent trust root: a distribution repository package, or a source checkout whose contents and fingerprint were reviewed through a separate channel.
- **Convenience `curl | bash` installation** is explicitly not independently authenticated. Users must compare the script's SHA-256 with the repository or documentation through a separate channel, or prefer a distribution package.
- A **local native package** (`pacman -U`, `apt install ./file.deb`, `dnf install ./file.rpm`) or an **AUR package** is not automatically distribution-authenticated: a local file has no repository signature, and AUR is user-submitted content. Only repository-sourced packages inherit the distribution keyring.
- **Never execute a remotely downloaded, unauthenticated verifier.** The verifier must be part of the already-trusted script/package, never fetched at verification time.
- **Fresh-system verification:** `install.sh` contains a self-contained verifier (Python standard library + `gpgv`) with the pinned public key and fingerprint embedded. It verifies the manifest and artifact before any AppInstall module exists on disk; it never imports a module from the release it is checking.
- The embedded verifier must behave identically to the shared verifier; CI compares both against the same signed fixtures.

## A2. Manifest validation corrections

- The incoming manifest version is compared with the **requested release tag** and the **incoming package metadata** (name, version, architecture). It is **not** required to equal the currently running AppInstall `VERSION`; the installed version is used only for upgrade/downgrade decisions.
- Reject: duplicate JSON keys (via `object_pairs_hook`), wrong JSON types (including booleans used as integers), unsupported `schema`, duplicate artifact families or names, non-64-hex digests, unsafe filenames (separators, `..`, absolute paths, control characters), and metadata above the size limit.
- Authenticate `product`, `repository`, `channel`, `release`/`tag`, `source_commit`, every artifact's family/name/size/sha256, and `sequence` under one signature.
- **Package revision:** artifact names carry `<version>-<pkgrel>` (Arch/RPM) or `<version>-<pkgrel>` (Debian). `pkgrel` is a packaging revision, not a new release: manifest `release` must equal the upstream version in every filename; revisions must be positive integers and are compared for equality only, never used to order releases. Release ordering uses the numeric `X.Y.Z` version and, for replay, `sequence`.
- `SHA256SUMS` must be exactly the manifest's artifact set (same names, sizes implied by hash lines, same digests), with no extra or missing lines.

## A3. Anti-replay protection

- Trust state stores the **highest trusted sequence**, the **manifest SHA-256** that established it, and the release version. A different manifest claiming the same sequence is refused even if correctly signed.
- The high-water mark is **never lowered**, including during authorized historical recovery. Recovery may install an older release only by explicitly leaving the floor intact and warning that future newer releases remain eligible.
- Trust-state updates use a dedicated lock and atomic replace, and are performed only after the installation transaction commits. They are ordered consistently with existing locks: source/container/AppImage operation locks → trust-state lock → registry lock. No new lock may be acquired while holding the trust-state lock.
- **Corrupted or unexpectedly missing state:** if the state file is corrupt, or is missing while other AppInstall state exists (registry, deployment manifest, launchers), verification refuses with a recovery message instead of resetting to zero. A truly fresh installation (no other state) starts at zero.
- **Interrupted upgrade:** the floor advances only after success; a failed install leaves the old floor.
- **Manager removal:** trust state is preserved, like the application registry.
- **Reinstallation:** the preserved floor is reused.
- **Native-to-portable migration:** the floor lives in `$XDG_STATE_HOME/appinstall/trust-state.json` for both modes, so it carries over; if only the native state exists, it is read from the same location.
- **Fresh-install and stale-release limits:** a new machine has no floor and could be offered an older correctly signed release if the release metadata is also replayed; an indefinitely old release remains installable by an owner who intentionally chooses it. These are documented, not silently ignored.
- **Interactive recovery never bypasses signature validation** for releases that are required to be signed. It may only choose an older *signed* release after warning.
- **Owner vs local user:** the project owner holds the signing key; a local user authorizing recovery on their own machine is a different role and cannot bypass signature checks or the floor.

## A4. Key management

- **Signing-subkey rotation** keeps the primary key. A new signing subkey is published; the manifest is dual-signed (old and new subkey). Clients verify the old signature, require the primary fingerprint to match the pin, and accept the new subkey only when it is listed in `next_key` and the transition manifest is signed by both keys. After one successful transition the new subkey fingerprint is stored in trust state.
- **Primary-key replacement** cannot be authenticated by the old key if it is compromised. The only supported paths are: a rotation manifest signed by both primary keys while the old primary is still trusted; or a manual, out-of-band bootstrap (distribution package or verified fingerprint) with a documented advisory.
- Clients that **skip intermediate releases** must still work: `next_key` transitions are cumulative in the manifest (a chain of authorized keys may be listed), and a client may accept a new key only if it can verify a path from its pinned primary key through dual-signed manifests. If it cannot, it refuses and instructs the user to upgrade through a signed intermediate or bootstrap manually.
- **Identity checks:** the primary fingerprint must equal the pin; the signing subkey must be listed on that primary key and not expired/revoked at verification time. `gpgv` status output is parsed; `GOODSIG`, `VALIDSIG`, `EXPKEYSIG`, `REVKEYSIG`, `BADSIG`, `ERRSIG`, `NO_PUBKEY` are handled explicitly.
- **Compromise recovery:** publish a revocation certificate and advisory, rotate keys, and require users to bootstrap the new fingerprint from an independent channel. Offline clients do **not** automatically learn of a revocation: revocation is only effective when the client has the updated key or checks the advisory. This is documented.
- **A replacement key is never accepted merely because it was downloaded beside the release.** `next_key` only takes effect after a valid signature by the currently pinned key, and a key that is not authorized by that chain is refused.

## A5. Attestations

- Verification enforces the exact repository, signer workflow, source digest, source ref, and artifact digest; attestations from any other workflow, fork or repository are rejected.
- Identity constraints are validated against genuine GitHub attestation evidence in CI, not mocks alone.
- **PR candidate attestations** (from a pull request ref) are for testing only and are labelled as such. **Production attestations** must come from `refs/heads/main` for the merge commit and are required during publication.
- **Installer signature verification is mandatory.** End-user provenance verification with `gh attestation verify` is optional and documented as an additional check.
- Pinned action SHAs are verified to correspond to the intended upstream tags/releases by resolving each tag independently and recording the mapping in this document; they are reviewed when updated.
- Workflow permissions are minimal (`contents: read`, `id-token: write`, `attestations: write` only in the attesting job). Production signing authority is never exposed to CI.

## A6. Publication ordering (corrected runbook)

The earlier runbook verified a tag before creating it. The correct order is:

1. Merge the approved PR; record the merge commit.
2. CI builds the four artifacts from the merge commit and attests them; the owner verifies the attestations (`gh attestation verify … --source-digest <merge commit> --source-ref refs/heads/main`).
3. The owner downloads the exact artifacts, generates `appinstall-release.json` and `SHA256SUMS`, and signs the manifest offline with the production subkey.
4. The owner verifies the signature locally against the pinned public key on a second machine.
5. The owner creates the **signed tag** `git tag -s vX.Y.Z <merge commit>` and verifies it (`git tag -v vX.Y.Z`), then pushes it once.
6. A publication workflow (owner-dispatched) checks that the pushed tag already exists, is signed, points at the approved merge commit, and that the uploaded manifest signature verifies. It never creates or replaces the tag; it refuses if the tag is unsigned, missing or points elsewhere.
7. The owner publishes the GitHub release with the signed manifest, signature, `SHA256SUMS` and the four artifacts, then verifies the public downloads.
8. Existing releases and assets are never modified; publication refuses if the tag or release already exists.

## A7. Implementation stages

M3.1 shared manifest schema and verifier · M3.2 keyring/fingerprint enforcement · M3.3 anti-replay state, locking, recovery · M3.4 fresh-installer and native verification · M3.5 portable/desktop updater · M3.6 attestations and publication gates · M3.7 rotation/revocation/recovery tests · M3.8 user documentation and owner runbook · M3.9 independent review and acceptance.
