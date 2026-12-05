"""Barra de título de Windows acorde al tema (ventana principal y diálogos).

``DwmSetWindowAttribute`` con ``DWMWA_USE_IMMERSIVE_DARK_MODE`` fuerza el modo claro u oscuro, y en
Windows 11 se fijan además el color de la barra y del texto. Es un detalle cosmético: cualquier fallo (Windows antiguo, plataforma sin
DWM, pruebas sin pantalla) se ignora en silencio.
"""
from __future__ import annotations

import ctypes
import logging
import sys
from collections.abc import Callable
from typing import Final

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QDialog, QMainWindow, QWidget

from domain.theme import normalize_hex

_LOGGER = logging.getLogger("foliopdf.ui.titlebar")

DWMWA_USE_IMMERSIVE_DARK_MODE: Final = 20  # Windows 10 20H1 y posteriores
DWMWA_USE_IMMERSIVE_DARK_MODE_LEGACY: Final = 19  # Windows 10 1809 a 1909
DWMWA_CAPTION_COLOR: Final = 35  # solo Windows 11 (build 22000+)
DWMWA_TEXT_COLOR: Final = 36  # solo Windows 11 (build 22000+)
LIGHT_MODE: Final = 0
DARK_MODE: Final = 1
LIGHT_CAPTION_HEX: Final = "#FFFFFF"
LIGHT_TEXT_HEX: Final = "#1A1A1A"  # casi negro
_WINDOWS_PLATFORM: Final = "windows"


def _set_dwm_attribute(hwnd: int, attribute: int, value: int) -> bool:
    """Llama a ``DwmSetWindowAttribute``; ``False`` si no está disponible o devuelve error."""
    if sys.platform != "win32":
        return False
    try:
        dwmapi = ctypes.WinDLL("dwmapi")
        function = dwmapi.DwmSetWindowAttribute
        function.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.c_uint32,
        ]
        function.restype = ctypes.c_long  # HRESULT: 0 es éxito
        data = ctypes.c_int(value)
        result = function(
            ctypes.c_void_p(hwnd), attribute, ctypes.byref(data), ctypes.sizeof(data)
        )
    except (OSError, AttributeError, ValueError, TypeError, ctypes.ArgumentError):
        return False
    return bool(result == 0)


def colorref_from_hex(color: str) -> int | None:
    """``#RRGGBB`` -> ``COLORREF`` ``0x00BBGGRR``; ``None`` si el color no es válido."""
    normalized = normalize_hex(color)
    if normalized is None:
        return None
    r, g, b = int(normalized[1:3], 16), int(normalized[3:5], 16), int(normalized[5:7], 16)
    return (b << 16) | (g << 8) | r


def apply_title_bar(
    widget: QWidget, *, dark: bool, caption_hex: str | None = None, text_hex: str | None = None
) -> bool:
    """Ajusta la barra de título de una ventana de nivel superior al tema.

    Fija el modo oscuro o claro (atributo 20, o 19 en Windows 10 antiguos) y, si se indican
    colores ``#RRGGBB`` válidos, el color de la barra y del texto (solo Windows 11). Devuelve
    ``True`` si Windows aceptó el modo. Nunca lanza: fuera de Windows, sin pantalla real
    (plataforma ``offscreen``) o en versiones sin soporte devuelve ``False``.
    """
    if sys.platform != "win32":
        return False
    try:
        if QGuiApplication.platformName() != _WINDOWS_PLATFORM or not widget.isWindow():
            return False
        hwnd = int(widget.winId())
        if hwnd == 0:
            return False
        accepted = False
        for attribute in (DWMWA_USE_IMMERSIVE_DARK_MODE, DWMWA_USE_IMMERSIVE_DARK_MODE_LEGACY):
            if _set_dwm_attribute(hwnd, attribute, DARK_MODE if dark else LIGHT_MODE):
                accepted = True
                break
        # Windows 11: si el sistema no los reconoce (Windows 10) el fallo se ignora.
        for attribute, color in ((DWMWA_CAPTION_COLOR, caption_hex), (DWMWA_TEXT_COLOR, text_hex)):
            colorref = colorref_from_hex(color) if color is not None else None
            if colorref is not None:
                _set_dwm_attribute(hwnd, attribute, colorref)
        return accepted
    except Exception:  # un detalle estético nunca debe impedir abrir una ventana
        _LOGGER.debug("No se pudo ajustar la barra de título", exc_info=True)
    return False


