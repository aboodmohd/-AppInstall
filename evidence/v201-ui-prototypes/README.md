# AppInstall v2.0.1 — Qt Quick prototype review captures

Offscreen Qt Quick (software renderer) captures of the three throwaway UI
directions in `prototypes/v201_ui/`. Demo data only; nothing is wired into
production behavior.

## View

Open `index.html` in a browser for a grouped gallery, or browse the PNGs
directly:

- `{a,b,c}-{review,installing,success,failure}-{dark,light}.png`
- `{a,b,c}-{review,failure}-details-{dark,light}.png` — expanded technical details

## Reproduce

```bash
QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software \
  python3 prototypes/v201_ui/run_prototype.py \
  --variant A --theme dark --stage review \
  --screenshot evidence/v201-ui-prototypes/a-review-dark.png
```

| Variant | Name | Size | Stage PNGs |
|---------|------|------|------------|
| A | Ember Split | 940 × 620 | split artwork rail + content pane |
| B | Halo Focus | 760 × 760 | centered column with halo progress ring |
| C | Studio Canvas | 1000 × 660 | hero band + control deck that expands upward |

## Scope / limitations

- Captures were produced offscreen with `QT_QUICK_BACKEND=software`; hardware
  rendering, physical KDE Wayland appearance and real window-manager behavior
  are **NOT TESTED** here.
- Prototypes keep all state in memory and do not read packages, modify the
  live installation, touch settings or change trust state.
- Awaiting owner visual approval; no production dialog has been replaced.
