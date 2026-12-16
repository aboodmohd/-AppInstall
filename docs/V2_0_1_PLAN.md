# AppInstall v2.0.1 — Desktop Reliability & UI Refresh (program plan)

Branch: `v2.0.1-development`, cut from the published v2.0.0 production
commit `4a2f36fb2f49e6673e552494d0e3adc0ad37a4e3` (merge of PR #103;
signed tag `v2.0.0`, sequence 101). The v2.0.0 release, its tag and its
assets are preserved unchanged; no merge into `main` and no publication
happens in this program.

## Milestones

| # | Deliverable | Acceptance |
|---|---|---|
| M0 | Investigation + baseline: duplicate-installation analysis, native/portable conflict reproduction, KDE symlink-overlay research, before-screenshots of every existing install dialog | Findings document + reproducible fixture tests + captured PNG evidence |
| M1 | Duplicate-installation prevention + safe migration | Detection of native/portable/legacy installs, outdated entries and stale Exec paths; ownership-verified migration with explicit confirmation; Doctor check; repeated installs create no duplicates; rollback preserved |
| M2 | Clean desktop shortcuts | Add/Remove Desktop Shortcut in My Apps; regular executable `.desktop` files (not symlinks); XDG desktop dir incl. localized names; no duplicates; never overwrite user-customized shortcuts |
| M3 | Modern installation confirmation UI | Redesigned `confirm.py` + shared styling: large icon, prominent name, grouped facts, collapsible details, visible security warnings, one primary Install / one Cancel, diagnostics access, native accent, light/dark, high-DPI, keyboard navigation; all safeguards retained |
| M4 | Installation progress & results | Redesigned progress/success/failure dialogs in the same system; real or indeterminate progress only; success only after verification; Open App + Done; actionable failures |
| M5 | Performance + regression | Startup/idle/memory measurements, PySide6+PyQt6, themes/scaling/long-names/missing-icons/small-screens, migration/shortcut/format tests, full suite + hosted workflows, before/after screenshots |

## Global constraints

- Python + Qt/QML retained; no Electron, no rewrite, no Rust.
- The v2.0.0 unified engine and signed-release security architecture are
  preserved; no confirmation, security, architecture or backend-selection
  safeguard is bypassed.
- Never remove unrelated AUR packages, user applications, containers,
  settings, launchers or trust state.
- The owner's live installation is never modified during testing; all
  destructive fixtures run in disposable HOME/XDG trees.
- Physical desktop rows stay NOT TESTED until the owner performs them.
- Stop at the final owner review gate.
