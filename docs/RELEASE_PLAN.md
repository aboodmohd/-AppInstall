# AppInstall v1.10.4 / v1.11.0 Release Plan (owner-amended)

Baseline: v1.10.3 at `8eebd04f4a755867f59913e39c8315ed6609ab70`.
Status: M0 complete; M1–M10 require owner approval, one milestone at a time.

## Governing principles

- CachyOS KDE Plasma is the primary development and acceptance platform; other supported distributions and x64/ARM64 remain compatible.
- Preserve the Premium QML UI design, application independence, existing security protections, and working backend components.
- One milestone at a time; owner approval before advancing.
- Genuine runtime evidence over test counts; no arbitrary test-count target.
- No live system changes, package installs, merges, tags or releases without approval.

## v1.10.4

### M1 — Real KDE Plasma desktop acceptance (next up)
- Non-destructive checks on the owner's live CachyOS KDE session; destructive checks only in disposable hosted environments.
- Matrix: Breeze Light/Dark, 100/125/150/200% scaling, Wayland/XWayland, X11 where supported, KRunner, Dolphin, application menus, taskbar grouping, notifications, accessibility, suspend/resume, reboot.
- Deliverables: `tools/ci_desktop_acceptance_kde.sh` + probe log template, `docs/KDE_PLASMA_ACCEPTANCE.md`, deterministic regressions where possible.
- No settings changes or package installs on the live system without approval.

### M2 — FUSE compatibility and verified extracted fallback
- Passive capability detection (device, fusermount, kernel fs, userns mount test) strictly separated from genuine runtime execution testing.
- Never execute untrusted AppImages for preview or detection.
- Standalone applications keep working strategies after AppInstall removal; no dependency on `launch_monitor.py` or other manager-owned modules.
- Verify both genuine FUSE execution and extracted fallback; never silently install dependencies, alter kernel permissions, or mask unrelated crashes.

### M3 — Release trust
- Trust model designed and approved before implementation: owner-controlled signing, signed `SHA256SUMS`, signed tags, pinned public keys, GitHub build attestations.
- Authenticate version, expected filenames and hashes; defend against downgrade, replay, wrong key, missing signature, invalid attestation.
- No general signature bypass in normal install/update paths; a separate documented migration procedure covers historical unsigned releases.
- Key rotation, revocation and initial trust bootstrap documented.
- Production signing keys remain exclusively under owner control; no agent access.

### M4 — Release notes, runtime acceptance, independent security review
- User-friendly notes reviewed against evidence; acceptance runbook; independent review closed.

## v1.11.0

### M5 — Read-only health engine
- Scans never start containers, launch apps, install dependencies, change permissions, write registries, or repair.
- A stopped container whose internals cannot be inspected without starting it is reported as *unverified*.
- Bounded, deterministic, redacted reports with a versioned schema.

### M6 — CLI diagnostics and repair
Final contract to be approved before implementation:

```
abood-appinstall doctor
abood-appinstall doctor --json
abood-appinstall doctor --app ID
abood-appinstall repair --check
abood-appinstall repair --dry-run
abood-appinstall repair --app ID
abood-appinstall repair --journal
abood-appinstall repair --report
```

Existing CLI flags remain backward compatible.

### M7 — Verified transactional recovery
- Transactional recovery foundation lands before any mutating CLI repair.
- Lock ordering across existing production entry points verified before new locks are added.
- Repairs classified as reversible file repairs, external package-manager operations, or unverifiable; external operations are never claimed reversible unless demonstrated.
- User confirmation never bypasses ownership, integrity, or safety checks.
- Quarantined evidence and backups preserved.

### M8 — Graphical Repair Center
- Integrated into the existing Premium QML interface: system health, per-app diagnostics, repairable and blocked issues, plan previews, progress, history, exportable reports.
- Expensive scans asynchronous and non-blocking; same verified repair backend as the CLI.
- My Apps, Discover and Updates are not redesigned.

### M9 — Independent adversarial testing
### M10 — Final desktop, runtime and release acceptance

## Acceptance matrix (M0 baseline)

| Area | Baseline evidence | v1.10.4 target | v1.11.0 target |
|---|---|---|---|
| Unit/integration tests | 893 passed, 1 skipped | Keep green + targeted additions | Keep green + targeted additions |
| GitHub checks | 40/40 at `8eebd04` | 40/40 + new desktop/signing gates | 40/40 + repair gates |
| Plasma acceptance | Not automated | Physical CachyOS KDE matrix | Repeat |
| FUSE | No probe | Verified probe + both strategies | Reuse in health engine |
| Signing | None | Signed tag/sums/attestations, pinned key | Enforced end to end |
| Health/repair | Per-launch only | — | Read-only engine, CLI, GUI, transactional repair |
| ARM64 | Hosted CI | Preserve | Preserve |


