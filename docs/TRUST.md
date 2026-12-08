# AppInstall release trust

AppInstall verifies the authenticity of its own updates. SHA-256 alone is an
integrity check; it is not proof that a release came from the maintainer.

## Verification model

Every signed release publishes four artifacts plus:

- `appinstall-release.json` — canonical manifest
- `appinstall-release.json.asc` — detached GPG signature over the exact bytes
- `SHA256SUMS` — compatibility checksum manifest
- optional `appinstall-release.json.next.asc` — second signature for a key transition

No production fingerprint is pinned in this source tree yet. Until the owner
publishes the verified fingerprint and public key, every installer and updater
refuses to accept a release.

The installer and updater verify the signature before parsing the manifest,
then verify artifact sizes, hashes, package identity and release sequence. A
missing key refuses closed. No environment variable disables verification.

Trust state lives at `${XDG_STATE_HOME:-$HOME/.local/state}/appinstall/trust-state.json`
with mode `0600`. It records the highest trusted sequence and, after an
authorized rotation, the new public key and fingerprint. It is never lowered.

## Portable installation: authenticated versus manual

The official portable release workflow is **independently authenticated**.
Before executing any downloaded installer code, verify the manifest signature
with a public key you obtained through an independent channel:

```bash
export GNUPGHOME="$(mktemp -d)"
gpg --import /path/to/AppInstall-release-key.asc
gpg --verify appinstall-release.json.asc appinstall-release.json
# Confirm the fingerprint shown matches the one published in this document.
grep '  appinstall-1.10.4-portable.tar.gz$' SHA256SUMS | sha256sum -c -
```

Then install:

```bash
tar -xzf appinstall-1.10.4-portable.tar.gz
cd appinstall-1.10.4
bash ./install-user.sh \
  --release-manifest ../appinstall-release.json \
  --release-signature ../appinstall-release.json.asc \
  --release-archive ../appinstall-1.10.4-portable.tar.gz
```

`install-user.sh` carries the same pinned key policy as the native installer.
It verifies the detached signature over the exact manifest bytes with an
isolated `gpgv` keyring before parsing, checks the archive name, size and
SHA-256 and the release identity, compares the extracted tree with the signed
archive and records the verified sequence only after the source transaction
commits. A transition manifest additionally requires a valid
`appinstall-release.json.next.asc`; the authorized replacement key is stored
with the floor. The first signed update then proceeds normally.

A **manual source installation** (`bash ./install-user.sh` from a checkout or
extracted archive without `--release-*`) is not independently authenticated.
It records no floor, is treated as an existing installation without trust
state, and refuses automatic bootstrap on update. Reinstall from a signed
release instead of weakening that refusal.

## Pending recovery

If an installation completes but trust-state recording is interrupted, local
signed evidence is retained and the CLI exits with code 6:

```text
APPINSTALL_UPDATE_ERROR=recovery-required: ...
```

For a portable user installation:

```bash
python3 "${XDG_DATA_HOME:-$HOME/.local/share}/appinstall/portable_update.py" --recover-trust
```

For a native installation, rerun the official installer with `--recover-trust`
or `--desktop-update <latest-tag>`. Recovery uses retained local evidence and
never bypasses signature verification. If installed files do not match that
evidence, recovery refuses and the old floor remains intact.

## Bootstrap limits

A `curl | bash` installer is unauthenticated on first contact. Compare its
SHA-256 with the repository through an independent channel, or install from a
distribution repository. Local `.deb`, `.rpm` and `.pkg.tar.zst` files are not
distribution-authenticated unless they came from a signed repository.

## Rotation

A transition manifest carries `next_key` and must be signed by both the
currently trusted key and the new key. Only after successful installation is
the new key stored as authorized. The next release may then be signed by that
key. A second signature from an unrelated key is refused.

## Attestations

Build attestations bind each artifact to the approved repository, workflow and
source commit. They are an additional provenance check; end-user signature
verification remains mandatory. The publication gate verifies the exact build
run, signed tag, attestations and release manifest before an owner publishes.
