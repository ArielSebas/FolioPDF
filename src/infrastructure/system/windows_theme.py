"""Lectura del tema y del acento de Windows desde el registro (solo lectura, sin excepciones).

- ``HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize``: ``AppsUseLightTheme``
  (``REG_DWORD``): 0 = aplicaciones en modo oscuro.
- ``HKCU\\Software\\Microsoft\\Windows\\DWM``: ``AccentColor`` (``REG_DWORD`` ``0xAABBGGRR``).

Un valor ausente, sin permiso o de otro tipo se ignora: se usa el valor por defecto.
"""
from __future__ import annotations

import logging
import sys
from collections.abc import Callable

from domain.theme import SystemAppearance

LOGGER = logging.getLogger("foliopdf.system.theme")

PERSONALIZE_KEY = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
DWM_KEY = r"Software\Microsoft\Windows\DWM"
APPS_USE_LIGHT_THEME = "AppsUseLightTheme"
ACCENT_COLOR = "AccentColor"
REG_DWORD = 4  # winreg.REG_DWORD; se fija aquí para no importar winreg fuera de Windows

RegistryReader = Callable[[str, str], tuple[object, int]]
"""``(subclave, nombre)`` -> ``(valor, tipo)`` como ``winreg.QueryValueEx``; lanza ``OSError``."""


def read_hkcu_value(subkey: str, name: str) -> tuple[object, int]:
    """Lee un valor de ``HKEY_CURRENT_USER`` con acceso estrictamente de lectura."""
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey, 0, winreg.KEY_READ) as key:
        value, value_type = winreg.QueryValueEx(key, name)
    return value, value_type


def accent_from_colorref(value: int) -> str:
    """``0xAABBGGRR`` -> ``#RRGGBB`` (el canal alfa se ignora)."""
    r = value & 0xFF
    g = (value >> 8) & 0xFF
    b = (value >> 16) & 0xFF
    return f"#{r:02X}{g:02X}{b:02X}"


class WindowsSystemThemeAdapter:
    """Implementa ``SystemThemePort``. ``reader`` y ``platform`` se inyectan en las pruebas."""

    def __init__(
        self, reader: RegistryReader | None = None, *, platform: str | None = None
    ) -> None:
        self._reader: RegistryReader = reader if reader is not None else read_hkcu_value
        self._platform = platform if platform is not None else sys.platform

    def read_system_appearance(self) -> SystemAppearance:
        if self._platform != "win32":
            return SystemAppearance()
        light = self._read_dword(PERSONALIZE_KEY, APPS_USE_LIGHT_THEME)
        accent = self._read_dword(DWM_KEY, ACCENT_COLOR)
        return SystemAppearance(
            prefers_dark=light == 0,
            accent_hex=accent_from_colorref(accent) if accent is not None else None,
        )

    def _read_dword(self, subkey: str, name: str) -> int | None:
        try:
            value, value_type = self._reader(subkey, name)
        except Exception:  # noqa: BLE001 - clave ausente, sin permiso o cualquier fallo del lector
            LOGGER.debug("Tema del sistema: no se pudo leer %s", name)
            return None
        if value_type != REG_DWORD or not isinstance(value, int) or isinstance(value, bool):
            return None
        if not 0 <= value <= 0xFFFFFFFF:
            return None
        return value
