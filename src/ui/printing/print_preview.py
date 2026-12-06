"""Hoja de vista previa: papel con las proporciones reales, sombra sutil y la página ajustada."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from domain.printing import (
    PagesPerSheet,
    PrintScale,
    actual_size_centered,
    fit_centered,
    nup_cell_rects,
    nup_gap,
    nup_grid,
)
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


@dataclass(frozen=True)
class PreviewPage:
    """Una página de la hoja: su imagen y su tamaño físico en puntos (para el 100 %)."""

    image: QImage
    width_pt: float
    height_pt: float


class PrintPreview(QWidget):
    """Dibuja una hoja blanca centrada y, dentro de su área imprimible, la imagen ajustada
    sin recortes. Es la única zona del diálogo que crece al redimensionar la ventana."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("printPreview")
        self.setMinimumSize(280, 340)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._sheet: SheetGeometry | None = None
        self._pages: tuple[PreviewPage, ...] = ()
        self._pages_per_sheet = PagesPerSheet.ONE
        self._scale = PrintScale.FIT
        self._message = ""

    # -- datos ----------------------------------------------------------------------------

    @property
    def sheet(self) -> SheetGeometry | None:
        return self._sheet

    @property
    def image(self) -> QImage | None:
        return self._pages[0].image if self._pages else None

    @property
    def message(self) -> str:
        return self._message

    def show_page(self, sheet: SheetGeometry, image: QImage) -> None:
        """Una página ajustada a la hoja (compatibilidad: 1 por hoja, modo ajustar)."""
        self.show_sheet(sheet, [PreviewPage(image, float(image.width()), float(image.height()))])

    def show_sheet(
        self,
        sheet: SheetGeometry,
        pages: Sequence[PreviewPage],
        *,
        pages_per_sheet: PagesPerSheet = PagesPerSheet.ONE,
        scale: PrintScale = PrintScale.FIT,
    ) -> None:
        """Una hoja con una o varias páginas (N-up) o una página a tamaño real (100 %)."""
        self._sheet, self._message = sheet, ""
        self._pages = tuple(pages)
        self._pages_per_sheet, self._scale = pages_per_sheet, scale
        self.update()

    def show_message(self, text: str, sheet: SheetGeometry | None = None) -> None:
        """Texto en lugar de la página (sin impresora, sin páginas o error al renderizar)."""
        self._sheet, self._pages, self._message = sheet, (), text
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

    def printable_rect(self) -> QRectF | None:
        """Área imprimible de la hoja, en coordenadas del widget."""
        sheet, sheet_rect = self._sheet, self.sheet_rect()
        if sheet is None or sheet_rect is None:
            return None
        scale = sheet_rect.width() / sheet.width
        return QRectF(
            sheet_rect.x() + sheet.printable.x() * scale,
            sheet_rect.y() + sheet.printable.y() * scale,
            sheet.printable.width() * scale,
            sheet.printable.height() * scale,
        )

    def cell_rects(self) -> list[QRectF]:
        """Celdas de la hoja con varias páginas (vacío con una sola página por hoja)."""
        sheet, printable = self._sheet, self.printable_rect()
        if sheet is None or printable is None or self._pages_per_sheet is PagesPerSheet.ONE:
            return []
        cols, rows = nup_grid(self._pages_per_sheet, sheet.width > sheet.height)
        gap = nup_gap(printable.width(), self._pages_per_sheet)
        return [
            QRectF(printable.x() + x, printable.y() + y, w, h)
            for x, y, w, h in nup_cell_rects(printable.width(), printable.height(), cols, rows, gap)
        ]

    def page_rects(self) -> list[QRectF]:
        """Dónde cae cada página (sin recortar): ajustada en su celda, o a tamaño real."""
        sheet, sheet_rect, printable = self._sheet, self.sheet_rect(), self.printable_rect()
        if sheet is None or sheet_rect is None or printable is None:
            return []
        pages = [page for page in self._pages if not page.image.isNull()]
        if self._pages_per_sheet is PagesPerSheet.ONE:
            if not pages:
                return []
            page = pages[0]
            if self._scale is PrintScale.ACTUAL_SIZE:
                px_per_pt = sheet_rect.width() / sheet.width
                x, y, w, h = actual_size_centered(
                    page.width_pt,
                    page.height_pt,
                    sheet.printable.width(),
                    sheet.printable.height(),
                )
                return [
                    QRectF(printable.x() + x * px_per_pt, printable.y() + y * px_per_pt, w * px_per_pt, h * px_per_pt)
                ]
            x, y, w, h = fit_centered(
                page.image.width(), page.image.height(), printable.width(), printable.height()
            )
            return [QRectF(printable.x() + x, printable.y() + y, w, h)]
        rects: list[QRectF] = []
        for page, cell in zip(pages, self.cell_rects(), strict=False):
            x, y, w, h = fit_centered(
                page.image.width(), page.image.height(), cell.width(), cell.height()
            )
            rects.append(QRectF(cell.x() + x, cell.y() + y, w, h))
        return rects

    def image_rect(self) -> QRectF | None:
        """Dónde cae la primera imagen dentro del área imprimible de la hoja."""
        rects = self.page_rects()
        return rects[0] if rects else None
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
            printable = self.printable_rect()
            if printable is not None:
                painter.save()
                painter.setClipRect(printable)  # lo que sale del área imprimible no se imprime
                pages = [page for page in self._pages if not page.image.isNull()]
                for page, target in zip(pages, self.page_rects(), strict=False):
                    painter.drawImage(target, page.image)
                painter.restore()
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
