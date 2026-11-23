"""Puertos del sistema: reloj, espera, portapapeles, shell y navegador/correo."""
from __future__ import annotations

from pathlib import Path
from typing import Protocol


class ClockPort(Protocol):
    def monotonic(self) -> float: ...


class SleeperPort(Protocol):
    def sleep(self, seconds: float) -> None: ...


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