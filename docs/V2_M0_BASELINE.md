# AppInstall v2.0.0 — M0 Baseline (frozen v1.10.4 + measured performance + architecture audit)

Status: **M0 complete, awaiting owner acceptance.** No M1 work starts until
accepted. Branch: `v2.0.0-development`. Prepared: 2026-12-14, on the owner
CachyOS x86_64 host (Intel i5-5350U, 2c/4t, Python 3.14, PySide6/Qt6).
Governed by `docs/V2_MASTER_PLAN.md` §7–§8 honesty rules: cold and warm are
reported separately, memory as peak and idle, offscreen smoke is never
presented as interactive readiness, mocks never count as runtime evidence,
and NOT TESTED stays NOT TESTED with its reason.

## 1. Frozen published baseline (verified read-only, 2026-12-14)

| Item | Value |
|---|---|
| Published commit | `a105063ae07577ddfc8dde4f51231d3e6527d4ca` ("Merge release/v1.10.4: signed v1.10.4 release program") |
| Annotated tag object | `0d6c5f01dacfa092657c5913f6a63b1ea2ba26b6` (`v1.10.4` -> `a105063…`) |
| Tag signature | **Good signature**, EDDSA subkey `875AAC2AFFABA1FDEDE6CD5C8AD4AAB352E37396` of primary `CD608392ABEF4574601F4F49C0DB2D1FC75C80DE` ("AppInstall Release <release@localhost>", ultimate trust in owner keyring). Verified with `git tag -v v1.10.4`; the keyring was only read, never modified. |
| GitHub release | `v1.10.4`, published 2026-12-14T16:31:49Z, draft=no, prerelease=no |
| Manifest | `appinstall-release.json` schema 1, channel stable, **sequence 100**, source_commit `a105063…`, published_at 2026-12-14T15:56:31Z (signing time; GitHub publish followed at 16:31:49Z). Signature **Good** under the same subkey (`gpg --verify`). |
| Production build run | `49312629771` success at `a105063` (Fedora 44, pacman, portable, APT jobs + "Verify four release formats and one SHA256SUMS") |
| Publication gate run | `49332240045` success, attempt 1, verification-only, at `dcb7aa1` ("release: record signed v1.10.4 publication evidence", tip of `origin/release-evidence/v1.10.4`, descendant of `a105063`) |
| Pinned fingerprint (primary) | `CD608392ABEF4574601F4F49C0DB2D1FC75C80DE` in `release_manifest.py:28`, `install.sh:50`, `install-user.sh:8`, README.md, docs/TRUST.md, RELEASE_NOTES.md (unchanged by M0) |
| Local test suite at baseline | **1068 tests, OK (skipped=1), 76.1 s** — `python3 -m unittest discover -s tests` in an isolated HOME/XDG profile, exit 0. (v1.10.3 M0 recorded 893; the suite has grown.) |

### Release asset hashes (all seven, downloaded from the published release and re-hashed in M0)

| Asset | Bytes | SHA-256 |
|---|---:|---|
| `abood-appinstall-1.10.4-1-any.pkg.tar.zst` | 342,195 | `5a5f40ceff2930a0b6d5c79e5efe380f660ea7d8e76029b8dfbe529dc2e41739` |
| `abood-appinstall_1.10.4-1_all.deb` | 281,836 | `98266764bdbd5adb67143e679c1a3189db8a06b88f54140ef0bb7a09779bf31a` |
| `abood-appinstall-1.10.4-1.noarch.rpm` | 302,137 | `baffe197888fef5cf5d89727814baa64f74093be41f5ed5979a95a225b578723` |
| `appinstall-1.10.4-portable.tar.gz` | 312,423 | `626d25b5609e0891547e7091f832a411a24dad09a5a47ce85436fdcf275cc8c4` |
| `appinstall-release.json` | 1,133 | `c055a33fd53875ff168a6cfb827a2f7e0a73b86448564dceb7b58459e2f13d69` |
| `appinstall-release.json.asc` | 228 | `d3265086b69e7abc942b3661dc8c70a18be33b4b8d882ed19fd22d97692eab59` |
| `SHA256SUMS` | 411 | covers the four payloads above |

