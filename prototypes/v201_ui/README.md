# AppInstall v2.0.1 — Qt Quick UI direction prototypes

**Status: throwaway review prototypes. Not wired into production, not shipped in
the AppInstall payload, and not a release candidate.** These exist so the visual
direction for the v2.0.1 installation UI can be chosen before any production
dialog is replaced. All data shown is demo data; nothing here reads packages,
installs files, touches the owner's live installation or changes trust state.

The earlier Qt Widgets redesign (M3/M4, `confirm.py` / `result_ui.py` and
`ui_style.py`) was rejected as still reading as a traditional Qt utility. The
three prototypes below rebuild the presentation from scratch in Qt Quick/QML,
outside the production source tree.

## Directions

| Variant | Name | Default size | Composition | Interaction idea |
|---------|------|--------------|-------------|------------------|
| **A** | Ember Split | 940 × 620 | Split-pane: a quiet artwork rail on the left (large app artwork, ambient glow, name, version, source path) beside a wide content pane on the right. | Metadata sits inline as three compact columns; actions live in a right-aligned footer row. Installing swaps the right pane to a vertical checklist with one continuous progress line. |
| **B** | Halo Focus | 760 × 760 | Tall, centered single column. A large halo ring around the artwork carries progress and outcome state (amber while installing, green check on success, partial red arc on failure). | Everything — identity, trust note, disclosure, actions — stacks in one centered column. The ring is the only progress indicator; no separate bar. |
| **C** | Studio Canvas | 1000 × 660 | Two-tier poster + control deck: app identity is staged as a wide hero band on top; a tonal control deck sits below and **rises upward** when technical details or failure details expand. | Actions and metadata live in the deck's right rail; installing swaps the deck to a segmented four-step rail with a large percent readout. |

Shared visual decisions across all three: near-black/graphite dark surfaces and
warm off-white/paper light surfaces, one amber accent (`#E9A65E` dark /
`#B5621C` light), Adwaita Sans/Mono typography, minimal 1 px hairlines, custom
drawn buttons and focus rings (no stock Qt Widgets controls), subtle
transform/opacity transitions between review → installing → success/failure.

## Run interactively

Requires PySide6 (preferred) or PyQt6 with Qt Quick installed.

```bash
python3 prototypes/v201_ui/run_prototype.py                      # A, dark/auto, review
python3 prototypes/v201_ui/run_prototype.py --variant B --theme light
python3 prototypes/v201_ui/run_prototype.py --variant C --stage failure --details
```

The runner uses the native window and hardware Qt Quick scene graph when a
display is available, and falls back to the Qt Quick software renderer with an
offscreen platform when headless (or pass `--software` to force the fallback).

- **← / →** or **1 / 2 / 3** — switch prototype (the window resizes per prototype)
- **T** — toggle dark / light theme
- **F** — preview the failure state
- The floating switcher bar is prototype-only UI, hidden in screenshots;
  `--keep-switcher` keeps it visible for a capture.
- Prototype controls are live in demo state only: Install plays an in-memory
  progress animation into the success state; Cancel returns to review; Done
  returns to review; Retry restarts the animation. Cancel / Done / Diagnostics
  do not close or run anything real.

## Deterministic screenshots

```bash
QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software \
  python3 prototypes/v201_ui/run_prototype.py \
  --variant A --theme dark --stage review \
  --screenshot evidence/v201-ui-prototypes/a-review-dark.png
```

Options: `--variant A|B|C`, `--theme auto|dark|light`,
`--stage review|installing|success|failure`, `--details` (expanded
technical details), `--width` / `--height` overrides, `--keep-switcher`.

The committed review set is in `evidence/v201-ui-prototypes/` (36 PNGs:
3 variants × 4 stages × dark/light, plus review/failure with details expanded
in both themes) with a gallery at `evidence/v201-ui-prototypes/index.html`.

## Files

- `PrototypeA.qml`, `PrototypeB.qml`, `PrototypeC.qml` — the three directions
- `PrototypeShell.qml` — review shell: variant loader, theme/stage wiring, floating switcher
- `run_prototype.py` — interactive runner and offscreen screenshot CLI
- `Glow.qml` — Canvas radial glow used by the prototypes
- `assets/lumen.png` — original demo application artwork rendered to PNG for the
  fictional app "Lumen"

## Verification status

- Offscreen software-renderer captures for all variants/stages/themes completed;
  no Qt warnings were emitted for any variant/stage (checked with a message
  handler).
- Interactive flow logic was exercised offscreen: installing progresses and
  transitions to success, variant switching resizes the window and resets to
  review, theme/details bindings propagate.
- **NOT TESTED:** physical KDE Plasma Wayland appearance, window-manager
  placement, high-DPI/fractional scaling on a real session, screen-reader
  output, and pointer/keyboard interaction on real hardware. These prototypes
  are not connected to Python installation backends, exit-code contracts,
  security checks or production confirmation requirements.

## Decision requested

Pick one direction (or name elements to combine) before production work starts.
After approval, the chosen direction would replace the v2.0.1 installation
dialogs while preserving every backend, security check, confirmation gate and
exit-code contract. No merge, tag, signing or publication is proposed here.
