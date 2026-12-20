# v2.0.1 M0 — Investigation findings and baseline

Branch `v2.0.1-development` from published v2.0.0 production commit
`4a2f36fb2f49e6673e552494d0e3adc0ad37a4e3`. No live-installation change
was made; every reproduction ran in disposable trees.

## 1. Duplicate AppInstall installations after v1.10.2/v1.10.3 upgrades

### How the three installation modes place files

| Mode | CLI | Desktop entry | Registration |
|---|---|---|---|
| Native package (install.sh → pacman/apt/dnf) | `/usr/bin/abood-appinstall` | `/usr/share/applications/io.github.aboodmohd.AppInstall.desktop`, `Exec=/usr/bin/abood-appinstall %F` | package database |
| Source/portable (install-user.sh → integration.py) | `~/.local/bin/abood-appinstall` | `~/.local/share/applications/io.github.aboodmohd.AppInstall.desktop`, `Exec` rewritten to the user launcher | `deployment.json` (format 2, per-file SHA-256) + `~/.local/bin` launcher with embedded `VERSION=` |
| Legacy v1.10.x leftovers | `~/.local/bin/appinstall-uninstall` (old name) | possibly stale `Exec=appinstall` generic names | pre-deployment registries |

### Root causes of the reported duplicates

1. **Native + source coexistence.** Both modes write a desktop file with
   the *same desktop-id* (`io.github.aboodmohd.AppInstall.desktop`) into
   different XDG scopes. KDE/gnome menu merge by desktop-id: the
   user-scope entry **shadows** the system entry. The menu shows one
   icon, but it launches whichever `Exec` the user copy records — often
   the older portable copy after a native upgrade. `install-user.sh`
   now refuses a second install when a native package is detected
   (unless interactively confirmed), but installs from the v1.10.2/v1.10.3
   era predate that guard, so upgraded machines keep the pair.
2. **Stale Exec targets.** If the user-scope copy survives while its
   `~/.local/bin/abood-appinstall` launcher is removed (partial uninstall,
   manual cleanup, or a failed source uninstall), the shadowing menu
   entry points at a missing executable — the "stale executable path"
   reports.
3. **Legacy names.** v1.10.x wrote `appinstall-uninstall` (renamed to
   `abood-appinstall-uninstall` in v1.10.3); old entries and service-menu
   files can linger.

### Reproduction (disposable fixtures)

`tests/test_duplicate_installation.py` reproduces every conflict with an
injected package-query runner and a disposable HOME:

- native (pacman 2.0.0) + source (1.10.3) → `duplicate-installation` +
  `shadowed-desktop-entry` conflicts;
- removed launcher with surviving entry → `stale-exec`;
- `appinstall-uninstall` → `legacy-uninstaller`;
- repeated source installs → still exactly one user entry (idempotent
  paths);
- clean single-mode install → healthy.

Detection lives in `installation_audit.py` (read-only by default).

## 2. KDE desktop shortcut symbolic-link overlays

Findings (documentation-level; no live desktop was manipulated):

- KDE Plasma's desktop containment treats `.desktop` files placed on the
  Desktop as *untrusted* until the user trusts them; the trust record is
  bound to the file's content hash. **Symbolic links are especially
  prone** to the trust overlay/link-icon treatment: the containment
  resolves the link target, and when the target changes or is outside
  the user's control, Plasma re-flags the file ("untrusted application"
  dialog / overlay badge).
- Regular, user-owned, non-world-writable `.desktop` files avoid the
  symlink path entirely; making them executable (`0755`) matches what
  Plasma expects for launchable desktop files.
- `kbuildsycoca` caches application-menu entries from XDG directories;
  regular files there are indexed normally.
- **Decision (M2):** create regular executable `.desktop` files (never
  symlinks) in the configured `XDG_DESKTOP_DIR` (read from
  `user-dirs.dirs`, so localized directory names work), record a content
  hash for ownership, and never touch KDE's global overlay/trust
  settings. Physical KDE trust behaviour stays an owner-verified row.

## 3. Existing install dialogs (before screenshots)

`tools/capture_v201_dialogs.py` renders every existing install dialog
offscreen in light and dark variants into `evidence/v201-before/`:

- `confirm.py` review: AppImage, Flatpakref, Flatpak bundle, Flatpakrepo,
  DEB, Arch, portable archive (7 formats × 2 themes)
- `container_ui.py --info` DEB/RPM container preview (2)
- `url_dialog.py` URL installer (2)
- `result_ui.py` success + failure windows (4)

22/22 captured successfully; all PNGs verified non-empty. These are the
"before" baseline for the M3/M4 redesign.

## 4. Baseline health

- Full suite at branch point: to be recorded in the M5 report.
- v2.0.0 performance baselines remain those frozen in
  `docs/V2_M10_BENCHMARKS.json` (CLI ~0.0056 s, idle CPU 0.1 %, idle RSS
  ~150 MiB dominated by the Qt baseline).
