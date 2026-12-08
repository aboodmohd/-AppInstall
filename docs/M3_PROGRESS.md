# M3 Implementation Progress

Persistent status for the M3 trust work on `release/v1.10.4`. Intermediate
commits are development progress, not milestone acceptance.

CI restoration accepted: all 42 checks passed on PR #102 at `1267dc4`.
The nine signed-fixture failures were addressed in `611e0c6`, `8194629`,
`3485d02` and `3940f54`/`1267dc4`, using disposable keys without weakening
verification. The original Dolphin DEB dispatch failure remains undiagnosed:
the unchanged workflow passed on that checkpoint, and the failure did not
reproduce in a disposable Ubuntu X11 run. Do not change that workflow without
evidence of a defect.

## Approved L4 implementation sequence

- [ ] **L4.2:** At the native and portable migration entry points, identify and
  validate the legacy installation under the transaction lock, before replacing
  any installation files. Reuse the existing zero-floor bootstrap; fail closed
  on incomplete evidence or a marker without a floor. Test refusal before any
  replacement as well as a genuine legacy migration.
- [ ] **L4.3:** Persist recovery evidence before mutation with private permissions,
  atomic publication and directory sync. Keep legacy evidence unauthenticated;
  keep signed manifest, signature and checksums distinct and re-verifiable.
  Advance the authenticated floor only after verifying the installed result.
  Exercise interruption before mutation and after installation but before
  trust-floor advancement.
- [ ] **L4.4:** Require reconciliation before any later update when installation and
  floor disagree. Authenticate recovery evidence for the installed release;
  refuse corrupted, replayed or mismatched evidence without lowering the floor.
- [ ] **L4.5:** Report recovery-required separately from not-installed and ordinary
  errors at the CLI and desktop UI boundaries.
- [ ] **L4.6:** Run isolated, genuine signed end-to-end migration and interruption
  tests alongside all 18 lifecycle regression assertions, then verify hosted CI.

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
| L4.2 bootstrap integration in migration paths | Open | guarded import + pre-replacement evidence wiring |
| L4.3 durable evidence before mutation | Open | |
| L4.4 mandatory reconciliation before updates | Open | |
| L4.5 CLI/GUI recovery distinction | Open | |
| L4.6 full genuine acceptance tests | Open | |
| M3.7 rotation/transition enforcement | Open | `next_key` shape only; documented as not enforced |
| M3.6 signed CI fixture generator | Done | `tools/signed_release_fixture.py`: disposable key, genuine signed manifest, SHA256SUMS, temp-only anchor substitution, secret scan |
| M3.6 attestations + publication gates | Open | hosted attestation verification BLOCKED |
| M3.8 user docs + owner runbook | Open | |
| M3.9 independent final review | Open | interim review: no bypass in core; mediums fixed |

Recovery rule: if the workspace is lost, resume from the latest pushed commit
and this table.
