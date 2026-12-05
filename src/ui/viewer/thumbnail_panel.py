"""Panel lateral de miniaturas con carga perezosa en segundo plano."""
from __future__ import annotations

import logging
import threading
from collections import deque
from collections.abc import Sequence
from pathlib import Path
from typing import Final

from PySide6.QtCore import QEvent, QItemSelectionModel, QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QIcon,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPixmap,
    QResizeEvent,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QListView,
    QListWidget,
    QListWidgetItem,
    QWidget,
)

from application.ports.pdf_engine import PdfEnginePort, RenderedPage
from domain.viewport import CENTI_PERCENT_PER_UNIT, visible_window
from ui import strings_es
from ui.styles.loader import current_tokens, is_theme_change
from ui.viewer.night_reading import NIGHT_BACKGROUND, apply_night_reading_filter
from ui.viewer.thumbnail_scheduler import ThumbnailScheduler

_LOGGER = logging.getLogger("foliopdf.ui.thumbnails")

THUMB_WIDTH: Final = 96
THUMB_HEIGHT: Final = 128
GRID_WIDTH: Final = THUMB_WIDTH + 34  # celda fija: icono + margen, relleno y borde del QSS
GRID_HEIGHT: Final = THUMB_HEIGHT + 60  # icono + número de página
DEFAULT_BUFFER: Final = 5
SCROLL_DEBOUNCE_MS: Final = 45  # al desplazarse, la cola se actualiza cuando el scroll se asienta
ICON_BATCH_ROWS: Final = 16  # filas fuera de vista que se actualizan por turno al cambiar de modo
IMMEDIATE_ICON_ROWS: Final = 64  # tope de filas visibles que se actualizan en el mismo clic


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
    painter.setPen(QColor(current_tokens().border))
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