Independent checks in M0: `sha256sum -c SHA256SUMS` -> all 4 payloads **OK**;
recomputed hashes match the signed manifest byte-for-byte; manifest
`source_commit` equals the tagged commit. The published release, `main`
(still at `a105063`), signing keys, installed applications, containers and
production data were not modified — verification was read-only
(downloads to a disposable temp dir, `gpg --verify`, `du`).

### Publication-workflow PYTHONPATH correction (recorded for future release engineering)

The gate that passed (run `49332240045` at `dcb7aa1`) differs from the
baseline workflow by **exactly one line**: the evidence commit added job env

```yaml
PYTHONPATH: ${{ github.workspace }}
```

to `.github/workflows/publication-gate-v1.10.4.yml` (line 44 on the evidence
branch; the `a105063` baseline file does not have it). Reason: the gate runs
`python3 tools/verify_owner_tag.py` (and `verify_attestation.py`,
`verify_release_assets.py`), which do `import release_manifest` — a
**repo-root module** — with **no `sys.path` insert** (unlike the `tools/ci_*.py`
helpers, which insert the root themselves). Launched as `python3 tools/…`,
`sys.path[0]` is `tools/`, so the import fails unless the checkout root is on
`PYTHONPATH`. **Rule for future release engineering:** any job that runs
`tools/verify_*.py` must set `PYTHONPATH: ${{ github.workspace }}` (or the
scripts should grow the same parent-insert the `ci_*` tools use — M1 hygiene
candidate, not done in M0).

## 2. Measured performance baseline (M0 re-measurement, isolated profiles)

### Method (reproducible; harness to be committed in M1 Task 1)

- Worktree at `a105063` on `v2.0.0-development`; every measured run got a
  **fresh isolated profile** (`HOME`, `XDG_DATA_HOME`, `XDG_CONFIG_HOME`,
  `XDG_CACHE_HOME`, `XDG_STATE_HOME`, `APPINSTALL_APP_RUNTIME` under temp).
  Production data was never read by the app under test (`du` only for sizes).
- **Cold** = all `__pycache__` removed in the worktree + first run; **warm** =
  subsequent runs (5 per series). Note the cold *series* median therefore mixes
  one true-cold first run with regenerated-cache runs; both are reported.
- Wall = child wall time; peak RSS = `ru_maxrss` (KiB) of the direct child via a
  Python wrapper (no `/usr/bin/time` on this host). GUI runs:
  `QT_QPA_PLATFORM=offscreen`, `APPINSTALL_DISABLE_UPDATE_TIMER=1`, empty profile.
- Idle: offscreen GUI process, 8 s settle, `VmRSS` sampled twice 10 s apart,
  CPU from `/proc/<pid>/stat` utime+stime over the same 10 s.
- Imports: `python3 -X importtime` cumulative self+children, median of 3
  (first run after `__pycache__` clean).

### Results vs master-plan §2 (earlier same-day measurement) and §8 targets

