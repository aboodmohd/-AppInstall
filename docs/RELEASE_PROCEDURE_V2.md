# AppInstall v2.0.0 — final executable release procedure (owner-operated)

Run these commands personally, in order. Stop at the first failure.
Nothing here is run by an agent. The private key never leaves your machine.

Variables used throughout:

```bash
MERGE_COMMIT=<full 40-hex main merge commit>
SEQUENCE=101          # PROPOSED next sequence. Confirm it has never been used
                      # (v1.10.4 used 100) before signing; never reuse a sequence.
SUBKEY=875AAC2AFFABA1FDEDE6CD5C8AD4AAB352E37396
FPR=CD608392ABEF4574601F4F49C0DB2D1FC75C80DE
```

Record `MERGE_COMMIT` and `SEQUENCE` here before you begin:
MERGE_COMMIT=______________________  SEQUENCE=101

## 1. Merge (GitHub)

Merge `v2.0.0-development` into `main` after confirming all checks are
green on the exact head commit. Never merge a commit whose checks are not
green.

```bash
git checkout main && git pull --ff-only
git log -1 --oneline   # note this merge commit; set MERGE_COMMIT above
```

## 2. Production build — automatic push build on main (do NOT dispatch manually)

Merging to `main` automatically starts `release-candidate.yml` **by the
push**. That automatic run is the only production build. Do **not** use
`gh workflow run release-candidate.yml` for production artifacts — the
publication gate rejects any run whose `event` is not `push`, and manually
dispatched builds are for testing only.

```bash
gh run list --branch main --workflow release-candidate.yml --limit 5   # find the push run
gh run watch <PRODUCTION_RUN_ID>
```

Confirm the run is `event=push`, `head_branch=main`,
`head_sha=$MERGE_COMMIT`, conclusion `success`, and that the step
**Verify exact build attestations** passed.

## 3. Download and verify the exact artifacts

```bash
mkdir -p ~/appinstall-release-v2.0.0 && cd ~/appinstall-release-v2.0.0
gh run download <PRODUCTION_RUN_ID> -n appinstall-v2.0.0-release-candidate -D .
sha256sum -c SHA256SUMS
ls -l abood-appinstall-2.0.0-1-any.pkg.tar.zst abood-appinstall_2.0.0-1_all.deb \
       abood-appinstall-2.0.0-1.noarch.rpm appinstall-2.0.0-portable.tar.gz
python3 tools/verify_attestation.py \
  --artifact abood-appinstall-2.0.0-1-any.pkg.tar.zst \
  --artifact abood-appinstall_2.0.0-1_all.deb \
  --artifact abood-appinstall-2.0.0-1.noarch.rpm \
  --artifact appinstall-2.0.0-portable.tar.gz \
  --source-digest "$MERGE_COMMIT"
cd <your checkout>   # verify_attestation checks attestations against refs/heads/main
```

`verify_attestation.py` must pass against the production ref
(`refs/heads/main`), not a release branch.

## 4. Signed tag (owner subkey, offline)

```bash
git checkout main && git pull --ff-only
git tag -s v2.0.0 -m "AppInstall v2.0.0" "$MERGE_COMMIT"
git tag -v v2.0.0
python3 tools/verify_owner_tag.py --tag v2.0.0 --fingerprint CD608392ABEF4574601F4F49C0DB2D1FC75C80DE
git rev-parse v2.0.0^{commit}   # must equal $MERGE_COMMIT
git push origin v2.0.0
```

Stop if the tag is unsigned, points elsewhere, or the signer fingerprint
is anything other than the pinned primary key.

## 5. Release manifest and owner signature — on a separate evidence branch

The signed manifest lives on its own evidence branch so the approved
production commit on `main` is never modified:

