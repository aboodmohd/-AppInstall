# M3 Implementation Progress

Persistent status for the M3 trust work on `release/v1.10.4`. Intermediate
commits are development progress, not milestone acceptance.

CI restoration accepted: all 42 checks passed on PR #102 at `1267dc4`.
The nine signed-fixture failures were addressed in `611e0c6`, `8194629`,
`3485d02` and `3940f54`/`1267dc4`, using disposable keys without weakening
verification. The Dolphin MIME dispatch failure is **intermittent and undiagnosed**: it
originally failed for the DEB preview, passed unchanged later, failed once more
for the Flatpak preview, and passed again on rerun. A disposable Ubuntu X11 run
passed. Passing reruns are not evidence that it is fixed. Do not change that
workflow without evidence of a defect.

## Approved L4 implementation sequence

- [x] **L4.2:** Legacy evidence is captured and validated under the source or
  native transaction lock before replacement. Missing registry evidence and
  marker-without-floor cases refuse before mutation.
- [x] **L4.3:** Legacy evidence is persisted privately before mutation. Portable
  and native updates retain the signed manifest, signature, checksums and
  artifact before installation, then advance the authenticated floor only after
  verifying the installed launcher/package.
- [x] **L4.4:** Reconciliation runs before another update or release lookup.
  Retained evidence is re-verified locally; modified installed payloads refuse
  and leave the floor unchanged.
- [x] **L4.5:** CLI reports `APPINSTALL_UPDATE_ERROR=recovery-required` with exit
  code 6; the desktop manager shows a recovery action instead of a retry.
- [x] **L4.6:** Genuine disposable-GPG portable and native migration, interruption,
  reconciliation and rollback tests pass, together with all 1034 local tests
  and hosted CI.
- [x] **M3.7:** Transition manifests require a second signature from `next_key`.
  The verified rotation fingerprint and public key are stored in trust state,
  and later releases may be authenticated by that authorized key.
- [x] **M3.6:** Attestation verification pins repository, workflow, source ref and
  digest. Release builds attest on non-PR runs; the manual publication gate only
  verifies a signed tag, exact build run, artifacts, attestations and manifest.
- [x] **M3.8:** `docs/TRUST.md` documents bootstrap limits, recovery, rotation and
  the owner verification path.

| Item | Status | Evidence |
|---|---|---|
| M3 architecture + amendments | Done | `docs/M3_TRUST_ARCHITECTURE.md` |
| M3.1-M3.3 manifest verifier, keyring, anti-replay | Done | `release_manifest.py`, real-GPG tests |
| M3.5 portable updater authentication | Done | `portable_update.py`, signed entry-point test |
| M3.4 fresh installer verifier + parity | Done | `install.sh`, `tests/test_install_trust_parity.py` |
| L4 floor-lag outcome + retry | Done | distinct `TrustStateRecoveryRequired`; floor never lowered |
| L4 strict two-state schema | Done | module + installer parity cases |
| L4.1 legacy evidence validation | Done | version <= 1.10.3, context, containment, ownership, executability, portable deployment |
| L4.1b symlinked-parent and path-escape refusal | Done | registry/deployment must resolve under `$XDG_DATA_HOME/appinstall`; no symlinked ancestors |
| L4.2 security-era marker (Option 1) | Done | atomic, never overwritten, corrupt/symlink refused; marker without floor = recovery required; bootstrap refuses marker-only state under the lock; installer parity |
| L4.2 bootstrap integration in migration paths | Done | native and portable validation under transaction locks before replacement |
| L4.3 durable evidence before mutation | Done | private legacy record plus retained signed evidence; floor after verified install |
| L4.4 mandatory reconciliation before updates | Done | local signed evidence verification; mismatch leaves floor unchanged |
| L4.5 CLI/GUI recovery distinction | Done | exit 6 and desktop recovery action |
| L4.6 full genuine acceptance tests | Done | disposable-GPG lifecycle tests; 1034 local tests; hosted CI |
| M3.7 rotation/transition enforcement | Done | dual-signature transition; authorized key stored in trust state |
| M3.6 signed CI fixture generator | Done | `tools/signed_release_fixture.py`: disposable key, genuine signed manifest, SHA256SUMS, temp-only anchor substitution, secret scan |
| M3.6 attestations + publication gates | Implemented | exact identity verifier; guarded attestations in release workflow; verification-only publication gate. Hosted attestation verification remains owner-run. |
| M3.8 user docs + owner runbook | Done | `docs/TRUST.md`; runbook in `docs/M3_TRUST_ARCHITECTURE.md` |
| M3.9 independent final review | ACCEPT | final verdict at `5520955`: no remaining high/medium findings; deferred MEDIUM-4 (fresh signed-era portable floor) awaits owner approval; LOW-5 non-state payload check documented |

Recovery rule: if the workspace is lost, resume from the latest pushed commit
and this table.

Open owner decisions:

- **Fresh signed-era portable install (review MEDIUM-4):** resolved by an
  authenticated fresh-install path. `install-user.sh` verifies the signed
  manifest, detached signature, archive size/SHA-256 and release identity
  before installation; `integration.py` records the verified sequence only
  after the source transaction commits. Rotation co-signatures are verified
  and the authorized key is recorded. Existing installs without a floor
  still refuse, and there is no unconditional TOFU bootstrap.
- **Final independent verdict:** ACCEPT at `e0c2c64`; remaining notes were
  low hardening items, addressed at `435eeb1`.
- **Documented portable workflow:** the authenticated v1.10.4 commands in
  README.md/INSTALL.md/docs/TRUST.md were run end-to-end with genuine disposable
  GPG keys in a disposable Debian container, including first update,
  interruption, rollback and recovery from retained signed evidence.
- **Owner key setup:** approved for preparation. Only the public key and
  fingerprint may be provided; generation remains owner-operated. No
  production key has been generated or pinned yet.
- **Production key setup (M3-E):** complete at `5b838fa`. The owner supplied
  the public key `CD608392ABEF4574601F4F49C0DB2D1FC75C80DE` (Ed25519, signing
  subkey expires 2028-12-08); it is pinned identically in `release_manifest.py`,
  `install.sh` and `install-user.sh`. No production private key was generated,
  read or requested by an agent.
- **Version bump:** prepared (1.10.4 across `PKGBUILD`, `appinstall`,
  `install.sh`, release notes and changelog). Not merged, tagged or published.
