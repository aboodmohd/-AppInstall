# Owner release-key setup (manual, offline)

This runbook is for the project owner. An agent must never generate, read,
copy, or request the production private key, its passphrase, or its revocation
certificate. Only the armored **public** key and its fingerprint are committed.

## 1. Requirements

- A trusted, directly owned machine, used offline for key generation.
- GnuPG 2.4 or newer.
- A hardware token is optional but recommended for the signing subkey.
- Two independent machines for fingerprint verification.

## 2. Generate offline

```bash
gpg --quick-generate-key "AppInstall Release <release@localhost>" ed25519 cert 0
```

Record the printed primary fingerprint, then add an expiring signing subkey:

```bash
gpg --quick-add-key <PRIMARY_FINGERPRINT> ed25519 sign 2y
```

Move the signing subkey to a hardware token when available. Keep the primary
(certification) key offline.

## 3. Verify the fingerprint on two machines

```bash
gpg --fingerprint <PRIMARY_FINGERPRINT>
```

Both machines must show the same 40-hex fingerprint. Publish it in
`docs/TRUST.md`, the README and release notes.

## 4. Back up, then commit only the public key

Create encrypted offline backups of the primary key and the revocation
certificate in two separate locations. Keep them yourself; do not send them to
any agent or CI service.

Export and review the public key:

```bash
gpg --armor --export <PRIMARY_FINGERPRINT> > AppInstall-release-key.asc
gpg --show-keys --with-fingerprint AppInstall-release-key.asc
```

## 5. Pin the public key

Set the same values in all three verifiers:

| File | Constant |
|---|---|
| `release_manifest.py` | `KEY_FINGERPRINT`, `PUBLIC_KEY` |
| `install.sh` | `RELEASE_FINGERPRINT`, `RELEASE_PUBLIC_KEY` |
| `install-user.sh` | `RELEASE_FINGERPRINT`, `RELEASE_PUBLIC_KEY` |

Keep them byte-identical to the reviewed export. Then run:

```bash
python3 -m unittest tests.test_install_trust_parity tests.test_release_manifest
python3 -m unittest discover -s tests -p 'test_*.py'
```

All empty-anchor tests substitute a disposable key into a temporary copy; they
never use the production key.

## 6. Sign a release (owner only, explicit authorization each time)

Create and verify the signed tag first, then sign the manifest:

```bash
git checkout <approved merge commit>
git tag -s v<version> -m "AppInstall v<version>"
git tag -v v<version>                     # must report your primary fingerprint
gpg --detach-sign --armor -u <SIGNING_SUBKEY> appinstall-release.json
gpg --verify appinstall-release.json.asc appinstall-release.json
```

For a rotation release, sign the same manifest bytes a second time with the
replacement key and publish it as `appinstall-release.json.next.asc`.
The publication gate (`publication-gate-v1.10.4.yml`) verifies the tag owner,
the exact build run, every artifact against the manifest and the attestations;
it never creates a tag or release.

The agent may receive only the armored public key and its 40-hex fingerprint.
Never provide private keys, passphrases, revocation certificates or key backups.

Verify with the pinned public key on a second machine before uploading the
manifest, signature, `SHA256SUMS` and the four artifacts.

## 7. Rotation

1. Add a new signing subkey or generate the replacement primary key.
2. Publish a transition manifest containing `next_key` and sign it with both
   the current key and the new key as
   `appinstall-release.json.next.asc`.
3. Clients verify both signatures, install the release, and only then store
   the new key as authorized. The original authority is retired afterwards.
4. Keep the old key available until the transition release is accepted.

## 8. Revocation or compromise

Publish the revocation certificate, a security advisory and, when possible, a
release signed by the still-trusted subkey. If the primary key is compromised,
users must bootstrap the new fingerprint from an independent channel.

## 9. Never

- Commit, upload, log, or paste the private key, passphrase, or revocation
  certificate anywhere.
- Put production signing material in GitHub Actions secrets or CI.
- Let an agent sign a production release.
