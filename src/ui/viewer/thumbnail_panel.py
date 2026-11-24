"""Panel lateral de miniaturas con carga perezosa en segundo plano."""
from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Final

from PySide6.QtCore import QPoint, QRunnable, QSize, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPixmap, QResizeEvent
from PySide6.QtWidgets import QAbstractItemView, QListView, QListWidget, QListWidgetItem, QWidget

from application.ports.pdf_engine import PdfEnginePort, RenderedPage
from domain.viewport import CENTI_PERCENT_PER_UNIT, visible_window
from ui import strings_es

_LOGGER = logging.getLogger(__name__)

THUMB_WIDTH: Final = 96
THUMB_HEIGHT: Final = 128
DEFAULT_BUFFER: Final = 5
SHUTDOWN_WAIT_MS: Final = 5000
_PLACEHOLDER: Final = QColor("#f3f4f6")


def thumbnail_zoom_key(page_width_pt: float) -> int:
    """Zoom (centésimas de porcentaje) con el que la página mide ``THUMB_WIDTH`` píxeles."""
    if page_width_pt <= 0:
        return CENTI_PERCENT_PER_UNIT // 10
    return max(1, round(THUMB_WIDTH / page_width_pt * CENTI_PERCENT_PER_UNIT))


def _same_in_all_states(pixmap: QPixmap) -> QIcon:
    """Evita que Qt tiña la miniatura de azul al seleccionarla (el resalte lo da el borde)."""
    icon = QIcon()
    for mode in (QIcon.Mode.Normal, QIcon.Mode.Active, QIcon.Mode.Selected):
        icon.addPixmap(pixmap, mode)
    return icon


class _ThumbnailBatch(QRunnable):
    """Abre su propio manejador del documento, renderiza ``pages`` y lo cierra en ``finally``."""

    def __init__(
        self,
        engine: PdfEnginePort,
        path: Path,
        jobs: Sequence[tuple[int, int]],
        generation: int,
        is_current: Callable[[int], bool],
        deliver: Callable[[int, int, object], None],
    ) -> None:
        super().__init__()
        self._engine = engine
        self._path = path
        self._jobs = list(jobs)
        self._generation = generation
        self._is_current = is_current
        self._deliver = deliver

    def run(self) -> None:
        try:
            handle = self._engine.open(self._path)
        except Exception:
            _LOGGER.warning("No se pudieron cargar las miniaturas")
            for page, _ in self._jobs:
                self._deliver(self._generation, page, None)
            return
        try:
            for page, zoom_key in self._jobs:
                if not self._is_current(self._generation):
                    return
                try:
                    result: RenderedPage | None = self._engine.render_page(handle, page, zoom_key)
                except Exception:
                    result = None
                self._deliver(self._generation, page, result)
        finally:
            handle.close()


