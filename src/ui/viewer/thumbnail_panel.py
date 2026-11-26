"""Panel lateral de miniaturas con carga perezosa en segundo plano."""
from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Final

from PySide6.QtCore import QPoint, QSize, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap, QResizeEvent
from PySide6.QtWidgets import QAbstractItemView, QListView, QListWidget, QListWidgetItem, QWidget

from application.ports.pdf_engine import PdfEnginePort, RenderedPage
from domain.viewport import CENTI_PERCENT_PER_UNIT, visible_window
from ui import strings_es
from ui.workers.ui_dispatcher import DispatchedTask, UiDispatcher

_LOGGER = logging.getLogger("foliopdf.ui.thumbnails")

THUMB_WIDTH: Final = 96
THUMB_HEIGHT: Final = 128
DEFAULT_BUFFER: Final = 5
SHUTDOWN_WAIT_MS: Final = 5000
_PLACEHOLDER: Final = QColor("#f3f4f6")
_PAGE_EDGE: Final = QColor("#cbd5e1")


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


def fit_in_box(
    image: QImage,
    width: int,
    height: int,
    valign: Qt.AlignmentFlag = Qt.AlignmentFlag.AlignBottom,
) -> QPixmap:
    """``image`` escalada sin deformar en un lienzo transparente de tamaño fijo.

    Centrada en horizontal. En vertical, ``valign`` elige ``AlignBottom`` (por defecto: apoyada
    abajo, así el número queda justo debajo de cualquier página), ``AlignVCenter`` o ``AlignTop``.
    """
    canvas = QPixmap(width, height)
    canvas.fill(Qt.GlobalColor.transparent)
    if image.isNull():
        return canvas
    inner_w, inner_h = width - 2, height - 2  # 1 px para el borde de la hoja
    scaled = image.scaled(
        inner_w, inner_h, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
    )
    x = (width - scaled.width()) // 2
    if valign == Qt.AlignmentFlag.AlignVCenter:
        y = (height - scaled.height()) // 2
    elif valign == Qt.AlignmentFlag.AlignTop:
        y = 1
    else:
        y = height - scaled.height() - 1
    painter = QPainter(canvas)
    painter.drawImage(x, y, scaled)
    painter.setPen(_PAGE_EDGE)
    painter.drawRect(x - 1, y - 1, scaled.width() + 1, scaled.height() + 1)
    painter.end()
    return canvas


class _Generation:
    """Generación vigente, legible desde el worker sin tocar ningún objeto de Qt."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._value = 0

    @property
    def value(self) -> int:
        with self._lock:
            return self._value

    def bump(self) -> int:
        with self._lock:
            self._value += 1
            return self._value


def _render_batch(
    engine: PdfEnginePort,
    path: Path,
    jobs: Sequence[tuple[int, int]],
    generation: int,
    current: _Generation,
    deliver: Callable[[int, int, RenderedPage | None], None],
) -> None:
    """Se ejecuta en el worker: abre su propio manejador, renderiza y lo cierra en ``finally``.

    ``deliver`` solo encola en el ``UiDispatcher``; nunca toca Qt.
    """
    try:
        handle = engine.open(path)
    except Exception:
        _LOGGER.warning("No se pudieron cargar las miniaturas")
        for page, _ in jobs:
            deliver(generation, page, None)
        return
    try:
        for page, zoom_key in jobs:
            if current.value != generation:
                return
            try:
                result: RenderedPage | None = engine.render_page(handle, page, zoom_key)
            except Exception:
                result = None
            deliver(generation, page, result)
    finally:
        handle.close()


class ThumbnailPanel(QListWidget):
    """Una miniatura por página; solo se cargan las visibles más ``buffer`` antes y después."""

    page_requested = Signal(int)  # base 1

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
        self._generation = _Generation()
        self._requested: set[int] = set()
        self._loaded: set[int] = set()
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._dispatcher = UiDispatcher(parent=self)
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
        self._generation.bump()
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
        finished = self._pool.waitForDone(SHUTDOWN_WAIT_MS)
        self._dispatcher.flush()
        return finished

    def flush(self) -> None:
        """Entrega ya las miniaturas pendientes (útil en pruebas)."""
        self._dispatcher.flush()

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
        engine, path, generation = self._engine, self._path, self._generation.value
        current, dispatcher = self._generation, self._dispatcher

        def deliver(gen: int, page: int, result: RenderedPage | None) -> None:
            dispatcher.post(lambda: self._on_ready(gen, page, result))

        dispatcher.begin()
        self._pool.start(
            DispatchedTask(
                lambda: _render_batch(engine, path, jobs, generation, current, deliver),
                dispatcher,
            )
        )

    def _on_ready(self, generation: int, page: int, result: RenderedPage | None) -> None:
        if generation != self._generation.value or page >= self.count():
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
        """La página, con su proporción, centrada en un lienzo fijo de THUMB_WIDTH×THUMB_HEIGHT.

        Todos los iconos miden lo mismo: con ``uniformItemSizes`` Qt calcula el alto de un solo
        elemento y lo aplica a todos, así que un icono más bajo (página horizontal) dejaría sin
        sitio el número de las páginas verticales.
        """
        return _same_in_all_states(fit_in_box(image, THUMB_WIDTH, THUMB_HEIGHT))

