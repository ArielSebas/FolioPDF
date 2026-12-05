"""Tema de FolioPDF: estilo Fusion, paleta y hoja de estilos ``folio.qss`` parametrizada.

El QSS contiene marcadores ``@TOKEN@`` (por ejemplo ``@ACCENT@``) que se rellenan con los campos
de color de ``ThemeTokens``. Se fija un esquema de color explícito (claro u oscuro) para que el
modo del sistema no afecte a los widgets que la hoja de estilos no cubre.
"""
from __future__ import annotations

import dataclasses
import logging
import re
from pathlib import Path
from typing import Final

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from domain.theme import ThemeTokens, default_light_tokens, is_valid_rgba, normalize_hex
from ui.app_icon import RESOURCES_DIR

_LOGGER = logging.getLogger("foliopdf.ui.styles")

STYLESHEET_PATH: Final = Path(__file__).with_name("folio.qss")
STYLE_NAME: Final = "Fusion"
RESOURCES_PLACEHOLDER: Final = "@RESOURCES@"  # ruta de ui/resources dentro del QSS

_MARKER = re.compile(r"@[A-Z][A-Z0-9_]*@")
SPIN_VARIANT_MARKER: Final = "@SPIN_VARIANT@"
_SPIN_VARIANTS: Final = {"light": "", "dark": "_dark"}  # sufijo de los PNG de las flechas del QSpinBox

_current_tokens: ThemeTokens = default_light_tokens()

# Qt avisa del cambio de tema con ``ApplicationPaletteChange`` (si el bucle de eventos corre),
# ``PaletteChange`` (widgets ya pulidos) y ``StyleChange`` (al cambiar el QSS, a todos).
THEME_CHANGE_EVENTS: Final = frozenset(
    {QEvent.Type.ApplicationPaletteChange, QEvent.Type.PaletteChange, QEvent.Type.StyleChange}
)


def is_theme_change(event: QEvent) -> bool:
    """``True`` si ``event`` indica que cambió el tema, la paleta o el QSS de la aplicación."""
    return event.type() in THEME_CHANGE_EVENTS


def current_tokens() -> ThemeTokens:
    """Tokens del tema aplicado. Los widgets pintados a mano los leen al dibujarse."""
    return _current_tokens


def reset_current_tokens() -> None:
    """Vuelve al tema claro por defecto (pruebas aisladas y ``apply_light_theme``)."""
    global _current_tokens
    _current_tokens = default_light_tokens()


def spin_variant(tokens: ThemeTokens) -> str:
    """Sufijo de las flechas del ``QSpinBox`` (``""`` o ``"_dark"``), solo para temas conocidos."""
    variant = _SPIN_VARIANTS.get(tokens.resolved_theme)
    if variant is None:
        raise ValueError("tema desconocido para las flechas del cuadro numérico")
    return variant


def _is_safe_color(value: object) -> bool:
    """Solo ``#RRGGBB`` o ``rgba(r, g, b, a)``: nada que pueda cerrar una regla o cargar recursos."""
    return normalize_hex(value) is not None or is_valid_rgba(value)


def token_values(tokens: ThemeTokens) -> dict[str, str]:
    """Marcadores del QSS (``@ACCENT@`` -> ``#1d4ed8``) a partir de los campos de color.

    Lanza ``ValueError`` si algún color no es seguro.
    """
    values: dict[str, str] = {}
    for field in dataclasses.fields(tokens):
        value = getattr(tokens, field.name)
        if not isinstance(value, str) or field.name == "resolved_theme":
            continue
        if not _is_safe_color(value):
            raise ValueError(f"valor de color no seguro en el token '{field.name}'")
        values[f"@{field.name.upper()}@"] = value.lower() if value.startswith("#") else value
    return values


def render_stylesheet(template: str, tokens: ThemeTokens) -> str:
    """Sustituye los marcadores del QSS. Lanza ``ValueError`` ante un color no seguro o si queda
    algún marcador sin resolver."""
    sheet = template.replace(RESOURCES_PLACEHOLDER, RESOURCES_DIR.as_posix())
    sheet = sheet.replace(SPIN_VARIANT_MARKER, spin_variant(tokens))
    for marker, value in token_values(tokens).items():
        sheet = sheet.replace(marker, value)
    unresolved = _MARKER.search(sheet)
    if unresolved is not None:
        raise ValueError(f"marcador sin resolver en el QSS: {unresolved.group(0)}")
    return sheet


