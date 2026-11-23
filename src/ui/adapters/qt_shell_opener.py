"""Adaptador de ``ShellOpenerPort``: aplicación predeterminada y Explorador de Windows."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QProcess, QUrl
from PySide6.QtGui import QDesktopServices

EXPLORER = "explorer.exe"


class QtShellOpener:
    """Lanza ``OSError`` si el elemento no existe o Windows no puede abrirlo."""

    def open_path(self, path: Path) -> None:
        self._require_exists(path)
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            raise OSError(f"no se pudo abrir {path.name}")

    def reveal_in_folder(self, path: Path) -> None:
        self._require_exists(path)
        # Lista de argumentos, sin shell. Explorer devuelve código 1 aun con éxito, por eso
        # se lanza desacoplado y no se interpreta su código de salida.
        started = QProcess.startDetached(EXPLORER, self.reveal_arguments(path))
        if not started:
            raise OSError("no se pudo abrir el Explorador")

    @staticmethod
    def reveal_arguments(path: Path) -> list[str]:
        """Argumentos de ``explorer`` para abrir la carpeta con ``path`` seleccionado."""
        return [f"/select,{path}"]

    @staticmethod
    def _require_exists(path: Path) -> None:
        if not path.exists():
            raise FileNotFoundError(str(path))