class ThumbnailPanel(QListWidget):
    """Una miniatura por página; solo se cargan las visibles más ``buffer`` antes y después."""

    page_requested = Signal(int)  # base 1
    _thumbnail_ready = Signal(int, int, object)  # generación, página, RenderedPage | None

    def __init__(
        self,
        engine: PdfEnginePort,
        buffer: int = DEFAULT_BUFFER,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._engine = engine
        self._buffer = buffer
        self._path: Path | None = None
        self._widths_pt: list[float] = []
        self._generation = 0
        self._requested: set[int] = set()
        self._loaded: set[int] = set()
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self.setObjectName("thumbnailPanel")
        self.setAccessibleName(strings_es.Viewer.THUMBNAILS)
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setFlow(QListView.Flow.TopToBottom)
        self.setWrapping(False)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setSpacing(4)
        self.setIconSize(QSize(THUMB_WIDTH, THUMB_HEIGHT))
        self.setUniformItemSizes(True)
        self.setMovement(QListView.Movement.Static)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setMinimumWidth(THUMB_WIDTH + 40)
        self.verticalScrollBar().valueChanged.connect(lambda _: self._refresh())
        self.currentRowChanged.connect(self._on_row_changed)
        self.itemClicked.connect(lambda item: self.page_requested.emit(self.row(item) + 1))
        self._thumbnail_ready.connect(self._on_ready)

    # -- documento ------------------------------------------------------------------------

    def set_document(self, path: Path, page_sizes_pt: Sequence[tuple[float, float]]) -> None:
        self.clear_document()
        self._path = path
        self._widths_pt = [width for width, _ in page_sizes_pt]
        placeholder = self._placeholder_icon()
        for index in range(len(page_sizes_pt)):
            item = QListWidgetItem(placeholder, str(index + 1))
            item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
            self.addItem(item)
        QTimer.singleShot(0, self._refresh)

    def clear_document(self) -> None:
        """Descarta las miniaturas y los trabajos en curso."""
        self._generation += 1
        self._path = None
        self._widths_pt = []
        self._requested.clear()
        self._loaded.clear()
        self.blockSignals(True)
        self.clear()
        self.blockSignals(False)

    def shutdown(self) -> bool:
        """Cancela los trabajos y espera a que el hilo termine (cierra su manejador)."""
        self.clear_document()
        return self._pool.waitForDone(SHUTDOWN_WAIT_MS)

    def set_current_page(self, page: int) -> None:
        """Resalta una sola miniatura (``page`` en base 1) sin emitir ``page_requested``."""
        if not 1 <= page <= self.count():
            return
        self.blockSignals(True)
        self.setCurrentRow(page - 1)
        self.blockSignals(False)
        self.scrollToItem(self.item(page - 1))
        self._refresh()

    def current_page(self) -> int:
        row = self.currentRow()
        return row + 1 if row >= 0 else 0

    def loaded_pages(self) -> frozenset[int]:
        return frozenset(self._loaded)

    # -- carga perezosa ---------------------------------------------------------------------

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._refresh()

    def _visible_rows(self) -> tuple[int, int]:
        total = self.count()
        top = self.indexAt(QPoint(4, 4))
        bottom = self.indexAt(QPoint(4, max(4, self.viewport().height() - 4)))
        first = top.row() if top.isValid() else 0
        last = bottom.row() if bottom.isValid() else total - 1
        return min(first, last), max(first, last)

    def _refresh(self) -> None:
        total = self.count()
        if total == 0 or self._path is None:
            return
        first, last = self._visible_rows()
        window = visible_window(first, last, total, self._buffer)
        missing = [page for page in window if page not in self._requested]
        if not missing:
            return
        self._requested.update(missing)
        jobs = [(page, thumbnail_zoom_key(self._widths_pt[page])) for page in missing]
        self._pool.start(
            _ThumbnailBatch(
                self._engine,
                self._path,
                jobs,
                self._generation,
                lambda generation: generation == self._generation,
                self._thumbnail_ready.emit,
            )
        )

    def _on_ready(self, generation: int, page: int, result: RenderedPage | None) -> None:
        if generation != self._generation or page >= self.count():
            return
        self._loaded.add(page)
        if result is None:
            return  # se conserva el marcador; no se reintenta
        image = QImage(
            result.pixels,
            result.width_px,
            result.height_px,
            result.width_px * 3,
            QImage.Format.Format_RGB888,
        ).copy()
        self.item(page).setIcon(self._letterboxed_icon(image))

    def _on_row_changed(self, row: int) -> None:
        if row >= 0:
            self.page_requested.emit(row + 1)

    # -- iconos ------------------------------------------------------------------------------

    @staticmethod
    def _placeholder_icon() -> QIcon:
        pixmap = QPixmap(THUMB_WIDTH, THUMB_HEIGHT)
        pixmap.fill(_PLACEHOLDER)
        return _same_in_all_states(pixmap)

    @staticmethod
    def _letterboxed_icon(image: QImage) -> QIcon:
        scaled = image.scaled(
            THUMB_WIDTH,
            THUMB_HEIGHT,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        return _same_in_all_states(QPixmap.fromImage(scaled))

