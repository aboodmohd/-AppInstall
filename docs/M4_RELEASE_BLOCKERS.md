# Final release-blocker review (2026-12-14)

Candidate `94dc844` (docs `b744074`, plan `ac05c2d`, pin `5b838fa`).
Hosted: 45/45 checks green at `b744074`.

## Mandatory security gates (must pass before publication)

| Gate | Status |
|---|---|
| Production public key pinned identically in all three verifiers | PASS |
| Signed manifest verified before parsing; tampered/wrong-key refused | PASS |
| Anti-replay floor monotonic; deleted floor refuses, never resets | PASS |
| Dual-signed rotation; original authority retired after replacement | PASS |
| Attestations pin repo/workflow/ref/digest (candidate ref now, `main` at release) | PASS / BLOCKED on merge |
| Signed tag belongs to the pinned owner key | PASS (tool) / BLOCKED until owner signs |
| Publication gate verifies every artifact size+hash vs manifest | PASS (tool) |
| No production private key material in the tree | PASS |
| Full local suite and all hosted workflows | PASS |

## Optional coverage the owner may explicitly defer

| Item | Status | Deferral risk |
|---|---|---|
| Physical DEB/RPM managed lifecycles on this device | BLOCKED (production containers must not be used) | Payload execution proven; managed lifecycle proven in hosted CI |
| Genuine Flatpak install on this device | BLOCKED by runtime size; isolated-HOME install/run/uninstall PASSED | Low |
| AppInstall-managed Flatpak install (GUI confirmation) | NOT TESTED headless | Low |
| AppInstall-managed AppImage update transaction | NOT TESTED (upstream proven) | Medium-low; tracked in M7 |
| Scaling/theme/session matrix | BLOCKED (owner-performed) | Low |
| Dolphin dispatch | Intermittent, undiagnosed | Medium; investigate with logs, never timeouts |

## Sober discrepancy (closed)

`flatpak history` records `org.vinegarhq.Sober` uninstalled 2026-12-14 13:52,
before the autonomous session. The isolated test home holds the test runtime;
production runtimes are unchanged since November. No action required.

## Owner publication commands (run personally, in order)

```bash
# 1. Merge the approved PR on GitHub (owner action), then:
git checkout main && git pull
git rev-parse HEAD                       # record the merge commit

# 2. Production build + attestations on main
gh workflow run release-candidate.yml --ref main
gh run watch <RUN_ID>

# 3. Verify attestations against the production ref
mkdir -p /tmp/appinstall-release && cd /tmp/appinstall-release
gh run download <RUN_ID> -n appinstall-v1.10.4-release-candidate -D .
python3 tools/verify_attestation.py --artifact abood-appinstall-*.pkg.tar.zst \
  --artifact abood-appinstall_*_all.deb \
  --artifact abood-appinstall-*.noarch.rpm \
  --artifact appinstall-1.10.4-portable.tar.gz \
  --source-digest <MERGE_COMMIT> --source-ref refs/heads/main

# 4. Signed tag with your production subkey (offline)
git tag -s v1.10.4 -m "AppInstall v1.10.4" <MERGE_COMMIT>
git tag -v v1.10.4
python3 tools/verify_owner_tag.py --tag v1.10.4 --fingerprint CD608392ABEF4574601F4F49C0DB2D1FC75C80DE
git push origin v1.10.4

# 5. Sign the manifest offline and upload with the four artifacts
gpg --detach-sign --armor -u 875AAC2AFFABA1FDEDE6CD5C8AD4AAB352E37396 appinstall-release.json
gh release create v1.10.4 --title "AppInstall v1.10.4" \
  appinstall-release.json appinstall-release.json.asc SHA256SUMS \
  abood-appinstall-1.10.4-1-any.pkg.tar.zst \
  abood-appinstall_1.10.4-1_all.deb \
  abood-appinstall-1.10.4-1.noarch.rpm \
  appinstall-1.10.4-portable.tar.gz

# 6. Verify the published assets and run the publication gate
python3 tools/verify_release_assets.py --directory . \
  --manifest appinstall-release.json --signature appinstall-release.json.asc \
  --tag v1.10.4 --source-commit <MERGE_COMMIT>
```

Then, and only then, create the v2.0.0 development branch from the published
v1.10.4 commit and begin M0/M1.