def build_palette(tokens: ThemeTokens) -> QPalette:
    """Paleta completa (también para el estado deshabilitado) a partir de los tokens."""
    palette = QPalette()
    roles = {
        QPalette.ColorRole.Window: tokens.window_bg,
        QPalette.ColorRole.WindowText: tokens.text_primary,
        QPalette.ColorRole.Base: tokens.surface,
        QPalette.ColorRole.AlternateBase: tokens.surface_alt,
        QPalette.ColorRole.Text: tokens.text_primary,
        QPalette.ColorRole.Button: tokens.surface_alt,
        QPalette.ColorRole.ButtonText: tokens.text_primary,
        QPalette.ColorRole.BrightText: tokens.error,
        QPalette.ColorRole.ToolTipBase: tokens.surface,
        QPalette.ColorRole.ToolTipText: tokens.text_primary,
        QPalette.ColorRole.PlaceholderText: tokens.text_disabled,
        QPalette.ColorRole.Highlight: tokens.accent,
        QPalette.ColorRole.HighlightedText: tokens.on_accent,
        QPalette.ColorRole.Link: tokens.accent,
        QPalette.ColorRole.LinkVisited: tokens.link_visited,
        QPalette.ColorRole.Light: tokens.surface,
        QPalette.ColorRole.Midlight: tokens.surface_alt,
        QPalette.ColorRole.Mid: tokens.border,
        QPalette.ColorRole.Dark: tokens.text_disabled,
        QPalette.ColorRole.Shadow: tokens.text_hint,
    }
    for role, color in roles.items():
        palette.setColor(role, QColor(color))
    for role in (
        QPalette.ColorRole.WindowText,
        QPalette.ColorRole.Text,
        QPalette.ColorRole.ButtonText,
    ):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(tokens.text_disabled))
    return palette


def light_palette() -> QPalette:
    """Paleta clara con el acento por defecto (la de la v0.2.0)."""
    return build_palette(default_light_tokens())


def _load_stylesheet(path: Path, tokens: ThemeTokens | None) -> tuple[str, ThemeTokens]:
    """QSS renderizado y los tokens realmente usados (``""`` si no se puede leer)."""
    chosen = tokens if tokens is not None else default_light_tokens()
    try:
        template = path.read_text(encoding="utf-8")
    except OSError:
        return "", chosen
    try:
        return render_stylesheet(template, chosen), chosen
    except ValueError:
        _LOGGER.warning("Tema: tokens no válidos; se usa el tema claro por defecto")
    fallback = default_light_tokens()
    try:
        return render_stylesheet(template, fallback), fallback
    except ValueError:
        _LOGGER.warning("Tema: la hoja de estilos tiene marcadores sin resolver; no se aplica")
        return "", fallback


def read_stylesheet(path: Path = STYLESHEET_PATH, *, tokens: ThemeTokens | None = None) -> str:
    """Devuelve el QSS ya renderizado o una cadena vacía si no se puede leer (la app sigue con
    el estilo base). Si los tokens no son seguros se usa el tema claro por defecto."""
    return _load_stylesheet(path, tokens)[0]


def _set_color_scheme(app: QApplication, *, dark: bool) -> None:
    hints = app.styleHints()
    if hints is not None and hasattr(hints, "setColorScheme"):
        hints.setColorScheme(Qt.ColorScheme.Dark if dark else Qt.ColorScheme.Light)


def apply_light_theme(app: QApplication) -> None:
    """Fusion + paleta clara, para ignorar el tema oscuro de Windows. Va antes del QSS."""
    reset_current_tokens()
    _apply_style_and_palette(app, default_light_tokens())


def _apply_style_and_palette(app: QApplication, tokens: ThemeTokens) -> None:
    _set_color_scheme(app, dark=tokens.resolved_theme == "dark")
    app.setStyle(STYLE_NAME)
    app.setPalette(build_palette(tokens))


def apply_stylesheet(
    app: QApplication, path: Path = STYLESHEET_PATH, *, tokens: ThemeTokens | None = None
) -> bool:
    """Aplica el QSS a ``app``. Devuelve ``False`` si no hubo estilos que aplicar."""
    sheet = read_stylesheet(path, tokens=tokens)
    if not sheet:
        return False
    app.setStyleSheet(sheet)
    return True


def apply_theme(
    app: QApplication, path: Path = STYLESHEET_PATH, *, tokens: ThemeTokens | None = None
) -> bool:
    """Tema completo: esquema de color, estilo, paleta y hoja de estilos (en ese orden).

    Sin ``tokens`` se usa el tema claro por defecto. Si se aplica con éxito, ``current_tokens()``
    pasa a devolver estos tokens.
    """
    global _current_tokens
    sheet, chosen = _load_stylesheet(path, tokens)
    if sheet:
        # Antes de la paleta: los widgets repintan al recibir ``ApplicationPaletteChange``.
        _current_tokens = chosen
    _apply_style_and_palette(app, chosen)
    if not sheet:
        return False
    app.setStyleSheet(sheet)
    return True
