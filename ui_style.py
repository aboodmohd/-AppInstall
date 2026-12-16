"""Shared visual theme for AppInstall dialogs. Follows the system palette."""
import os

from qt_compat import QtCore, QtGui
import settings
QColor = QtGui.QColor
QPalette = QtGui.QPalette

# Captured on the first apply_theme call so 'auto' can restore the exact
# palette and style the application started with.
_native = None


def accent(widget):
    color = widget.palette().color(QPalette.ColorRole.Highlight)
    if not color.isValid() or color.alpha() == 0:
        return QColor('#2980b9')
    return color


def primary_button_stylesheet(widget):
    """Rounded, accent-filled style for the main action; derived from the system palette."""
    color = accent(widget)
    red, green, blue = color.red(), color.green(), color.blue()
    luminance = 0.299*red + 0.587*green + 0.114*blue
    text = '#14181d' if luminance > 150 else '#ffffff'
    hover = QColor(max(red-18 if red > 18 else red, 0), max(green-18 if green > 18 else green, 0), max(blue-18 if blue > 18 else blue, 0)).name()
    pressed = QColor(min(red+18, 255), min(green+18, 255), min(blue+18, 255)).name()
    return f"""
    QPushButton#primary {{
        background-color: {color.name()};
        color: {text};
        border: none;
        border-radius: 8px;
        padding: 9px 24px;
        font-size: 14px;
        font-weight: 600;
    }}
    QPushButton#primary:hover {{ background-color: {hover}; }}
    QPushButton#primary:pressed {{ background-color: {pressed}; }}
    QPushButton#primary:disabled {{ background-color: palette(mid); color: palette(disabled-text); }}
    """


def _dark_palette():
    palette = QPalette()
    window = QColor(49, 54, 59)
    surface = QColor(42, 46, 50)
    text = QColor(239, 240, 241)
    disabled = QColor(120, 124, 130)
    for role, color in ((QPalette.ColorRole.Window, window),
                        (QPalette.ColorRole.WindowText, text),
                        (QPalette.ColorRole.Base, surface),
                        (QPalette.ColorRole.AlternateBase, window),
                        (QPalette.ColorRole.ToolTipBase, text),
                        (QPalette.ColorRole.ToolTipText, text),
                        (QPalette.ColorRole.Text, text),
                        (QPalette.ColorRole.Button, surface),
                        (QPalette.ColorRole.ButtonText, text),
                        (QPalette.ColorRole.BrightText, QColor(255, 96, 96)),
                        (QPalette.ColorRole.Link, QColor(61, 174, 233)),
                        (QPalette.ColorRole.Highlight, QColor(61, 174, 233)),
                        (QPalette.ColorRole.HighlightedText, QColor(20, 24, 29))):
        palette.setColor(QPalette.ColorGroup.Active, role, color)
        palette.setColor(QPalette.ColorGroup.Inactive, role, color)
    for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.ButtonText, QPalette.ColorRole.Text):
        palette.setColor(QPalette.ColorGroup.Disabled, role, disabled)
    return palette


def _light_palette():
    palette = QPalette()
    window = QColor(245, 246, 248)
    surface = QColor(255, 255, 255)
    text = QColor(28, 32, 36)
    disabled = QColor(130, 134, 140)
    for role, color in ((QPalette.ColorRole.Window, window),
                        (QPalette.ColorRole.WindowText, text),
                        (QPalette.ColorRole.Base, surface),
                        (QPalette.ColorRole.AlternateBase, window),
                        (QPalette.ColorRole.ToolTipBase, text),
                        (QPalette.ColorRole.ToolTipText, text),
                        (QPalette.ColorRole.Text, text),
                        (QPalette.ColorRole.Button, surface),
                        (QPalette.ColorRole.ButtonText, text),
                        (QPalette.ColorRole.BrightText, QColor(178, 32, 32)),
                        (QPalette.ColorRole.Link, QColor(41, 128, 185)),
                        (QPalette.ColorRole.Highlight, QColor(41, 128, 185)),
                        (QPalette.ColorRole.HighlightedText, QColor(255, 255, 255))):
        palette.setColor(QPalette.ColorGroup.Active, role, color)
        palette.setColor(QPalette.ColorGroup.Inactive, role, color)
    for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.ButtonText, QPalette.ColorRole.Text):
        palette.setColor(QPalette.ColorGroup.Disabled, role, disabled)
    return palette


def apply_theme(app, theme):
    """Apply 'auto', 'light' or 'dark' to a running QApplication.

    'auto' restores the palette and style captured on the first call; 'light'
    and 'dark' force Fusion with an explicit palette so the appearance is
    deterministic on any system theme.
    """
    global _native
    if theme not in ('light', 'dark'):
        theme = 'auto'
    if _native is None:
        _native = (app.style().objectName(), QPalette(app.palette()))
    if theme == 'auto':
        app.setStyle(_native[0])
        app.setPalette(QPalette(_native[1]))
    else:
        app.setStyle('Fusion')
        app.setPalette(_dark_palette() if theme == 'dark' else _light_palette())


def maybe_dark(app):
    """APPINSTALL_UI_DARK=1 forces dark (test/CI override); otherwise the
    saved theme setting applies, falling back to native detection."""
    if os.environ.get('APPINSTALL_UI_DARK') == '1':
        apply_theme(app, 'dark')
        return
    try:
        theme = settings.read().get('theme', 'auto')
    except Exception:
        theme = 'auto'
    apply_theme(app, theme)


