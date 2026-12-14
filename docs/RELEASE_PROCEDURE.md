# AppInstall v1.10.4 — final executable release procedure (owner-operated)

Run these commands personally, in order. Stop at the first failure.
Nothing here is run by an agent. The private key never leaves your machine.

Variables used throughout:

```bash
MERGE_COMMIT=<full 40-hex main merge commit>
SEQUENCE=100          # first production sequence; never reuse a sequence
SUBKEY=875AAC2AFFABA1FDEDE6CD5C8AD4AAB352E37396
FPR=CD608392ABEF4574601F4F49C0DB2D1FC75C80DE
```

Record `MERGE_COMMIT` and `SEQUENCE` here before you begin:
MERGE_COMMIT=______________________  SEQUENCE=100

## 1. Merge (GitHub)

Merge PR #102 into `main` after confirming all 45 checks are green on the
exact head commit. Never merge a commit whose checks are not green.

```bash
git checkout main && git pull --ff-only
git log -1 --oneline   # note this merge commit; set MERGE_COMMIT above
```

## 2. Production build on main (attestations required)

```bash
gh workflow run release-candidate.yml --ref main
gh run watch <PRODUCTION_RUN_ID>
```

Confirm the run is `event=push`, `head_branch=main`, `head_sha=$MERGE_COMMIT`,
conclusion `success`, and that the step **Verify exact build attestations**
passed. Do not use a PR or branch-dispatch build for publication.

## 3. Download and verify the exact artifacts

```bash
mkdir -p ~/appinstall-release-v1.10.4 && cd ~/appinstall-release-v1.10.4
gh run download <PRODUCTION_RUN_ID> -n appinstall-v1.10.4-release-candidate -D .
sha256sum -c SHA256SUMS
ls -l abood-appinstall-1.10.4-1-any.pkg.tar.zst abood-appinstall_1.10.4-1_all.deb \
       abood-appinstall-1.10.4-1.noarch.rpm appinstall-1.10.4-portable.tar.gz
python3 tools/verify_attestation.py \
  --artifact abood-appinstall-1.10.4-1-any.pkg.tar.zst \
  --artifact abood-appinstall_1.10.4-1_all.deb \
  --artifact abood-appinstall-1.10.4-1.noarch.rpm \
  --artifact appinstall-1.10.4-portable.tar.gz \
  --source-digest "$MERGE_COMMIT"
```

`verify_attestation.py` must pass against the production ref
(`refs/heads/main`), not a release branch.

## 4. Signed tag (owner subkey, offline)

```bash
cd <your checkout>
git checkout main && git pull --ff-only
git tag -s v1.10.4 -m "AppInstall v1.10.4" "$MERGE_COMMIT"
git tag -v v1.10.4
python3 tools/verify_owner_tag.py --tag v1.10.4 --fingerprint CD608392ABEF4574601F4F49C0DB2D1FC75C80DE
git rev-parse v1.10.4^{commit}   # must equal $MERGE_COMMIT
git push origin v1.10.4
```

Stop if the tag is unsigned, points elsewhere, or the signer fingerprint is
anything other than the pinned primary key.

## 5. Release manifest and owner signature

```bash
cd ~/appinstall-release-v1.10.4
python3 - "$MERGE_COMMIT" "$SEQUENCE" <<'PY'
import hashlib, json, sys
from pathlib import Path
commit, sequence = sys.argv[1], int(sys.argv[2])
assert len(commit) == 40 and all(c in '0123456789abcdef' for c in commit)
def entry(family, name):
    path = Path(name)
    return {'family': family, 'name': name, 'size': path.stat().st_size,
            'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
manifest = {
  'schema': 1, 'product': 'abood-appinstall',
  'repository': 'https://github.com/aboodmohd/-AppInstall',
  'release': '1.10.4', 'tag': 'v1.10.4', 'channel': 'stable',
  'sequence': sequence, 'published_at': '2026-12-14T00:00:00Z',
  'source_commit': commit, 'next_key': None,
  'artifacts': [
    entry('arch', 'abood-appinstall-1.10.4-1-any.pkg.tar.zst'),
    entry('debian', 'abood-appinstall_1.10.4-1_all.deb'),
    entry('fedora', 'abood-appinstall-1.10.4-1.noarch.rpm'),
    entry('portable', 'appinstall-1.10.4-portable.tar.gz'),
  ],
}
Path('appinstall-release.json').write_text(json.dumps(manifest, sort_keys=True))
PY
cat appinstall-release.json
sha256sum -c SHA256SUMS
gpg --detach-sign --armor -u 875AAC2AFFABA1FDEDE6CD5C8AD4AAB352E37396! appinstall-release.json
gpg --verify appinstall-release.json.asc appinstall-release.json
```

Update `published_at` to the actual signing time before signing. The
signature covers the exact bytes; never edit the manifest after signing.

## 6. Publication gate (verification only)

Commit the signed manifest and signature to your checkout so the manual
workflow can read them, then dispatch the gate:

```bash
gh workflow run publication-gate-v1.10.4.yml --ref main \
  -f approval=VERIFY_PUBLICATION_V1_10_4 \
  -f source_digest="$MERGE_COMMIT" \
  -f build_run_id=<PRODUCTION_RUN_ID> \
  -f manifest_path=<path inside the checkout> \
  -f signature_path=<path inside the checkout>
gh run watch <GATE_RUN_ID>
```

The gate verifies the signed tag owner, the exact build run, every artifact
attestation, and every artifact size/hash against the authenticated manifest
bound to `source_commit`. It creates nothing.

## 7. Publish

Only after every check above passes:

```bash
gh release create v1.10.4 --title "AppInstall v1.10.4" \
  appinstall-release.json appinstall-release.json.asc SHA256SUMS \
  abood-appinstall-1.10.4-1-any.pkg.tar.zst \
  abood-appinstall_1.10.4-1_all.deb \
  abood-appinstall-1.10.4-1.noarch.rpm \
  appinstall-1.10.4-portable.tar.gz
```

## 8. Post-publish verification

```bash
mkdir -p ~/appinstall-release-check && cd ~/appinstall-release-check
gh release download v1.10.4
sha256sum -c SHA256SUMS
python3 tools/verify_release_assets.py --directory . \
  --manifest appinstall-release.json --signature appinstall-release.json.asc \
  --tag v1.10.4 --source-commit "$MERGE_COMMIT"
appinstall --version   # updated clients report 1.10.4
```

## Failure rules

- Any failed verification: stop. Nothing is published.
- Never edit a signed manifest; regenerate and re-sign instead.
- Never reuse a sequence number.
- Never overwrite an existing tag or release asset.
- Keep the private key, passphrase and revocation certificate offline and
  out of this procedure.