class ThumbnailPanel(QListWidget):
    """Una miniatura por página; solo se cargan las visibles más ``buffer`` antes y después."""

    page_requested = Signal(int)  # base 1
    # Filas (base 0) elegidas con Ctrl o Mayús; solo por acción de la persona, nunca por código.
    selection_edited = Signal(list)
    page_activated = Signal(int)  # doble clic en una miniatura (base 1)

    def __init__(
        self,
        engine: PdfEnginePort,
        buffer: int = DEFAULT_BUFFER,
        parent: QWidget | None = None,
        *,
        scroll_debounce_ms: int = SCROLL_DEBOUNCE_MS,
    ) -> None:
        super().__init__(parent)
        self._engine = engine
        self._buffer = buffer
        self._path: Path | None = None
        self._widths_pt: list[float] = []
        self._generation = _Generation()
        self._loaded: set[int] = set()
        self._last_wanted: tuple[int, ...] = ()  # última cola pedida al planificador
        self._night_mode = False  # lectura nocturna (estado de la sesión, lo fija la ventana)
        self._originals: dict[int, QImage] = {}  # miniaturas ya cargadas, sin filtrar (pequeñas)
        self._extending = False  # el último gesto usó Ctrl o Mayús o un arrastre (multiselección)
        self._press_pos: QPoint | None = None  # dónde se pulsó el botón izquierdo
        self._dragging = False  # el ratón se movió lo bastante para ser una selección por arrastre
        # Iconos ya construidos por modo (se reutilizan al alternar la lectura nocturna). Las filas
        # fuera de vista se actualizan en lotes pequeños (``_stale``) o al volver a entrar en vista.
        self._light_icons: dict[int, QIcon] = {}
        self._dark_icons: dict[int, QIcon] = {}
        self._stale: set[int] = set()
        self._stale_order: deque[int] = deque()
        self._seen_tokens = current_tokens()
        self._scroll_timer = QTimer(self)
        self._scroll_timer.setSingleShot(True)
        self._scroll_timer.setInterval(max(0, scroll_debounce_ms))
        self._scroll_timer.timeout.connect(self._refresh)
        self._icon_timer = QTimer(self)
        self._icon_timer.setSingleShot(True)
        self._icon_timer.setInterval(0)
        self._icon_timer.timeout.connect(self._process_icon_batch)
        # Un solo hilo con su propio manejador del documento (nunca el del visor).
        self._scheduler = ThumbnailScheduler(
            engine, self._generation, lambda generation, page, result: self._on_ready(generation, page, result), self
        )
        self.setObjectName("thumbnailPanel")
        self.setAccessibleName(strings_es.Viewer.THUMBNAILS)
        self.setViewMode(QListView.ViewMode.IconMode)
        # Cuadrícula adaptable: celdas de tamaño fijo que se reparten en 1, 2, 3… columnas según
        # el ancho del panel. Cambiar el ancho solo recoloca; no se vuelve a renderizar nada.
        self.setFlow(QListView.Flow.LeftToRight)
        self.setWrapping(True)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setSpacing(0)
        self.setGridSize(QSize(GRID_WIDTH, GRID_HEIGHT))
        self.setIconSize(QSize(THUMB_WIDTH, THUMB_HEIGHT))
        self.setUniformItemSizes(True)
        self.setMovement(QListView.Movement.Static)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setMinimumWidth(GRID_WIDTH + 24)  # una columna más la barra de desplazamiento
        self.setToolTip(strings_es.Viewer.THUMBNAILS_TOOLTIP)
        self.verticalScrollBar().valueChanged.connect(lambda _: self._on_scrolled())
        self.currentRowChanged.connect(self._on_row_changed)
        self.itemClicked.connect(self._on_item_clicked)
        self.itemSelectionChanged.connect(self._on_selection_changed)

    # -- documento ------------------------------------------------------------------------

    def set_document(self, path: Path, page_sizes_pt: Sequence[tuple[float, float]]) -> None:
        self.clear_document()
        self._path = path
        self._scheduler.open(path)  # el documento se abre una sola vez, en el hilo de trabajo
        self._widths_pt = [width for width, _ in page_sizes_pt]
        placeholder = self._placeholder_icon(self._night_mode)
        for index in range(len(page_sizes_pt)):
            item = QListWidgetItem(placeholder, str(index + 1))
            item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
            self.addItem(item)
        QTimer.singleShot(0, self._refresh)

    def clear_document(self) -> None:
        """Descarta las miniaturas y los trabajos en curso y cierra el manejador del documento."""
        self._generation.bump()
        self._scheduler.close()
        self._path = None
        self._widths_pt = []
        self._last_wanted = ()
        self._loaded.clear()
        self._originals.clear()
        self._light_icons.clear()
        self._dark_icons.clear()
        self._reset_stale()
        self._scroll_timer.stop()
        self._extending = False
        self.blockSignals(True)
        self.clear()
        self.blockSignals(False)

    def shutdown(self) -> bool:
        """Cancela los trabajos y espera a que el hilo termine (cierra su manejador)."""
        self.clear_document()
        return self._scheduler.shutdown()

    def flush(self) -> None:
        """Entrega ya las miniaturas pendientes y completa los iconos por actualizar (pruebas)."""
        self._flush_scroll()
        self._scheduler.flush()
        self._process_icon_batch(limit=None)

    def wait_idle(self, timeout_ms: int = 5000) -> bool:
        """Termina lo pendiente (scroll agrupado incluido) y espera al hilo de miniaturas."""
        self._flush_scroll()
        self._process_icon_batch(limit=None)
        return self._scheduler.wait_idle(timeout_ms)

    def _flush_scroll(self) -> None:
        """Si hay un aviso de scroll agrupado esperando, lo ejecuta ya."""
        if self._scroll_timer.isActive():
            self._scroll_timer.stop()
            self._refresh()

    def set_current_page(self, page: int) -> None:
        """Resalta una sola miniatura (``page`` en base 1) sin emitir ``page_requested``."""
        if not 1 <= page <= self.count():
            return
        self.blockSignals(True)
        if self._extending:
            # Hay una selección múltiple: se mueve el foco sin deshacerla.
            self.selectionModel().setCurrentIndex(
                self.model().index(page - 1, 0), QItemSelectionModel.SelectionFlag.NoUpdate
            )
        else:
            self.setCurrentRow(page - 1)
        self.blockSignals(False)
        self.scrollToItem(self.item(page - 1))
        self._refresh()

    def set_selected_pages(self, rows: Sequence[int]) -> None:
        """Marca ``rows`` (base 0) como seleccionadas sin emitir señales (p. ej. desde el campo
        de rango). Con una lista vacía vuelve al resalte normal de la página actual."""
        valid = [row for row in rows if 0 <= row < self.count()]
        self.blockSignals(True)
        self.clearSelection()
        self._extending = bool(valid)
        for row in valid:
            self.item(row).setSelected(True)
        if not valid and self.currentRow() >= 0:
            self.setCurrentRow(self.currentRow())
        self.blockSignals(False)

    def selected_rows(self) -> list[int]:
        """Filas (base 0) seleccionadas, de menor a mayor."""
        return sorted(self.row(item) for item in self.selectedItems())

    def current_page(self) -> int:
        row = self.currentRow()
        return row + 1 if row >= 0 else 0

    def loaded_pages(self) -> frozenset[int]:
        return frozenset(self._loaded)

    # -- carga perezosa ---------------------------------------------------------------------

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._refresh()
        QTimer.singleShot(0, self._refresh)  # al recolocarse en columnas, entran otras miniaturas

    def _visible_rows(self) -> tuple[int, int]:
        """Primera y última fila visibles. Con varias columnas se muestrea a lo ancho."""
        total = self.count()
        width, height = self.viewport().width(), self.viewport().height()
        xs = (4, max(4, width // 2), max(4, width - 4))
        top_rows = [self.indexAt(QPoint(x, 4)).row() for x in xs]
        bottom_rows = [self.indexAt(QPoint(x, max(4, height - 4))).row() for x in xs]
        first_valid = [row for row in top_rows if row >= 0]
        last_valid = [row for row in bottom_rows if row >= 0]
        first = min(first_valid) if first_valid else 0
        last = max(last_valid) if last_valid else total - 1
        return min(first, last), max(first, last)

    def _ordered_window(self) -> list[int]:
        """Filas de la ventana: visibles primero (las más cercanas al centro), luego el búfer."""
        first, last = self._visible_rows()
        window = visible_window(first, last, self.count(), self._buffer)
        center = (first + last) / 2
        return sorted(window, key=lambda page: (not first <= page <= last, abs(page - center)))

    def _on_scrolled(self) -> None:
        """Al desplazarse: los iconos ya hechos se corrigen al instante y la cola de render se
        pide cuando el scroll se asienta, sin saturarla con las páginas intermedias."""
        if self.count() == 0 or self._path is None:
            return
        self._refresh_stale_icons(self._ordered_window())
        self._scroll_timer.start()

    def _refresh(self) -> None:
        self._scroll_timer.stop()  # esta petición ya incluye lo que el scroll agrupado iba a pedir
        total = self.count()
        if total == 0 or self._path is None:
            return
        ordered = self._ordered_window()
        self._refresh_stale_icons(ordered)
        wanted = tuple(page for page in ordered if page not in self._loaded)
        if wanted == self._last_wanted:
            return
        self._last_wanted = wanted
        # Reemplaza la cola: lo que salió de vista sin renderizarse se descarta y puede volver.
        self._scheduler.request([(page, thumbnail_zoom_key(self._widths_pt[page])) for page in wanted])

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
        self._originals[page] = image
        self._light_icons.pop(page, None)
        self._dark_icons.pop(page, None)
        self._stale.discard(page)
        icon = self._icon_for(page)
        if icon is not None:
            self.item(page).setIcon(icon)

    @property
    def night_mode(self) -> bool:
        return self._night_mode

    def set_night_mode(self, enabled: bool) -> None:
        """Lectura nocturna en las miniaturas. Las filas visibles se actualizan en el acto y el
        resto en lotes pequeños (o al volver a entrar en vista); los iconos de cada modo se
        guardan, así que alternar de nuevo reutiliza los ya construidos."""
        if enabled == self._night_mode:
            return
        self._night_mode = enabled
        self._refresh_all_icons()

    # -- iconos por modo ------------------------------------------------------------------------

    def _shown(self, original: QImage) -> QImage:
        return apply_night_reading_filter(original) if self._night_mode else original

    def _icon_for(self, row: int) -> QIcon | None:
        """Icono de la miniatura cargada ``row`` para el modo vigente (``None`` si no hay imagen)."""
        cache = self._dark_icons if self._night_mode else self._light_icons
        icon = cache.get(row)
        if icon is None:
            original = self._originals.get(row)
            if original is None:
                return None
            icon = self._letterboxed_icon(self._shown(original))
            cache[row] = icon
        return icon

    def _apply_icon(self, row: int, placeholder: QIcon) -> None:
        if 0 <= row < self.count():
            self.item(row).setIcon(self._icon_for(row) or placeholder)

    def _reset_stale(self) -> None:
        self._icon_timer.stop()
        self._stale.clear()
        self._stale_order.clear()

    def _immediate_rows(self) -> list[int]:
        total = self.count()
        first, last = self._visible_rows()
        window = visible_window(first, last, total, self._buffer)
        center = (first + last) / 2
        return sorted(window, key=lambda row: abs(row - center))[:IMMEDIATE_ICON_ROWS]

    def _refresh_all_icons(self) -> None:
        """Actualiza ya las filas visibles y deja el resto para lotes pequeños."""
        self._reset_stale()
        total = self.count()
        if total == 0:
            return
        placeholder = self._placeholder_icon(self._night_mode)
        immediate = self._immediate_rows()
        for row in immediate:
            self._apply_icon(row, placeholder)
        done = set(immediate)
        rest = [row for row in range(total) if row not in done]
        self._stale = set(rest)
        self._stale_order = deque(rest)
        if rest:
            self._icon_timer.start()

    def _refresh_stale_icons(self, rows: Sequence[int]) -> None:
        """Las filas que entran en vista con un icono del otro modo se actualizan al instante."""
        if not self._stale:
            return
        placeholder = self._placeholder_icon(self._night_mode)
        for row in rows:
            if row in self._stale:
                self._stale.discard(row)
                self._apply_icon(row, placeholder)

    def _process_icon_batch(self, limit: int | None = ICON_BATCH_ROWS) -> None:
        """Un lote de filas fuera de vista; sin ``limit`` termina todo lo pendiente."""
        if not self._stale_order:
            return
        placeholder = self._placeholder_icon(self._night_mode)
        done = 0
        while self._stale_order and (limit is None or done < limit):
            row = self._stale_order.popleft()
            if row in self._stale:
                self._stale.discard(row)
                self._apply_icon(row, placeholder)
                done += 1
        if self._stale_order:
            self._icon_timer.start()
        else:
            self._icon_timer.stop()

    # -- selección ---------------------------------------------------------------------------

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self._extending = self._is_extending(event.modifiers())
        self._dragging = False
        self._press_pos = (
            event.position().toPoint() if event.button() == Qt.MouseButton.LeftButton else None
        )
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._press_pos is not None and event.buttons() & Qt.MouseButton.LeftButton:
            moved = (event.position().toPoint() - self._press_pos).manhattanLength()
            if moved >= QApplication.startDragDistance():
                # Selección por arrastre: no navega mientras se arrastra y sí informa al soltar.
                self._dragging = True
                self._extending = True
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        super().mouseReleaseEvent(event)
        if self._dragging:
            rows = self.selected_rows()
            if rows:
                self.selection_edited.emit(rows)
            else:
                self._extending = False  # arrastre sobre vacío: no hay selección que conservar
        self._dragging = False
        self._press_pos = None

    def keyPressEvent(self, event: QKeyEvent) -> None:
        self._extending = self._is_extending(event.modifiers())
        super().keyPressEvent(event)

    @staticmethod
    def _is_extending(modifiers: Qt.KeyboardModifier) -> bool:
        return bool(
            modifiers
            & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
        )

    def _on_selection_changed(self) -> None:
        if self._extending:
            self.selection_edited.emit(self.selected_rows())

    def _on_item_clicked(self, item: QListWidgetItem) -> None:
        if not self._extending:
            self.page_requested.emit(self.row(item) + 1)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        """Doble clic sin Ctrl ni Mayús en una miniatura: emite ``page_activated``.

        No se usa ``itemDoubleClicked``: el primer clic navega y vuelve a fijar la fila actual,
        y Qt descarta entonces el doble clic.
        """
        super().mouseDoubleClickEvent(event)
        if event.button() != Qt.MouseButton.LeftButton or self._is_extending(event.modifiers()):
            return
        item = self.itemAt(event.position().toPoint())
        if item is not None:
            self.page_activated.emit(self.row(item) + 1)

    def _on_row_changed(self, row: int) -> None:
        # Un clic simple navega; Ctrl o Mayús solo seleccionan y no mueven el visor.
        if row >= 0 and not self._extending:
            self.page_requested.emit(row + 1)

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if is_theme_change(event):
            if getattr(self, "_icon_timer", None) is None:
                return  # todavía en la construcción
            tokens = current_tokens()
            if tokens != self._seen_tokens:  # cambió el tema o el acento: bordes y marcadores nuevos
                self._seen_tokens = tokens
                self._light_icons.clear()
                self._dark_icons.clear()
                self._refresh_all_icons()

    # -- iconos ------------------------------------------------------------------------------

    @staticmethod
    def _placeholder_icon(night: bool = False) -> QIcon:
        pixmap = QPixmap(THUMB_WIDTH, THUMB_HEIGHT)
        pixmap.fill(NIGHT_BACKGROUND if night else QColor(current_tokens().surface_alt))
        return _same_in_all_states(pixmap)

    @staticmethod
    def _letterboxed_icon(image: QImage) -> QIcon:
        """La página, con su proporción, centrada en un lienzo fijo de THUMB_WIDTH×THUMB_HEIGHT.

        Todos los iconos miden lo mismo: con ``uniformItemSizes`` Qt calcula el alto de un solo
        elemento y lo aplica a todos, así que un icono más bajo (página horizontal) dejaría sin
        sitio el número de las páginas verticales.
        """
        return _same_in_all_states(fit_in_box(image, THUMB_WIDTH, THUMB_HEIGHT))

