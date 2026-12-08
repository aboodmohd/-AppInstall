# M3 Implementation Progress

Persistent status for the M3 trust work on `release/v1.10.4`. Intermediate
commits are development progress, not milestone acceptance.

Hosted CI is operational again. On `49ac984` (42 registered checks) 7 failed:
`One-command installer on native ARM64`, `Desktop upgrade (arch)`,
`Desktop upgrade (debian)`, `APT package smoke (Ubuntu 24.04)`,
`APT package smoke (Ubuntu 26.04)`, `APT package smoke (Debian 13)` and
`Arch container integration (candidate download + pacman)`. The likely cause
is that these jobs install or update without the newly required signed
release assets. They must be fixed with genuine disposable-key signed
fixtures, never by weakening signature verification.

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