## Mandatory M4 release acceptance (owner-operated, physical device)

The owner performs final desktop acceptance on the physical CachyOS KDE
device. A disposable VM is **not** required. The exact procedure, approval
gates, backup/restoration, disk checks and result table are in
[M4_OWNER_ACCEPTANCE.md](M4_OWNER_ACCEPTANCE.md).

These rows carry forward from M1 and are recorded as PASS, FAIL or NOT TESTED:

- genuine application installation and removal through AppImage, Flatpak preview, DEB, RPM, Discover and URL;
- application independence after manager removal;
- fractional scaling 100/125/150/200 %;
- Breeze Light and Dark;
- suspend/resume;
- logout/login;
- reboot persistence;
- desktop integration (Dolphin, KRunner, taskbar, menus).

Destructive transaction recovery and rollback are tested only in disposable
hosted environments. Until the owner returns the completed table, M4 acceptance
is pending, not failed.

## M0 acceptance checklist

- [x] Exact v1.10.3 baseline verified (commit, tag, release assets, 40/40 checks, 893 tests)
- [x] Architecture, schemas, ownership boundaries and lock ordering documented
- [x] Reusable FUSE/diagnostics/repair/transaction functionality identified
- [x] Live CachyOS KDE environment recorded read-only
- [x] Acceptance matrix established
- [x] Owner amendments incorporated
- [x] Branch `release/v1.10.4` prepared

No production behavior changes were made in M0.

## Platform policy: CachyOS-first

CachyOS KDE Plasma is the primary development, optimization and
release-acceptance platform from v1.10.4 onward. Cross-distribution support
(Debian, Ubuntu, Mint, Fedora, Arch) and native ARM64 remain supported and keep
their hosted regression gates. Upstream compatibility references and
requirements are recorded in [UPSTREAM_COMPATIBILITY.md](UPSTREAM_COMPATIBILITY.md).

## Future release roadmap

> The v1.10.5, v1.11.0, v1.12.0 and v2.0.0 plans are consolidated into the
> AppInstall v2.0.0 program in [V2_MASTER_PLAN.md](V2_MASTER_PLAN.md), pending
> owner approval. The entries below are retained as the milestone history.


- **v1.10.4 (current):** signed releases, trust recovery, production key
  pinned, genuine ARM64 FUSE and AppImage update qualification. Pending: the
  owner-operated physical desktop matrix.
- **v1.10.5:** performance and footprint pass against the recorded baselines
  (CLI 0.006-0.026 s / 12.3 MiB peak; offscreen QML smoke 1.1-2.8 s /
  145-148 MiB peak, ~146 MiB idle; portable archive ~312 KB), plus improved
  malformed application-icon validation: independently decode supplied images,
  never trust an icon blindly, and keep showing a fallback without crashing.
- **v1.11.0 (recovery):** recovery and lifecycle hardening across interrupted
  installs, updates and uninstalls, building on the M3 trust recovery work.
- **v1.12.0 (Universal Format Expansion):** wider package-format support
  without weakening the verification or ownership boundaries.
- **v2.0.0 (Universal Linux Installer):** the distribution-neutral installer
  vision, with CachyOS KDE as the primary acceptance platform.
- **Near term:** CachyOS-first desktop integration polish (Dolphin, KRunner,
  menu, taskbar) informed by the owner acceptance results.
- **Ongoing gates:** Debian 13, Ubuntu 24.04/26.04, Mint 22, Fedora 44, Arch
  and native ARM64 workflows stay required for every release.
- **Investigation:** Dolphin MIME dispatch remains intermittent and
  undiagnosed; it is closed only by reproducible evidence, never by a passing
  rerun.
- **Storage management backlog (v1.10.5, not yet implemented):**
  detect RAM-backed `/tmp` and default bulky work to disk-backed storage;
  surface container and package-cache usage in the manager with explicit,
  never-automatic pruning; delete candidate archives after install; bound
  retained recovery evidence and launch logs.

- **Long term:** keep upstream compatibility review current against
  docs/UPSTREAM_COMPATIBILITY.md, and expand the desktop matrix as the owner
  performs it.
