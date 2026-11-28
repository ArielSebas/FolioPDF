"""Tema claro de FolioPDF: estilo Fusion, paleta clara y hoja de estilos ``folio.qss``.

Se fija un tema claro explícito para que el Modo Oscuro de Windows no afecte a los widgets
que la hoja de estilos no cubre.
"""
from __future__ import annotations

from pathlib import Path
from typing import Final

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from ui.app_icon import RESOURCES_DIR

STYLESHEET_PATH: Final = Path(__file__).with_name("folio.qss")
STYLE_NAME: Final = "Fusion"
RESOURCES_PLACEHOLDER: Final = "@RESOURCES@"  # ruta de ui/resources dentro del QSS

_WINDOW: Final = "#F8FAFC"
_BASE: Final = "#FFFFFF"
_ALT_BASE: Final = "#F1F5F9"
_BUTTON: Final = "#F1F5F9"
_TEXT: Final = "#1E293B"
_MUTED: Final = "#94A3B8"
_ACCENT: Final = "#1D4ED8"
_BORDER: Final = "#CBD5E1"


def light_palette() -> QPalette:
    """Paleta clara completa (también para el estado deshabilitado)."""
    palette = QPalette()
    roles = {
        QPalette.ColorRole.Window: _WINDOW,
        QPalette.ColorRole.WindowText: _TEXT,
        QPalette.ColorRole.Base: _BASE,
        QPalette.ColorRole.AlternateBase: _ALT_BASE,
        QPalette.ColorRole.Text: _TEXT,
        QPalette.ColorRole.Button: _BUTTON,
        QPalette.ColorRole.ButtonText: _TEXT,
        QPalette.ColorRole.BrightText: "#B42318",
        QPalette.ColorRole.ToolTipBase: _BASE,
        QPalette.ColorRole.ToolTipText: _TEXT,
        QPalette.ColorRole.PlaceholderText: _MUTED,
        QPalette.ColorRole.Highlight: _ACCENT,
        QPalette.ColorRole.HighlightedText: "#FFFFFF",
        QPalette.ColorRole.Link: _ACCENT,
        QPalette.ColorRole.LinkVisited: "#6D28D9",
        QPalette.ColorRole.Light: _BASE,
        QPalette.ColorRole.Midlight: _ALT_BASE,
        QPalette.ColorRole.Mid: _BORDER,
        QPalette.ColorRole.Dark: _MUTED,
        QPalette.ColorRole.Shadow: "#64748B",
    }
    for role, color in roles.items():
        palette.setColor(role, QColor(color))
    for role in (
        QPalette.ColorRole.WindowText,
        QPalette.ColorRole.Text,
        QPalette.ColorRole.ButtonText,
    ):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(_MUTED))
    return palette


def read_stylesheet(path: Path = STYLESHEET_PATH) -> str:
    """Devuelve el QSS o una cadena vacía si no se puede leer (la app sigue con el estilo base)."""
    try:
        sheet = path.read_text(encoding="utf-8")
    except OSError:
        return ""
    return sheet.replace(RESOURCES_PLACEHOLDER, RESOURCES_DIR.as_posix())


def apply_light_theme(app: QApplication) -> None:
    """Fusion + paleta clara, para ignorar el tema oscuro de Windows. Va antes del QSS."""
    hints = app.styleHints()
    if hints is not None and hasattr(hints, "setColorScheme"):
        hints.setColorScheme(Qt.ColorScheme.Light)
    app.setStyle(STYLE_NAME)
    app.setPalette(light_palette())


def apply_stylesheet(app: QApplication, path: Path = STYLESHEET_PATH) -> bool:
    """Aplica el QSS a ``app``. Devuelve ``False`` si no hubo estilos que aplicar."""
    sheet = read_stylesheet(path)
    if not sheet:
        return False
    app.setStyleSheet(sheet)
    return True


def apply_theme(app: QApplication, path: Path = STYLESHEET_PATH) -> bool:
    """Tema claro completo: estilo, paleta y hoja de estilos (en ese orden)."""
    apply_light_theme(app)
    return apply_stylesheet(app, path)
