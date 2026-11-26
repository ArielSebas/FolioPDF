"""Puertos del sistema: reloj, espera, instancias, portapapeles, shell y navegador/correo."""
from __future__ import annotations

from pathlib import Path
from typing import Protocol


class ClockPort(Protocol):
    def monotonic(self) -> float: ...


class SleeperPort(Protocol):
    def sleep(self, seconds: float) -> None: ...


class InstanceLockPort(Protocol):
    """Presencia de esta instancia de la aplicación frente a otras que corran a la vez.

    Cada instancia se registra mientras vive; el sistema operativo libera el registro al salir
    o caer el proceso. Sirve para que solo la instancia que corre sola limpie los temporales.
    """

    def register(self) -> bool:
        """Marca esta instancia como viva. ``False`` si no se pudo (nunca lanza ni bloquea)."""
        ...

    def is_only_instance(self) -> bool:
        """``True`` solo si ninguna otra instancia está viva. Ante la duda, ``False``."""
        ...

    def release(self) -> None:
        """Quita el registro; es idempotente."""
        ...


class ClipboardPort(Protocol):
    def set_text(self, text: str) -> None:
        """Copia ``text``; lanza ``OSError`` si el portapapeles no está disponible."""
        ...


class ShellOpenerPort(Protocol):
    def open_path(self, path: Path) -> None:
        """Abre un archivo o carpeta con la aplicación predeterminada."""
        ...

    def reveal_in_folder(self, path: Path) -> None:
        """Abre la carpeta del archivo con el archivo seleccionado."""
        ...


class UrlOpenerPort(Protocol):
    def open_url(self, url: str) -> bool:
        """Devuelve ``False`` si no hay aplicación que atienda la URL."""
        ...