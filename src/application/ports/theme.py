"""Puertos del tema visual: lectura de la apariencia del sistema y guardado de la preferencia."""
from __future__ import annotations

from typing import Protocol

from domain.config import AppearanceConfig
from domain.theme import SystemAppearance


class SystemThemePort(Protocol):
    def read_system_appearance(self) -> SystemAppearance:
        """Modo oscuro y acento del sistema. Nunca lanza: ante cualquier problema devuelve
        ``SystemAppearance()`` (claro, sin acento)."""
        ...


class AppearanceStorePort(Protocol):
    def save_appearance(self, appearance: AppearanceConfig) -> bool:
        """Guarda solo ``appearance`` en el ``config.json`` del usuario. Nunca lanza: devuelve
        ``False`` si no se pudo guardar (el archivo existente queda intacto)."""
        ...
