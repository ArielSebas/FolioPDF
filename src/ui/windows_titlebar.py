"""Barra de título clara y uniforme en Windows (ventana principal y diálogos).

Con el tema oscuro del sistema, Windows pinta las barras de título en negro y desentonan con la
interfaz clara de FolioPDF. ``DwmSetWindowAttribute`` con ``DWMWA_USE_IMMERSIVE_DARK_MODE = 0``
fuerza el modo claro. Es un detalle cosmético: cualquier fallo (Windows antiguo, plataforma sin
DWM, pruebas sin pantalla) se ignora en silencio.
"""
from __future__ import annotations

import ctypes
import logging
import sys
from typing import Final

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QDialog, QMainWindow, QWidget

_LOGGER = logging.getLogger("foliopdf.ui.titlebar")

DWMWA_USE_IMMERSIVE_DARK_MODE: Final = 20  # Windows 10 20H1 y posteriores
DWMWA_USE_IMMERSIVE_DARK_MODE_LEGACY: Final = 19  # Windows 10 1809 a 1909
DWMWA_CAPTION_COLOR: Final = 35  # solo Windows 11 (build 22000+)
DWMWA_TEXT_COLOR: Final = 36  # solo Windows 11 (build 22000+)
LIGHT_MODE: Final = 0
CAPTION_COLOR_LIGHT: Final = 0x00FFFFFF  # COLORREF 0x00BBGGRR: blanco
CAPTION_TEXT_COLOR_DARK: Final = 0x001A1A1A  # COLORREF 0x00BBGGRR: casi negro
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


def apply_light_title_bar(widget: QWidget) -> bool:
    """Fuerza la barra de título clara de una ventana de nivel superior.

    Fija el modo claro (atributo 20, o 19 en Windows 10 antiguos) y, en Windows 11, el color
    de la barra (blanco) y del texto (casi negro), que no se ven afectados por el tema del
    sistema ni por si la ventana está activa. Devuelve ``True`` si Windows aceptó el modo claro. Nunca lanza: fuera de Windows, sin pantalla
    real (plataforma ``offscreen``) o en versiones sin soporte devuelve ``False``.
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
            if _set_dwm_attribute(hwnd, attribute, LIGHT_MODE):
                accepted = True
                break
        # Windows 11: si el sistema no los reconoce (Windows 10) el fallo se ignora.
        _set_dwm_attribute(hwnd, DWMWA_CAPTION_COLOR, CAPTION_COLOR_LIGHT)
        _set_dwm_attribute(hwnd, DWMWA_TEXT_COLOR, CAPTION_TEXT_COLOR_DARK)
        return accepted
    except Exception:  # un detalle estético nunca debe impedir abrir una ventana
        _LOGGER.debug("No se pudo ajustar la barra de título", exc_info=True)
    return False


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


def _apply_if_alive(widget: QWidget) -> None:
    try:
        apply_light_title_bar(widget)
    except RuntimeError:  # el widget ya se destruyó antes del turno diferido
        pass


class LightTitleBarFilter(QObject):
    """Aplica la barra clara a cada ventana principal o diálogo.

    Qt puede reescribir los atributos al crear el HWND nativo o al cambiar de foco, así que se
    reaplican al mostrar (también en el siguiente turno del bucle), al cambiar el ``winId`` y
    al activar la ventana.
    """

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() in _REAPPLY_EVENTS and isinstance(watched, QMainWindow | QDialog):
            apply_light_title_bar(watched)
            if event.type() == QEvent.Type.Show:
                QTimer.singleShot(0, lambda: _apply_if_alive(watched))
        return False


def install_light_title_bar(app: QApplication) -> LightTitleBarFilter:
    """Fija el esquema claro e instala el filtro (cubre MainWindow, AboutDialog y demás)."""
    force_light_color_scheme(app)
    title_filter = LightTitleBarFilter(app)
    app.installEventFilter(title_filter)
    return title_filter