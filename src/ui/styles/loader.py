"""Carga de la hoja de estilos ``folio.qss`` desde ``ui``."""
from __future__ import annotations

from pathlib import Path
from typing import Final

from PySide6.QtWidgets import QApplication

STYLESHEET_PATH: Final = Path(__file__).with_name("folio.qss")


def read_stylesheet(path: Path = STYLESHEET_PATH) -> str:
    """Devuelve el QSS o una cadena vacía si no se puede leer (la app sigue con el estilo base)."""
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def apply_stylesheet(app: QApplication, path: Path = STYLESHEET_PATH) -> bool:
    """Aplica el QSS a ``app``. Devuelve ``False`` si no hubo estilos que aplicar."""
    sheet = read_stylesheet(path)
    if not sheet:
        return False
    app.setStyleSheet(sheet)
    return True
