#!/usr/bin/env python3
"""Run the throwaway v2.0.1 Qt Quick UI prototypes.

Interactive review:
    python3 prototypes/v201_ui/run_prototype.py
    python3 prototypes/v201_ui/run_prototype.py --variant B --theme light

Deterministic review capture (offscreen, software Qt Quick renderer):
    python3 prototypes/v201_ui/run_prototype.py \
        --variant A --theme dark --stage installing --screenshot /tmp/a.png

Keys: Left/Right or 1/2/3 switch prototype, T toggles theme, F previews the
failure state. The floating bar is prototype-only and hidden in screenshots.

This runner does not touch the real installer: Install/Cancel both operate on
in-memory demo state only, and no package file is read or executed.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SHELL_QML = HERE / "PrototypeShell.qml"
STAGES = ("review", "installing", "success", "failure")


def _load_qt():
    try:
        from PySide6 import QtCore, QtGui, QtQuick  # type: ignore
        return QtCore, QtGui, QtQuick
    except ModuleNotFoundError as error:
        if error.name != "PySide6":
            raise
        from PyQt6 import QtCore, QtGui, QtQuick  # type: ignore
        return QtCore, QtGui, QtQuick


def _parse_args(argv):
    parser = argparse.ArgumentParser(
        description="AppInstall v2.0.1 throwaway Qt Quick UI prototype runner")
    parser.add_argument("--variant", choices=["A", "B", "C"], default="A",
                        help="Prototype to open (default: A, Ember Split)")
    parser.add_argument("--theme", choices=["auto", "dark", "light"],
                        default="auto",
                        help="Theme; auto follows the desktop color scheme")
    parser.add_argument("--stage", choices=STAGES, default="review",
                        help="Initial flow stage (useful for visual review)")
    parser.add_argument("--screenshot", metavar="PNG",
                        help="Render one clean frame to PNG and exit")
    parser.add_argument("--software", action="store_true",
                        help="Force the Qt Quick software renderer fallback")
    parser.add_argument("--width", type=int,
                        help="Override window width")
    parser.add_argument("--height", type=int,
                        help="Override window height")
    parser.add_argument("--keep-switcher", action="store_true",
                        help="Keep the prototype switcher visible in a screenshot")
    parser.add_argument("--details", action="store_true",
                        help="Start with the technical details disclosure expanded")
    return parser.parse_args(argv)


def main(argv=None):
    args = _parse_args(sys.argv[1:] if argv is None else argv)

    # Use the real native window + hardware Qt Quick scene graph for local
    # review. Headless/offscreen runs and --software explicitly use Qt Quick's
    # software backend so screenshots still render without a GPU.
    if not os.environ.get("QT_QPA_PLATFORM") and not (
            os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
    offscreen = os.environ.get("QT_QPA_PLATFORM", "").split(":")[0] in (
        "offscreen", "minimal", "vnc")
    if (args.software or offscreen) and "QT_QUICK_BACKEND" not in os.environ:
        os.environ["QT_QUICK_BACKEND"] = "software"

    QtCore, QtGui, QtQuick = _load_qt()
    app = QtGui.QGuiApplication(sys.argv[:1])
    app.setApplicationName("AppInstall UI Prototype")
    app.setApplicationDisplayName("AppInstall UI Prototype")

    dark = True
    if args.theme == "light":
        dark = False
    elif args.theme == "auto":
        try:
            scheme = app.styleHints().colorScheme()
            dark = scheme != QtCore.Qt.ColorScheme.Light
        except Exception:
            dark = True

    view = QtQuick.QQuickView()
    view.setResizeMode(QtQuick.QQuickView.ResizeMode.SizeRootObjectToView)
    view.setTitle("AppInstall — UI Prototype")
    view.setSource(QtCore.QUrl.fromLocalFile(str(SHELL_QML)))
    root = view.rootObject()
    if root is None:
        for error in view.errors():
            print(error.toString(), file=sys.stderr)
        return 1

    # Apply the requested variant/theme/stage before the window is shown so
    # the first frame is already the reviewed state (no initial flicker).
    root.setProperty("dark", dark)
    root.setProperty("variant", args.variant)
    raw_variants = root.property("variants")
    if hasattr(raw_variants, "toVariant"):
        raw_variants = raw_variants.toVariant()
    spec = raw_variants[args.variant]
    width = args.width or int(spec["w"])
    height = args.height or int(spec["h"])
    root.setProperty("snapshotMode", bool(args.screenshot))
    root.setProperty("showSwitcher",
                     bool(args.screenshot and args.keep_switcher))
    root.setProperty("detailsOpen", bool(args.details))
    root.setProperty("stage", args.stage)
    view.resize(width, height)
    view.setMinimumSize(QtCore.QSize(int(spec["minW"]), int(spec["minH"])))

    def on_variant_changed():
        # Interactive switching swaps between prototypes with different native
        # window sizes; keep the review window sized for the active prototype.
        if args.screenshot:
            return
        active = root.property("variant")
        active_spec = root.property("variants")
        if hasattr(active_spec, "toVariant"):
            active_spec = active_spec.toVariant()
        active_spec = active_spec.get(str(active), spec)
        w = args.width or int(active_spec["w"])
        h = args.height or int(active_spec["h"])
        view.setMinimumSize(QtCore.QSize(int(active_spec["minW"]),
                                        int(active_spec["minH"])))
        view.resize(w, h)

    try:
        root.variantChanged.connect(on_variant_changed)
    except Exception:
        pass
    view.show()

    def scene_error(*_args):
        print("Qt Quick scene graph error; retry with --software", file=sys.stderr)

    try:
        view.sceneGraphError.connect(scene_error)
    except Exception:
        pass

    if args.screenshot:
        out = Path(args.screenshot).expanduser().resolve()
        out.parent.mkdir(parents=True, exist_ok=True)

        def grab():
            image = view.grabWindow()
            if image.isNull():
                print("ERROR: Qt Quick returned a null image", file=sys.stderr)
                app.exit(1)
                return
            if not image.save(str(out)):
                print(f"ERROR: could not write {out}", file=sys.stderr)
                app.exit(1)
                return
            print(f"saved {out} ({image.width()}×{image.height()})")
            app.quit()

        QtCore.QTimer.singleShot(1200, grab)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