```bash
cd ~/appinstall-release-v2.0.0
python3 - "$MERGE_COMMIT" "$SEQUENCE" <<'PY'
import hashlib, json, sys
from pathlib import Path
commit, sequence = sys.argv[1], int(sys.argv[2])
assert len(commit) == 40 and all(c in '0123456789abcdef' for c in commit)
assert sequence == 101, "confirm the proposed sequence before signing"
def entry(family, name):
    path = Path(name)
    return {'family': family, 'name': name, 'size': path.stat().st_size,
            'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
manifest = {
  'schema': 1, 'product': 'abood-appinstall',
  'repository': 'https://github.com/aboodmohd/-AppInstall',
  'release': '2.0.0', 'tag': 'v2.0.0', 'channel': 'stable',
  'sequence': sequence, 'published_at': '2026-12-15T00:00:00Z',
  'source_commit': commit, 'next_key': None,
  'artifacts': [
    entry('arch', 'abood-appinstall-2.0.0-1-any.pkg.tar.zst'),
    entry('debian', 'abood-appinstall_2.0.0-1_all.deb'),
    entry('fedora', 'abood-appinstall-2.0.0-1.noarch.rpm'),
    entry('portable', 'appinstall-2.0.0-portable.tar.gz'),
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

Commit the manifest + signature to the evidence branch (only those files):

```bash
cd <your checkout>
git checkout main && git pull --ff-only
git checkout -b release-evidence/v2.0.0
cp ~/appinstall-release-v2.0.0/appinstall-release.json \
   ~/appinstall-release-v2.0.0/appinstall-release.json.asc .
git add appinstall-release.json appinstall-release.json.asc
git commit -m "release evidence: signed v2.0.0 manifest (sequence 101)"
git push origin release-evidence/v2.0.0
git checkout v2.0.0-development   # leave the evidence branch; main is untouched
```

## 6. Publication gate (verification only)

Dispatch the gate **from the evidence branch** so it reads the signed
manifest/signature from that checkout; it still verifies the tag, the
automatic push build on `main`, all four attestations, every artifact
size/hash, and sequence 101. It creates nothing.

```bash
gh workflow run publication-gate-v2.0.0.yml --ref release-evidence/v2.0.0 \
  -f approval=VERIFY_PUBLICATION_V2_0_0 \
  -f source_digest="$MERGE_COMMIT" \
  -f build_run_id=<PRODUCTION_RUN_ID> \
  -f expected_sequence=101 \
  -f manifest_path=appinstall-release.json \
  -f signature_path=appinstall-release.json.asc
gh run watch <GATE_RUN_ID>
```

## 7. Publish — draft first

Only after every check above passes, upload as a **draft**, verify the
draft contents, then publish:

```bash
cd ~/appinstall-release-v2.0.0
gh release create v2.0.0 --draft --title "AppInstall v2.0.0" \
  appinstall-release.json appinstall-release.json.asc SHA256SUMS \
  abood-appinstall-2.0.0-1-any.pkg.tar.zst \
  abood-appinstall_2.0.0-1_all.deb \
  abood-appinstall-2.0.0-1.noarch.rpm \
  appinstall-2.0.0-portable.tar.gz
gh release view v2.0.0 --json isDraft,tagName,assets
sha256sum -c SHA256SUMS
gh release edit v2.0.0 --draft=false
```

## 8. Post-publish verification

```bash
mkdir -p ~/appinstall-release-check && cd ~/appinstall-release-check
gh release download v2.0.0
sha256sum -c SHA256SUMS
cd <your checkout>
python3 tools/verify_release_assets.py \
  --directory ~/appinstall-release-check \
  --manifest ~/appinstall-release-check/appinstall-release.json \
  --signature ~/appinstall-release-check/appinstall-release.json.asc \
  --tag v2.0.0 --source-commit "$MERGE_COMMIT"
appinstall --version   # updated clients report 2.0.0
```

## Failure rules

- Any failed verification: stop. Nothing is published (delete the draft).
- Never edit a signed manifest; regenerate and re-sign instead.
- Never reuse a sequence number; never overwrite an existing tag or asset.
- Keep the private key, passphrase and revocation certificate offline and
  out of this procedure.