def ghost_button_stylesheet(widget):
    """Subtle secondary-action style; uses the system palette for contrast."""
    return """
    QPushButton#ghost, QPlainTextEdit, QPushButton[flat="false"] {
        border-radius: 8px;
        padding: 9px 20px;
    }
    QPushButton#ghost {
        background: palette(button);
        border: 1px solid palette(mid);
    }
    QPushButton#ghost:hover { border-color: palette(highlight); }
    QPlainTextEdit#hidden-logs { font-family: monospace; }
    """


# ── v2.0.1 design system (M3) ─────────────────────────────────────────────
# Shared building blocks for the redesigned install dialogs: surface cards,
# metadata chips, security warning banners and section labels. Everything
# derives from the live palette, so the native system accent (never a fixed
# purple) drives highlights and the light/dark variants stay consistent.

def _palette_rgb(widget):
    palette = widget.palette()
    return (palette.color(QPalette.ColorRole.Window),
            palette.color(QPalette.ColorRole.Text),
            accent(widget))


def _luminance(color):
    return 0.299 * color.red() + 0.587 * color.green() + 0.114 * color.blue()


def card_stylesheet(widget):
    """Soft raised surface for grouped information blocks."""
    window, _text, _accent = _palette_rgb(widget)
    border = window.darker(115) if _luminance(window) > 128 else window.lighter(125)
    return f"""
    QFrame#detailCard, QFrame#resultCard {{
        background-color: palette(base);
        border: 1px solid {border.name()};
        border-radius: 12px;
    }}
    """


def chip_stylesheet(widget):
    """Small rounded metadata pill (format, size)."""
    _window, _text, highlight = _palette_rgb(widget)
    return f"""
    QLabel#chip {{
        background-color: palette(alternate-base);
        border: 1px solid palette(mid);
        border-radius: 10px;
        padding: 3px 10px;
        font-size: 11pt;
        color: palette(window-text);
    }}
    """


def warning_banner_stylesheet(widget):
    """Clearly visible security warning, amber in both themes (never purple).

    The banner keeps palette(window-text) for its body text so the KDE dark
    contrast regression (palette(mid) invisibility) stays fixed.
    """
    window, _text, _accent = _palette_rgb(widget)
    light = _luminance(window) > 128
    if light:
        background = '#fdf3d7'
        border = '#e6c66a'
        icon = '#8a6d1a'
    else:
        background = '#3a3220'
        border = '#7a6a33'
        icon = '#e8c56a'
    return f"""
    QFrame#warningBanner {{
        background-color: {background};
        border: 1px solid {border};
        border-left: 4px solid {icon};
        border-radius: 10px;
    }}
    QFrame#warningBanner QLabel {{
        background: transparent;
        border: none;
        color: palette(window-text);
    }}
    """


def section_label_stylesheet(widget):
    """Small uppercase section heading used inside cards."""
    return """
    QLabel#sectionLabel {
        font-size: 10pt;
        font-weight: 700;
        letter-spacing: 0.4px;
        color: palette(window-text);
    }
    """


def detail_toggle_stylesheet(widget):
    """Flat collapsible-details toggle."""
    return """
    QToolButton#detailToggle {
        border: none;
        background: transparent;
        text-align: left;
        padding: 4px 2px;
        color: palette(window-text);
        font-weight: 600;
    }
    QToolButton#detailToggle:hover { color: palette(highlight); }
    """


def design_stylesheet(widget):
    """Combined stylesheet for the redesigned dialogs."""
    return (card_stylesheet(widget) + chip_stylesheet(widget) +
            warning_banner_stylesheet(widget) + section_label_stylesheet(widget) +
            detail_toggle_stylesheet(widget))


def letter_tile_pixmap(name, size=96):
    """Deterministic fallback icon tile when no real icon is available."""
    pixmap = QtGui.QPixmap(size, size)
    pixmap.fill(QtCore.Qt.GlobalColor.transparent)
    painter = QtGui.QPainter(pixmap)
    painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    painter.setPen(QtCore.Qt.PenStyle.NoPen)
    painter.setBrush(QColor('#3d7ea6'))
    painter.drawRoundedRect(0, 0, size, size, size * 0.22, size * 0.22)
    painter.setPen(QColor('#ffffff'))
    font = painter.font()
    font.setPixelSize(int(size * 0.5))
    font.setBold(True)
    painter.setFont(font)
    painter.drawText(pixmap.rect(), QtCore.Qt.AlignmentFlag.AlignCenter,
                     (name or '?')[:1].upper())
    painter.end()
    return pixmap


def choose_package(parent):
    """Use Qt's file picker even when no desktop portal is running."""
    from qt_compat import QtWidgets

    dialog = QtWidgets.QFileDialog
    directory = os.path.join(os.path.expanduser('~'), 'Downloads')
    path, _ = dialog.getOpenFileName(
        parent, 'Install Application', directory,
        'Applications (*.AppImage *.appimage *.flatpak *.flatpakref *.flatpakrepo *.deb *.rpm)',
        options=dialog.Option.DontUseNativeDialog,
    )
    return path


def open_package(parent):
    """Route a selected package through the normal CLI review."""
    from pathlib import Path
    import subprocess
    from qt_compat import QtWidgets

    path = choose_package(parent)
    if not path:
        return
    command = Path(__file__).with_name('appinstall')
    if not command.is_file():
        command = Path.home() / '.local/bin/abood-appinstall'
    try:
        subprocess.Popen([str(command), '--', path])
    except OSError as error:
        QtWidgets.QMessageBox.warning(parent, 'AppInstall', str(error))