def apply_light_title_bar(widget: QWidget) -> bool:
    """Barra de título clara: blanco con texto casi negro (compatibilidad con la v0.2.0)."""
    return apply_title_bar(
        widget, dark=False, caption_hex=LIGHT_CAPTION_HEX, text_hex=LIGHT_TEXT_HEX
    )

def force_light_color_scheme(app: QApplication) -> bool:
    """Pide a Qt el esquema claro (Qt 6.8+), para que no pinte la barra oscura con el tema
    oscuro de Windows. ``False`` si esta versión de Qt no lo admite."""
    try:
        hints = app.styleHints()
        scheme = getattr(Qt, "ColorScheme", None)
        if hints is None or scheme is None or not hasattr(hints, "setColorScheme"):
            return False
        hints.setColorScheme(scheme.Light)
    except Exception:
        _LOGGER.debug("No se pudo fijar el esquema de color claro", exc_info=True)
        return False
    return True


_REAPPLY_EVENTS: Final = frozenset(
    {QEvent.Type.Show, QEvent.Type.WinIdChange, QEvent.Type.WindowActivate}
)


def _apply_if_alive(widget: QWidget, apply: Callable[[QWidget], object] | None = None) -> None:
    try:
        (apply or apply_light_title_bar)(widget)
    except RuntimeError:  # el widget ya se destruyó antes del turno diferido
        pass


class TitleBarThemeFilter(QObject):
    """Aplica la barra de título del tema a cada ventana principal o diálogo.

    Qt puede reescribir los atributos al crear el HWND nativo o al cambiar de foco, así que se
    reaplican al mostrar (también en el siguiente turno del bucle), al cambiar el ``winId`` y
    al activar la ventana. ``set_theme`` cambia el tema y reaplica a las ventanas abiertas.
    """

    def __init__(
        self,
        parent: QObject | None = None,
        *,
        dark: bool = False,
        caption_hex: str = LIGHT_CAPTION_HEX,
        text_hex: str = LIGHT_TEXT_HEX,
    ) -> None:
        super().__init__(parent)
        self._dark = dark
        self._caption_hex = caption_hex
        self._text_hex = text_hex

    def set_theme(self, *, dark: bool, caption_hex: str, text_hex: str) -> None:
        self._dark = dark
        self._caption_hex = caption_hex
        self._text_hex = text_hex
        for widget in QApplication.topLevelWidgets():
            if isinstance(widget, QMainWindow | QDialog) and widget.isVisible():
                _apply_if_alive(widget, self._apply)

    def _apply(self, widget: QWidget) -> object:
        return apply_title_bar(
            widget, dark=self._dark, caption_hex=self._caption_hex, text_hex=self._text_hex
        )

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() in _REAPPLY_EVENTS and isinstance(watched, QMainWindow | QDialog):
            self._apply(watched)
            if event.type() == QEvent.Type.Show:
                QTimer.singleShot(0, lambda: _apply_if_alive(watched, self._apply))
        return False


class LightTitleBarFilter(TitleBarThemeFilter):
    """Filtro fijo en barra clara (compatibilidad con la v0.2.0)."""

    def _apply(self, widget: QWidget) -> object:
        return apply_light_title_bar(widget)


def install_title_bar_theme(
    app: QApplication, *, dark: bool, caption_hex: str, text_hex: str
) -> TitleBarThemeFilter:
    """Instala el filtro con el tema dado (cubre MainWindow, AboutDialog y demás)."""
    title_filter = TitleBarThemeFilter(app, dark=dark, caption_hex=caption_hex, text_hex=text_hex)
    app.installEventFilter(title_filter)
    return title_filter


def install_light_title_bar(app: QApplication) -> LightTitleBarFilter:
    """Fija el esquema claro e instala el filtro (cubre MainWindow, AboutDialog y demás)."""
    force_light_color_scheme(app)
    title_filter = LightTitleBarFilter(app)
    app.installEventFilter(title_filter)
    return title_filter