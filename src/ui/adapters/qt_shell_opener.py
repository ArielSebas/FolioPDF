"""Adaptador de ``ShellOpenerPort``: aplicación predeterminada y Explorador de Windows.

"Abrir carpeta" usa ``explorer.exe /select,"<ruta>"``. La línea de comandos se construye a mano
(``QProcess.setNativeArguments``): si se pasa ``/select,<ruta>`` como un argumento normal, Qt lo
entrecomilla entero cuando la ruta tiene espacios (``"/select,C:\\a b\\x.pdf"``), el Explorador
no reconoce el modificador y abre la carpeta Documentos.

Seguridad:
- ``explorer.exe`` se lanza con su ruta completa de Windows. Con el nombre suelto, Windows lo busca
  primero en el directorio actual, donde un archivo descargado podría haber dejado uno falso.
- ``open_path`` solo abre con la aplicación predeterminada los tipos que FolioPDF genera (PDF,
  Word e imágenes) y las carpetas. Nunca ejecuta ``.bat``, ``.cmd``, ``.exe``, ``.lnk`` ni nada
  parecido, aunque la persona haya escrito ese nombre al guardar.
"""
from __future__ import annotations

import ntpath
import os
from collections.abc import Callable
from pathlib import Path
from typing import Final

from PySide6.QtCore import QProcess, QUrl
from PySide6.QtGui import QDesktopServices



def explorer_path() -> str:
    """Ruta completa de ``explorer.exe`` en la carpeta de Windows de este equipo."""
    root = os.environ.get("SystemRoot") or os.environ.get("windir") or "C:\\Windows"
    return ntpath.join(root, "explorer.exe")


EXPLORER: Final = explorer_path()
OPENABLE_SUFFIXES: Final = frozenset({".pdf", ".docx", ".png", ".jpg", ".jpeg"})
"""Tipos de archivo que FolioPDF genera y que ``open_path`` puede abrir."""


Launcher = Callable[[str, str], bool]
"""``launch(programa, línea_de_argumentos_nativa)``: lanza desacoplado; ``True`` si arrancó."""
UrlOpener = Callable[[QUrl], bool]


def _launch_detached(program: str, native_arguments: str) -> bool:
    process = QProcess()
    process.setProgram(program)
    process.setNativeArguments(native_arguments)  # se pasa tal cual, sin volver a entrecomillar
    return bool(process.startDetached())


def windows_path(path: Path) -> str:
    """Ruta absoluta con separadores ``\\`` (espacios, paréntesis y tildes tal cual)."""
    return ntpath.normpath(str(path.absolute()))


def reveal_command_line(path: Path) -> str:
    """Argumentos de ``explorer`` que abren la carpeta con ``path`` seleccionado.

    Una ruta de Windows no puede contener comillas, así que basta con rodearla de comillas.
    """
    return f'/select,"{windows_path(path)}"'


class BlockedFileTypeError(OSError):
    """El archivo no es de un tipo que FolioPDF genere: no se abre con ninguna aplicación."""


class QtShellOpener:
    """Lanza ``OSError`` si el elemento no existe, no es de un tipo permitido o Windows no
    puede abrirlo."""

    def __init__(
        self, launcher: Launcher | None = None, url_opener: UrlOpener | None = None
    ) -> None:
        self._launch = launcher if launcher is not None else _launch_detached
        self._open_url = url_opener if url_opener is not None else QDesktopServices.openUrl

    def open_path(self, path: Path) -> None:
        """Abre un archivo con su aplicación predeterminada, o una carpeta en el Explorador."""
        self._require_exists(path)
        if not path.is_dir() and path.suffix.lower() not in OPENABLE_SUFFIXES:
            raise BlockedFileTypeError(f"tipo de archivo no permitido: {path.suffix or path.name}")
        if not self._open_url(QUrl.fromLocalFile(windows_path(path))):
            raise OSError(f"no se pudo abrir {path.name}")

    def reveal_in_folder(self, path: Path) -> None:
        """Archivo: abre su carpeta con el archivo seleccionado. Carpeta: la abre directamente."""
        self._require_exists(path)
        if path.is_dir():
            self.open_path(path)
            return
        # Explorer devuelve código 1 aun con éxito: se lanza desacoplado y no se mira el código.
        if not self._launch(EXPLORER, reveal_command_line(path)):
            raise OSError("no se pudo abrir el Explorador")

    @staticmethod
    def _require_exists(path: Path) -> None:
        if not path.exists():
            raise FileNotFoundError(str(path))
