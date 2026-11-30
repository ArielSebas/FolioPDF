"""Hojas en miniatura que muestran en vivo dónde quedará el número o la marca de agua.

Dibujadas solo con Qt: no usan el motor PDF. La geometría sale de las mismas funciones del
dominio que usa el motor (``page_number_origin`` y ``layout_watermark``), calculadas sobre una
hoja A4 en puntos y luego reducidas, así lo que se ve coincide con el resultado.
"""
from __future__ import annotations

from typing import Final

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPaintEvent, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from domain.errors import FolioError
from domain.page_numbers import DEFAULT_MARGIN_PT, PageNumberPosition, page_number_origin
from domain.watermark import (
    DEFAULT_COLOR,
    DEFAULT_LAYOUT,
    DEFAULT_OPACITY,
    DEFAULT_SIZE,
    WatermarkColor,
    WatermarkLayout,
    WatermarkOptions,
    WatermarkSize,
    WatermarkStamp,
    layout_watermark,
    normalize_watermark_text,
)

PAGE_W_PT: Final = 595.0
PAGE_H_PT: Final = 842.0
PREVIEW_HEIGHT_PX: Final = 224
PREVIEW_WIDTH_PX: Final = round(PREVIEW_HEIGHT_PX * PAGE_W_PT / PAGE_H_PT) + 8
_SCALE: Final = (PREVIEW_HEIGHT_PX - 8) / PAGE_H_PT
_REFERENCE_PX: Final = 100
_NUMBER_BASE_PT: Final = 28.0
_NUMBER_SLOPE: Final = 1.8
"""El número real mide unos 10 pt y en miniatura (escala ~0,26) no se vería. Solo la miniatura
usa un tamaño visual ``base + pendiente × tamaño``: con 10 pt mide ~12 px en pantalla (legible) y
crece de forma continua de 8 a 24 pt. El PDF real siempre usa el tamaño elegido."""
SAMPLE_WATERMARK: Final = "MARCA DE AGUA"
_BAR_COLOR: Final = QColor("#e2e8f0")
_PAGE_BORDER: Final = QColor("#94a3b8")
_INK: Final = QColor("#0f172a")


def _font(*, bold: bool = False) -> QFont:
    font = QFont("Arial")
    font.setStyleHint(QFont.StyleHint.SansSerif)
    font.setPixelSize(_REFERENCE_PX)
    font.setBold(bold)
    return font


def number_visual_size(font_size: int) -> float:
    """Tamaño (en puntos de la hoja A4) con que la miniatura dibuja un número de ``font_size`` pt."""
    return _NUMBER_BASE_PT + _NUMBER_SLOPE * font_size


def _text_path(text: str, *, bold: bool = False) -> tuple[QPainterPath, float]:
    """Contorno del texto con letra de ``_REFERENCE_PX`` y su ancho con letra de 1 unidad."""
    path = QPainterPath()
    font = _font(bold=bold)
    path.addText(0.0, 0.0, font, text)
    width = QFontMetricsF(font).horizontalAdvance(text) / _REFERENCE_PX
    return path, width


class _MiniPage(QWidget):
    """Hoja A4 con líneas de texto simuladas. Las subclases pintan encima con ``paint_stamp``."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("stampPreview")
        self.setFixedSize(PREVIEW_WIDTH_PX, PREVIEW_HEIGHT_PX)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def paint_stamp(self, painter: QPainter) -> None:
        raise NotImplementedError

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(4, 4)
        painter.scale(_SCALE, _SCALE)
        page = QRectF(0, 0, PAGE_W_PT, PAGE_H_PT)
        painter.fillRect(page, Qt.GlobalColor.white)
        painter.fillRect(QRectF(60, 100, 260, 14), _BAR_COLOR)
        for line in range(14):
            width = 475 if line % 5 != 4 else 300
            painter.fillRect(QRectF(60, 150 + line * 40, width, 9), _BAR_COLOR)
        painter.save()
        painter.setClipRect(page)
        self.paint_stamp(painter)
        painter.restore()
        pen = QPen(_PAGE_BORDER, 1.0 / _SCALE)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(page)
        painter.end()


class PageNumberPreview(_MiniPage):
    """Hoja con el número de muestra en la esquina o borde elegido."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.position = PageNumberPosition.BOTTOM_CENTER
        self.text = "1"
        self.font_size = 10
        self.margin_pt = DEFAULT_MARGIN_PT
        self.setAccessibleName("Vista previa de la numeración")

    def set_options(
        self,
        position: PageNumberPosition,
        text: str,
        font_size: int,
        margin_pt: int = DEFAULT_MARGIN_PT,
    ) -> None:
        self.position, self.text = position, text
        self.font_size, self.margin_pt = font_size, margin_pt
        self.update()

    def origin(self) -> tuple[float, float]:
        """Inicio de la línea base del número, en puntos de la hoja A4."""
        _path, per_unit = _text_path(self.text, bold=True)
        size = number_visual_size(self.font_size)
        return page_number_origin(
            self.position, PAGE_W_PT, PAGE_H_PT, float(self.margin_pt), size, per_unit * size
        )

    def paint_stamp(self, painter: QPainter) -> None:
        path, _per_unit = _text_path(self.text, bold=True)
        x, y = self.origin()
        painter.translate(x, y)
        scale = number_visual_size(self.font_size) / _REFERENCE_PX
        painter.scale(scale, scale)
        painter.fillPath(path, _INK)


class WatermarkPreview(_MiniPage):
    """Hoja con la marca de agua en miniatura: texto, ángulo, color y opacidad reales."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.text = ""
        self.layout_kind = DEFAULT_LAYOUT
        self.opacity = DEFAULT_OPACITY
        self.size_kind = DEFAULT_SIZE
        self.color = DEFAULT_COLOR
        self.setAccessibleName("Vista previa de la marca de agua")

    def set_options(
        self,
        text: str,
        layout: WatermarkLayout,
        opacity: int,
        size: WatermarkSize,
        color: WatermarkColor,
    ) -> None:
        self.text, self.layout_kind, self.opacity = text, layout, opacity
        self.size_kind, self.color = size, color
        self.update()

    @property
    def shown_text(self) -> str:
        """Texto que se dibuja: el escrito o, si está vacío, uno de muestra."""
        try:
            return normalize_watermark_text(self.text)
        except FolioError:  # vacío, demasiado largo o con caracteres que no se dibujan
            return SAMPLE_WATERMARK

    def stamps(self) -> tuple[WatermarkStamp, ...]:
        """Copias de la marca (centro, tamaño y ángulo) sobre la hoja A4, en puntos."""
        _path, per_unit = _text_path(self.shown_text)
        options = WatermarkOptions(
            self.shown_text,
            layout=self.layout_kind,
            opacity=self.opacity,
            size=self.size_kind,
            color=self.color,
        )
        return layout_watermark(options, PAGE_W_PT, PAGE_H_PT, per_unit)

    def paint_stamp(self, painter: QPainter) -> None:
        text = self.shown_text
        path, per_unit = _text_path(text)
        color = QColor(*self.color.rgb)
        painter.setOpacity(self.opacity / 100)
        for stamp in self.stamps():
            painter.save()
            painter.translate(stamp.center_x, stamp.center_y)
            painter.rotate(-stamp.angle)  # Qt gira en sentido horario; el ángulo es antihorario
            scale = stamp.font_size / _REFERENCE_PX
            painter.scale(scale, scale)
            painter.translate(-per_unit * _REFERENCE_PX / 2, 0.36 * _REFERENCE_PX)
            painter.fillPath(path, color)
            painter.restore()

