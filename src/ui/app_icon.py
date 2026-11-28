"""Ícono oficial de FolioPDF (``src/ui/resources``).

Funciona igual desde el código fuente y empaquetado: PyInstaller deja ``ui/resources`` junto a
los módulos de ``ui`` (ver ``packaging/bundle_files.py``), así que la ruta relativa a este
archivo sirve en ambos casos (igual que la hoja de estilos).
"""
from __future__ import annotations

from pathlib import Path
from typing import Final

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPixmap

RESOURCES_DIR: Final = Path(__file__).with_name("resources")
ICON_ICO: Final = RESOURCES_DIR / "FolioPDF.ico"
ICON_PNG: Final = RESOURCES_DIR / "FolioPDF.png"


def load_app_icon() -> QIcon:
    """Usa el ``.ico`` (varias resoluciones); si falta o no se lee, el ``.png``. Si faltan los
    dos devuelve un ícono vacío: un recurso gráfico ausente no debe impedir abrir la app."""
    for path in (ICON_ICO, ICON_PNG):
        if path.is_file():
            icon = QIcon(str(path))
            if not icon.isNull():
                return icon
    return QIcon()


def load_logo_pixmap(size: int, device_pixel_ratio: float = 1.0) -> QPixmap:
    """Logo cuadrado de ``size`` px lógicos para diálogos; vacío si no se lee el ``.png``.

    Con ``device_pixel_ratio`` > 1 (pantallas HiDPI) se escala a ``size × ratio`` píxeles
    físicos desde el PNG de alta resolución y se marca el ratio, para que no se vea borroso.
    """
    pixmap = QPixmap(str(ICON_PNG))
    if pixmap.isNull():
        return QPixmap()
    ratio = max(1.0, device_pixel_ratio)
    physical = round(size * ratio)
    scaled = pixmap.scaled(
        physical,
        physical,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    scaled.setDevicePixelRatio(ratio)
    return scaled
