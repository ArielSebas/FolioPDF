"""Hoja de vista previa: papel con las proporciones reales, sombra sutil y la página ajustada."""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from domain.printing import fit_centered
from ui.styles.loader import current_tokens

_SHADOW = QColor(15, 23, 42, 40)
_MARGIN = 18.0
_SHADOW_OFFSET = 3.0


@dataclass(frozen=True)
class SheetGeometry:
    """Hoja en puntos: tamaño total y área imprimible (relativa a la esquina de la hoja)."""

    width: float
    height: float
    printable: QRectF


class PrintPreview(QWidget):
    """Dibuja una hoja blanca centrada y, dentro de su área imprimible, la imagen ajustada
    sin recortes. Es la única zona del diálogo que crece al redimensionar la ventana."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("printPreview")
        self.setMinimumSize(280, 340)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._sheet: SheetGeometry | None = None
        self._image: QImage | None = None
        self._message = ""

    # -- datos ----------------------------------------------------------------------------

    @property
    def sheet(self) -> SheetGeometry | None:
        return self._sheet

    @property
    def image(self) -> QImage | None:
        return self._image

    @property
    def message(self) -> str:
        return self._message

    def show_page(self, sheet: SheetGeometry, image: QImage) -> None:
        self._sheet, self._image, self._message = sheet, image, ""
        self.update()

    def show_message(self, text: str, sheet: SheetGeometry | None = None) -> None:
        """Texto en lugar de la página (sin impresora, sin páginas o error al renderizar)."""
        self._sheet, self._image, self._message = sheet, None, text
        self.update()

    # -- geometría ------------------------------------------------------------------------

    def sheet_rect(self) -> QRectF | None:
        """Rectángulo de la hoja dentro del widget (proporción real, centrado, con margen)."""
        sheet = self._sheet
        if sheet is None or sheet.width <= 0 or sheet.height <= 0:
            return None
        area_w = max(1.0, self.width() - 2 * _MARGIN)
        area_h = max(1.0, self.height() - 2 * _MARGIN)
        x, y, w, h = fit_centered(sheet.width, sheet.height, area_w, area_h)
        return QRectF(_MARGIN + x, _MARGIN + y, w, h)

    def image_rect(self) -> QRectF | None:
        """Dónde cae la imagen: ajustada y centrada dentro del área imprimible de la hoja."""
        sheet, sheet_rect, image = self._sheet, self.sheet_rect(), self._image
        if sheet is None or sheet_rect is None or image is None or image.isNull():
            return None
        scale = sheet_rect.width() / sheet.width
        printable = QRectF(
            sheet_rect.x() + sheet.printable.x() * scale,
            sheet_rect.y() + sheet.printable.y() * scale,
            sheet.printable.width() * scale,
            sheet.printable.height() * scale,
        )
        x, y, w, h = fit_centered(image.width(), image.height(), printable.width(), printable.height())
        return QRectF(printable.x() + x, printable.y() + y, w, h)

    # -- dibujo ---------------------------------------------------------------------------

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - firma de Qt
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        tokens = current_tokens()
        painter.fillRect(self.rect(), QColor(tokens.viewer_bg))  # el mismo fondo del visor
        sheet_rect = self.sheet_rect()
        if sheet_rect is not None:
            painter.fillRect(sheet_rect.translated(_SHADOW_OFFSET, _SHADOW_OFFSET), _SHADOW)
            painter.fillRect(sheet_rect, Qt.GlobalColor.white)  # el papel es siempre blanco
            target = self.image_rect()
            if target is not None and self._image is not None:
                painter.drawImage(target, self._image)
            painter.setPen(QPen(QColor(tokens.border), 1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(sheet_rect)
        if self._message:
            painter.setPen(QColor(tokens.text_hint))
            painter.drawText(
                self.rect().adjusted(24, 24, -24, -24),
                Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                self._message,
            )
        painter.end()
