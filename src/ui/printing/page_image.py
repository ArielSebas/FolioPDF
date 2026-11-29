"""Imagen de una página lista para imprimir o para la vista previa (giro y escala de grises)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QTransform

from application.ports.pdf_engine import RenderedPage

_RGB_BYTES_PER_PIXEL = 3


def page_image(rendered: RenderedPage, angle: int = 0, *, grayscale: bool = False) -> QImage:
    """Imagen independiente de ``rendered.pixels``.

    ``angle`` es el giro sin guardar que se ve en pantalla (múltiplos de 90). En escala de
    grises cada píxel queda con R = G = B, de modo que también salga gris en impresoras
    virtuales que ignoran el modo de color del controlador.
    """
    image = QImage(
        rendered.pixels,
        rendered.width_px,
        rendered.height_px,
        rendered.width_px * _RGB_BYTES_PER_PIXEL,
        QImage.Format.Format_RGB888,
    )
    if grayscale:
        image = image.convertToFormat(QImage.Format.Format_Grayscale8)
    if angle % 360:
        image = image.transformed(QTransform().rotate(angle), Qt.TransformationMode.SmoothTransformation)
    return image.copy()  # desacopla los píxeles del búfer del motor