| Metric | M0 measured (this host) | Master plan §2 earlier | Target | Verdict |
|---|---|---|---|---|
| CLI `appinstall --version` wall | cold median **0.0049 s** (0.0047–0.0079), warm median **0.0049 s** | 0.008–0.012 s | < 0.030 s | **PASS** |
| CLI peak RSS | median **12,544 KiB** (12.3 MiB), max 12,640 KiB | 12.3 MiB | < 15 MiB | **PASS** |
| QML `--smoke` wall (offscreen) | true-cold first run **1.923 s**; warm median **1.151 s** (1.147–1.180) | 1.217–2.532 s | interactive < 1 s | smoke improved; **interactive NOT MEASURED** (needs desktop session) |
| QML peak RSS (smoke) | median **143,436 KiB** (140.1 MiB), max 143,876 KiB | 145.0–147.7 MiB | idle < 100 MiB | peak exceeds idle target (see idle row) |
| QML idle RSS | **143,836 KiB (140.5 MiB)**, steady across both samples, 2 threads (offscreen, empty profile, timer off) | 149,908 KiB, 6 threads | < 100 MiB | **NOT MET** even empty-profile offscreen |
| Idle CPU | **0.1 %** over 10 s window (1 clock tick) | ~0.0 % observed | < 1 % | **PASS** (timer-disabled condition; see §3) |
| Module imports, cumulative median | manager_qml **447 ms**; manager **267 ms** (cold 364); repository_catalog **117 ms**; portable_update **142 ms**; update_engine **121 ms**; launch_monitor **86 ms**; release_manifest **74 ms** | manager 593 ms, catalog 598 ms, update 406 ms, launch_monitor 317 ms, portable 286 ms, manifest 132 ms | halved manager/catalog | M0 values are the M1 baseline (lower than §2's — different cache/profile conditions; §2 methodology unstated). Halving targets in M1 are computed from M0 medians. |

### Footprints and storage

| Item | Bytes | Method |
|---|---:|---|
| Tracked source (git ls-files) | 4,022,689 | sum of tracked file sizes |
| Worktree excl. `.git` | 4,944,747 | `du -sb` (includes regenerated `__pycache__`) |
| Portable archive compressed | 312,423 | release asset (305 KiB; target ≤ 250 KiB **not met**) |
| Portable installed (extracted tree) | 1,023,968 | `tar -xzf` to disposable temp |
| DEB payload (data.tar.xz extracted) | 1,083,345 | members extracted via bsdtar (no `dpkg-deb` on this Arch host) |
| RPM payload (extracted tree) | 1,077,435 | bsdtar extraction |
| Arch payload (extracted tree) | 1,098,653 | bsdtar extraction (incl. `.PKGINFO`/`.BUILDINFO`) |
| Runtime deps already on host (pacman Installed Size) | python 81.57 MiB; PySide6 53.95 MiB (package dir 51.3 MiB by `du`); qt6-base 68.84 MiB; qt6-declarative 137.25 MiB; qt6-svg 1.04 MiB; qt6-tools 22.73 MiB; xdg-utils 0.30 MiB; gnupg 11.16 MiB | `pacman -Qi` (read-only). Core runtime sum ≈ **342.7 MiB** of already-present system bytes |
| DEB/RPM dependency footprint | **NOT MEASURED** | no dpkg/apt/dnf size database on this Arch host; requires a disposable hosted env (M1/M10) |
| Isolated profile after one smoke run | 285,616 | `du -sb` of the throwaway profile |
| Owner device storage (read-only) | `~/.local/share/appinstall` 2,521,101,879 B (2.35 GiB); cache 946,105 B; state 154,116 B. Podman: images 4.813 GB (11 total, 2 active), containers 2.404 GB (3, 0 active), volumes 0 B | `du` + `podman system df`; nothing pruned or touched |

## 3. Architecture audit (measurable bottlenecks)

15,405 lines across 32 root Python modules (largest: `manager_qml.py` 2,603,
`manager.py` 2,077, `launch_monitor.py` 1,261, `container_backend.py` 1,014,
`release_manifest.py` 836, `url_install.py` 785, `portable_update.py` 609) —
matches master plan §3.

- **Heavy unconditional imports (primary startup cost).** `manager_qml.py`
  imports at module top, before `main()`: `qt_compat` (QtCore+QtGui+QtWidgets,
  `qt_compat.py:3`), PySide6 `QtQml`/`QtQuick` (line 25), then 11 sibling
  modules (lines 36–46: `manager`, `settings`, `flathub_catalog`,
  `repository_catalog`, `catalog_metadata`, `catalog_artwork`,
  `catalog_browse`, `update_engine`, `install_mode`,
  `repository_upgrades`, `appimage_updates`). Measured cumulative import of
  `manager_qml` is **447 ms median** — paid even by `--smoke` and by any
  early-exit path. `manager.py` unconditionally imports `container_backend`,
  `launch_monitor`, `diagnostics_core` (lines 25–27); `repository_catalog.py`
  imports `container_backend` + urllib stack at top (lines 9–19).
- **Two manager implementations.** `manager.py` (widgets, 2,077 lines, 80
  methods) and `manager_qml.py` (bridge, 2,603 lines, 159 methods) measured
  method-name overlap is only **12 names** — the QML bridge *reuses* manager
  entry points by design (module docstring), so the cost is not wholesale
  duplicated logic but **double QtWidgets import surface + two lifecycles to
  keep in parity**, both importing the full backend chain eagerly.
- **Background work inventory.** Update timers in `manager_qml.py`
  (`QTimer` timeout :914, single-shot+periodic update timer :925–926,
  disable via `APPINSTALL_DISABLE_UPDATE_TIMER` — the exact condition under
  which M0 idle CPU 0.1 % was measured; timer-enabled idle is **not** measured
  here and must be in M1). `launch_monitor.py` spawns a daemon reader thread
  (:817). `repository_catalog.py` already uses a **bounded**
  `ThreadPoolExecutor(max_workers=4)` for icon lookups (:411) — the pattern
  M1 generalizes. No `time.sleep` found in the GUI modules audited.
- **Blocking-operation risks.** `subprocess.Popen/run` sites in
  `manager_qml.py` (:2197, :2459); catalog network work via urllib in
  `repository_catalog`/`flathub_catalog`/`catalog_artwork`. Icon decoding
  *does* exist on one path (`QImageReader`, `catalog_artwork.py:170`) — the
  master-plan debt "icon bytes trusted without decoding" applies to the other
  paths; M1 Task 4 audits every icon path with a decode-or-fallback rule.
- **Staging/cache debt (carried, not newly measured):** RAM-backed `/tmp`
  staging and cache retention are governed by documentation, not enforced
  checks (master plan §3). M0 adds one datum: a fresh isolated profile grows
  to only 285,616 B after a smoke run; production storage risk concentrates
  in the owner profile (2.35 GiB under `~/.local/share/appinstall`, read-only
  measured), which M1 must not touch while measuring.

## 4. v1.10.4 limitations carried into v2 (statuses unchanged by M0)

From master plan §7b, carried verbatim in substance — M0's local suite pass
(1068 tests) does **not** change any of these physical-acceptance statuses:

1. Installation preview may show filename/generic icon when preview metadata
   extraction fails; installed app shows correct name/icon. (M3)
2. Short-lived CLI probes can show inventory dates/versions as `unknown`. (M3)
3. Launch monitor reports `detached_or_exited_unverified` for non-terminal
   launches by design. (Wording: M5)
4. Managed Flatpak installs from CLI need the graphical confirmation flow;
   a headless attempt timed out with no state change. (M7)
5. Managed AppImage updates: upstream updater proven; AppInstall-managed
   transactions are an M7 deliverable.
6. Dolphin dispatch: intermittent, undiagnosed; never closed by rerun.

From `docs/M4_ACCEPTANCE_REPORT.md` (NOT TESTED there, still NOT TESTED here):
interactive startup (requires desktop session), owner-physical DEB/RPM/Flatpak
installs, visual icon appearance, and end-to-end AppInstall-managed AppImage
update. M0 used offscreen/isolated methods only, per §8.

## 5. M1 handoff

Concrete M1 tasks, benchmarks and acceptance criteria are defined in
`docs/V2_M1_PLAN.md`. M0 acceptance = owner review of this baseline.
Nothing in M1 starts until accepted; no merge to `main`, no intermediate
release.
