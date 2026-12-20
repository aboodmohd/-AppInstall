# Ember Split qualification

These are software-rendered Qt Quick captures, PySide6 6.12.1, offscreen
940 × 620, scale 1. [Index](index.json) pairs screenshots with fixture hashes.
Reproduce in disposable HOME/XDG with `python3 tools/capture_v201_dialogs.py evidence/v201-ember`.

| Review | Dark | Light |
|---|---|---|
| AppImage | [dark](AppImage-dark.png) | [light](AppImage-light.png) |
| Bundle | [dark](flatpak-dark.png) | [light](flatpak-light.png) |
| Reference | [dark](flatpakref-dark.png) | [light](flatpakref-light.png) |
| Repository | [dark](flatpakrepo-dark.png) | [light](flatpakrepo-light.png) |
| Debian | [dark](deb-dark.png) | [light](deb-light.png) |
| RPM | [dark](rpm-dark.png) | [light](rpm-light.png) |
| Arch zstd | [dark](pkg.tar.zst-dark.png) | [light](pkg.tar.zst-light.png) |
| Arch xz | [dark](pkg.tar.xz-dark.png) | [light](pkg.tar.xz-light.png) |
| gzip | [dark](tar.gz-dark.png) | [light](tar.gz-light.png) |
| xz | [dark](tar.xz-dark.png) | [light](tar.xz-light.png) |
| bzip2 | [dark](tar.bz2-dark.png) | [light](tar.bz2-light.png) |
| zstd | [dark](tar.zst-dark.png) | [light](tar.zst-light.png) |
| ZIP | [dark](zip-dark.png) | [light](zip-light.png) |
| Worker | [dark](progress-dark.png) | [light](progress-light.png) |
| Verified portable result | [dark](success-dark.png) | [light](success-light.png) |
| Missing identity | [dark](failure-dark.png) | [light](failure-light.png) |
| Expanded details | [dark](details-dark.png) | [light](details-light.png) |

The harness constructs review windows from parsed local fixture metadata, without
network enrichment. AppImage and DEB fixtures include AppInstall artwork. RPM uses
test headers and a cpio payload; the four-byte `.flatpak` is an extension-hint
negative fixture, not an installable bundle. The container progress shot holds a
real worker with a simulated backend. The success shot follows a disposable
portable install. The failure shot exercises the missing-identity verifier.
The matrix checks both CLI and engine detection and decline for every row.
Portable installs use actual extraction and launcher creation. Native commands,
containers and Flatpak mutations are doubles in local tests.

Compared with [A](../v201-ui-prototypes/a-review-dark.png), the AppImage
capture retains the 35% rail, glow, amber action, warning and typography.
Actual metadata adds strategy and architecture; the focus border is visible.
Physical KDE Wayland, GPU rendering, window management and real fractional
scaling are **NOT TESTED**.

## Offscreen cost

Exported `4a2f36fb2f49e6673e552494d0e3adc0ad37a4e3` versus
`becc19f879875f02c40e3b9f45221cbb871f9ff9` (before qualification fixes).
[Raw samples and deltas](dialogs.json). Five paired runs, alternating revision
order, four separate processes concurrently per revision. Process start to
first paint event completion, then ten seconds of process CPU and RSS. Progress
uses a blocked validation job. No screenshot delay or package installation.
The machine was shared with other tests; timings reflect contention. These
are not cold-boot measurements. Peak is ru_maxrss, idle RSS is /proc VmRSS;
Linux accounting can report small differences between those counters.

| Dialog | Paint ms old → new | Idle KiB old → new | Peak KiB old → new | CPU % old → new |
|---|---:|---:|---:|---:|
| Review | 594 → 1136 | 71292 → 116628 | 70928 → 116252 | 0.004 → 0.063 |
| Progress | 621 → 941 | 77596 → 110684 | 77384 → 110496 | 2.543 → 1.890 |
| Success | 590 → 1018 | 68132 → 114224 | 67896 → 113828 | 0.004 → 0.063 |
| Failure | 606 → 1091 | 68948 → 114300 | 68892 → 113852 | 0.004 → 0.060 |

All four dialogs regressed in first-paint latency and memory. Progress used
less CPU. Static dialogs stayed below 0.1% CPU. M0 populated manager results
([old](m0-base.json), [new](m0-candidate.json)): bytecode-cleared series median
1.147 → 2.584 s, warm 1.516 → 2.000 s, idle 150764 → 151704 KiB,
0.1 → 0.2% CPU. Load varied between series; no attribution to installer code.
