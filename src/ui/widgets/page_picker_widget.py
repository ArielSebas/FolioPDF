"""Selector visual de páginas: cuadrícula compacta de miniaturas clicables con scroll interno.

Se usa junto al campo «Páginas (vacío = todas)» de los diálogos de Word, PDF a imágenes y PDF
copiable. Con ``bind_line_edit`` la selección y el texto se mantienen sincronizados en vivo:

- Clic en una miniatura la marca o desmarca; Shift + clic marca el rango desde la última
  página pulsada. El campo se actualiza en forma compacta («1-3, 5»).
- Escribir un rango válido en el campo marca las miniaturas. Un texto a medio escribir o
  inválido no cambia la selección.

Las miniaturas se piden de forma diferida (solo las visibles más un margen) a un hilo
secundario que abre su propio manejador del documento mediante el puerto ``PdfEnginePort``; el
hilo no toca Qt: deja cada página en un ``UiDispatcher`` y el ``QPixmap`` se crea en la
interfaz. Mientras llegan, cada página muestra un marcador gris. ``shutdown`` cancela los
trabajos pendientes (los diálogos lo llaman al cerrarse).
"""
from __future__ import annotations

import threading
import weakref
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import Final

from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QKeyEvent, QMouseEvent, QPixmap, QResizeEvent, QShowEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QRubberBand,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from application.ports.pdf_engine import PdfEnginePort, RenderedPage
from domain.errors import FolioError
from domain.page_range import format_page_selection, parse_page_ranges
from ui import strings_es
from ui.styles.loader import current_tokens, is_theme_change
from ui.viewer.thumbnail_panel import fit_in_box, thumbnail_zoom_key
from ui.workers.ui_dispatcher import DispatchedTask, UiDispatcher

PAGE_ROLE: Final = Qt.ItemDataRole.UserRole
ICON_WIDTH: Final = 64
ICON_HEIGHT: Final = 86
CELL_WIDTH: Final = ICON_WIDTH + 22
CELL_HEIGHT: Final = ICON_HEIGHT + 34
MIN_GRID_HEIGHT: Final = 150
LOAD_DELAY_MS: Final = 80
"""Espera tras desplazar o redimensionar antes de pedir miniaturas (evita un trabajo por píxel)."""
WAIT_ON_CLOSE_MS: Final = 5000


class _Cancel:
    def __init__(self) -> None:
        self._event = threading.Event()

    def set(self) -> None:
        self._event.set()

    def is_set(self) -> bool:
        return self._event.is_set()


def _placeholder_icon() -> QIcon:
    pixmap = QPixmap(ICON_WIDTH, ICON_HEIGHT)
    pixmap.fill(QColor(current_tokens().surface_alt))
    return QIcon(pixmap)


def _same_in_all_states(pixmap: QPixmap) -> QIcon:
    """Evita que Qt tiña la miniatura al seleccionarla (el resalte lo da el borde del QSS)."""
    icon = QIcon()
    for mode in (QIcon.Mode.Normal, QIcon.Mode.Active, QIcon.Mode.Selected):
        icon.addPixmap(pixmap, mode)
    return icon


def band_between(first: QPoint, second: QPoint) -> QRect:
    """Rectángulo que contiene ambos puntos (inclusive), en cualquier dirección de arrastre."""
    left, right = sorted((first.x(), second.x()))
    top, bottom = sorted((first.y(), second.y()))
    return QRect(left, top, right - left + 1, bottom - top + 1)


class _PageGrid(QListWidget):
    """Cuadrícula de páginas con gestos propios: Qt nunca cambia la selección por su cuenta.

    - Clic en una miniatura: ``page_clicked(página, con_Mayús)`` al soltar (si no hubo arrastre).
    - Arrastrar desde cualquier punto: recuadro que nace exactamente donde se pulsó; mientras se
      mueve emite ``band_changed`` con las páginas que toca (más las que ya estaban marcadas si
      se mantiene Ctrl).
    La selección real vive en los elementos (``setSelected``) y la gobierna ``PagePickerWidget``.
    """

    page_clicked = Signal(int, bool)  # índice base 0, ¿con Mayús?
    band_changed = Signal(list)  # páginas (base 0) bajo el recuadro + base previa si hay Ctrl

    def __init__(self) -> None:
        super().__init__()
        self._press: QPoint | None = None
        self._press_page: int | None = None
        self._press_shift = False
        self._base: set[int] = set()
        self._dragging = False
        self._band = QRubberBand(QRubberBand.Shape.Rectangle, self.viewport())

    def sizeHint(self) -> QSize:
        """Tamaño natural: unas 5 columnas y 2 filas; el diálogo decide si crece más."""
        return QSize(CELL_WIDTH * 5 + 24, CELL_HEIGHT * 2 + 8)

    def band_rect(self) -> QRect | None:
        """Recuadro de selección visible (coordenadas del viewport) o ``None``."""
        return self._band.geometry() if self._band.isVisible() else None

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        point = event.position().toPoint()
        item = self.itemAt(point)
        self._press = point
        self._press_page = int(item.data(PAGE_ROLE)) if item is not None else None
        self._press_shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        self._base = {
            int(selected.data(PAGE_ROLE)) for selected in self.selectedItems()
        } if ctrl else set()
        self._dragging = False
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        origin = self._press
        if origin is None or not event.buttons() & Qt.MouseButton.LeftButton:
            super().mouseMoveEvent(event)
            return
        point = event.position().toPoint()
        if not self._dragging:
            if (point - origin).manhattanLength() < QApplication.startDragDistance():
                event.accept()
                return
            self._dragging = True
        rect = band_between(origin, point).intersected(self.viewport().rect())
        self._band.setGeometry(rect)
        self._band.show()
        hits = {
            int(self.item(row).data(PAGE_ROLE))
            for row in range(self.count())
            if rect.intersects(self.visualItemRect(self.item(row)))
        }
        self.band_changed.emit(sorted(self._base | hits))
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton or self._press is None:
            super().mouseReleaseEvent(event)
            return
        clicked = not self._dragging and self._press_page is not None
        page, shift = self._press_page, self._press_shift
        self.cancel_gesture()
        if clicked and page is not None:
            self.page_clicked.emit(page, shift)
        event.accept()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        self.mousePressEvent(event)  # un segundo clic rápido también alterna la página

    def keyPressEvent(self, event: QKeyEvent) -> None:
        event.ignore()  # sin teclado: evita que Qt marque páginas sin avisar al texto

    def cancel_gesture(self) -> None:
        self._press = None
        self._press_page = None
        self._dragging = False
        self._band.hide()

class PagePickerWidget(QWidget):
    """Páginas base 0 de un PDF de ``total_pages`` páginas. Sin ``engine`` o ``source`` no hay
    miniaturas, solo marcadores grises numerados."""

    selection_changed = Signal()  # solo por acción de la persona (clic, Todas, Limpiar)

    def __init__(
        self,
        total_pages: int,
        engine: PdfEnginePort | None = None,
        source: Path | None = None,
        initial_pages: Iterable[int] = (),
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        text = strings_es.PagePicker
        self._total = max(0, total_pages)
        self._engine = engine
        self._source = source
        self._items: list[QListWidgetItem] = []
        self._anchor: int | None = None
        self._syncing = False
        self._rendered: set[int] = set()
        self._cancel = _Cancel()
        self._edit: QLineEdit | None = None
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._dispatcher = UiDispatcher(parent=self)
        self._load_timer = QTimer(self)
        self._load_timer.setSingleShot(True)
        self._load_timer.setInterval(LOAD_DELAY_MS)
        self._load_timer.timeout.connect(self.load_visible)

        self.hint_label = QLabel(text.HINT)
        self.hint_label.setObjectName("hintText")
        self.hint_label.setWordWrap(True)
        self.all_button = QPushButton(text.ALL.label)
        self.all_button.setToolTip(text.ALL.tooltip)
        self.clear_button = QPushButton(text.CLEAR.label)
        self.clear_button.setToolTip(text.CLEAR.tooltip)
        self.count_label = QLabel()
        self.count_label.setObjectName("hintText")

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.addWidget(self.all_button)
        top.addWidget(self.clear_button)
        top.addStretch(1)
        top.addWidget(self.count_label)

        self.grid = _PageGrid()
        self.grid.setObjectName("pagePicker")
        self.grid.setViewMode(QListView.ViewMode.IconMode)
        self.grid.setMovement(QListView.Movement.Static)
        self.grid.setResizeMode(QListView.ResizeMode.Adjust)
        self.grid.setWrapping(True)
        self.grid.setUniformItemSizes(True)
        self.grid.setSpacing(2)
        self.grid.setIconSize(QSize(ICON_WIDTH, ICON_HEIGHT))
        self.grid.setGridSize(QSize(CELL_WIDTH, CELL_HEIGHT))
        # Los gestos de `_PageGrid` son la única fuente de verdad: Qt no toca la selección
        # (ni con ratón ni con teclado); el modo solo permite que `setSelected` funcione.
        self.grid.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        self.grid.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.grid.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.grid.setMinimumHeight(MIN_GRID_HEIGHT)
        # La cuadrícula es lo único que absorbe el espacio sobrante del diálogo.
        self.grid.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        placeholder = _placeholder_icon()
        for page in range(self._total):
            item = QListWidgetItem(placeholder, text.CAPTION.format(page=page + 1))
            item.setData(PAGE_ROLE, page)
            item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
            item.setToolTip(text.ITEM_TOOLTIP)
            self.grid.addItem(item)
            self._items.append(item)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.hint_label)
        layout.addLayout(top)
        layout.addWidget(self.grid, 1)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self.grid.page_clicked.connect(self._on_page_clicked)
        self.grid.band_changed.connect(self._on_band_changed)
        self.all_button.clicked.connect(self.select_all)
        self.clear_button.clicked.connect(self.clear_selection)
        self.grid.verticalScrollBar().valueChanged.connect(self._on_scrolled)
        self.set_selected_pages(initial_pages)
        self._refresh_count()

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if is_theme_change(event):
            placeholder = _placeholder_icon()  # sigue los colores del tema
            for index, item in enumerate(self._items):
                if index not in self._rendered:
                    item.setIcon(placeholder)

    # -- estado ---------------------------------------------------------------------------
    @property
    def total_pages(self) -> int:
        return self._total

    def selected_pages(self) -> list[int]:
        """Páginas marcadas (base 0, ordenadas)."""
        return [index for index, item in enumerate(self._items) if item.isSelected()]

    def range_text(self) -> str:
        """Selección en forma compacta («1-3, 5»); vacío si no hay ninguna."""
        pages = self.selected_pages()
        return format_page_selection(pages, self._total) if pages and self._total else ""

    def set_selected_pages(self, pages: Iterable[int]) -> None:
        """Marca exactamente ``pages`` (los índices fuera de rango se ignoran). No emite señales."""
        wanted = {page for page in pages if 0 <= page < self._total}
        was_blocked = self.grid.blockSignals(True)
        try:
            for index, item in enumerate(self._items):
                item.setSelected(index in wanted)
        finally:
            self.grid.blockSignals(was_blocked)
        self._refresh_count()

    def set_range_text(self, text: str) -> bool:
        """Marca las páginas de un rango escrito. Devuelve ``False`` (sin tocar nada) si el
        texto no es válido; vacío quita la selección."""
        stripped = text.strip()
        if not stripped:
            self.set_selected_pages(())
            return True
        if self._total <= 0:
            return False
        try:
            pages = parse_page_ranges(stripped, self._total)
        except FolioError:
            return False
        self.set_selected_pages(pages)
        return True

    def select_all(self) -> None:
        self.set_selected_pages(range(self._total))
        self._anchor = None
        self.selection_changed.emit()

    def clear_selection(self) -> None:
        self.set_selected_pages(())
        self._anchor = None
        self.selection_changed.emit()

    # -- enlace con el campo de texto -------------------------------------------------------
    def bind_line_edit(self, edit: QLineEdit) -> None:
        """Sincroniza en vivo con ``edit``: el texto actual pasa a la selección y, desde ahí,
        cada cambio de uno actualiza el otro (sin bucles: ``_syncing`` corta el eco)."""
        self._edit = edit
        self.set_range_text(edit.text())
        edit.textChanged.connect(self._on_text_changed)
        self.selection_changed.connect(self._push_text)

    def _on_text_changed(self, text: str) -> None:
        if self._syncing:
            return
        self._syncing = True
        try:
            self.set_range_text(text)
        finally:
            self._syncing = False

    def _push_text(self) -> None:
        if self._edit is None or self._syncing:
            return
        self._syncing = True
        try:
            self._edit.setText(self.range_text())
        finally:
            self._syncing = False

    # -- clics ------------------------------------------------------------------------------
    def _on_page_clicked(self, page: int, shift: bool) -> None:
        if not 0 <= page < self._total:
            return
        if shift and self._anchor is not None:
            first, last = sorted((self._anchor, page))
            for index in range(first, last + 1):
                self._set_item_selected(index, True)
        else:
            item = self._items[page]
            self._set_item_selected(page, not item.isSelected())
            self._anchor = page
        self._refresh_count()
        self.selection_changed.emit()

    def _on_band_changed(self, pages: list[int]) -> None:
        self.set_selected_pages(pages)
        self._anchor = None
        self.selection_changed.emit()

    def _set_item_selected(self, index: int, selected: bool) -> None:
        was_blocked = self.grid.blockSignals(True)
        try:
            self._items[index].setSelected(selected)
        finally:
            self.grid.blockSignals(was_blocked)

    def _refresh_count(self) -> None:
        count = len(self.selected_pages())
        self.count_label.setText(
            strings_es.PagePicker.COUNT.format(count=count, total=self._total)
            if count
            else strings_es.PagePicker.COUNT_NONE
        )
        self.all_button.setEnabled(self._total > 0 and count < self._total)
        self.clear_button.setEnabled(count > 0)

    # -- miniaturas en segundo plano -----------------------------------------------------------
    def visible_rows(self, margin: int = 1) -> list[int]:
        """Páginas (base 0) visibles en la cuadrícula, con ``margin`` pantallas extra por lado."""
        viewport = self.grid.viewport()
        height = viewport.height()
        area = QRect(0, -margin * height, viewport.width(), height * (1 + 2 * margin))
        rows: list[int] = []
        for index, item in enumerate(self._items):
            if area.intersects(self.grid.visualItemRect(item)):
                rows.append(index)
        return rows

    def _on_scrolled(self, _value: int) -> None:
        self._schedule_load()

    def _schedule_load(self) -> None:
        if self._engine is not None and self._source is not None:
            self._load_timer.start()

    def load_visible(self) -> None:
        """Pide las miniaturas que faltan de las páginas visibles (cancela el pedido anterior)."""
        engine, source = self._engine, self._source
        if engine is None or source is None or self._total <= 0:
            return
        pending = [page for page in self.visible_rows() if page not in self._rendered]
        if not pending:
            return
        self._cancel.set()
        self._cancel = cancel = _Cancel()
        dispatcher = self._dispatcher
        # El hilo solo guarda una referencia débil: nunca es el último dueño del widget, así el
        # envoltorio de Qt no se destruye fuera del hilo de la interfaz.
        owner = weakref.ref(self)

        def work() -> None:
            try:
                handle = engine.open(source)
            except Exception:
                return
            try:
                for page in pending:
                    if cancel.is_set():
                        return
                    try:
                        width = engine.page_size_pt(handle, page)[0]
                        rendered: RenderedPage | None = engine.render_page(
                            handle, page, thumbnail_zoom_key(width)
                        )
                    except Exception:
                        rendered = None
                    dispatcher.post(_deliverer(owner, page, rendered, cancel))
            finally:
                handle.close()

        dispatcher.begin()
        self._pool.start(DispatchedTask(work, dispatcher))

    def _show(self, page: int, rendered: RenderedPage | None, cancel: _Cancel) -> None:
        if rendered is None or cancel.is_set() or not 0 <= page < self._total:
            return
        image = QImage(
            rendered.pixels,
            rendered.width_px,
            rendered.height_px,
            rendered.width_px * 3,
            QImage.Format.Format_RGB888,
        ).copy()
        canvas = fit_in_box(image, ICON_WIDTH, ICON_HEIGHT, Qt.AlignmentFlag.AlignVCenter)
        self._items[page].setIcon(_same_in_all_states(canvas))
        self._rendered.add(page)

    def loaded_thumbnails(self) -> int:
        return len(self._rendered)

    def wait_for_thumbnails(self, timeout_ms: int = WAIT_ON_CLOSE_MS) -> bool:
        """Espera a los trabajos en curso y entrega sus resultados (pruebas y cierre)."""
        finished = self._pool.waitForDone(timeout_ms)
        self._dispatcher.flush()
        return finished

    def shutdown(self) -> None:
        """Cancela el renderizado pendiente y espera al hilo. Llamar antes de destruir."""
        self._load_timer.stop()
        self._cancel.set()
        self._pool.waitForDone(WAIT_ON_CLOSE_MS)
        self._dispatcher.flush()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self._schedule_load()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._schedule_load()


def initial_selection(pages: Sequence[int], total_pages: int) -> list[int]:
    """Selección con la que abre un diálogo: la del panel de miniaturas si hay 2 o más páginas
    marcadas; con una sola (la página actual) o ninguna, el selector abre vacío."""
    valid = sorted({page for page in pages if 0 <= page < total_pages})
    return valid if len(valid) >= 2 else []


def _deliverer(
    owner: weakref.ref[PagePickerWidget], page: int, rendered: RenderedPage | None, cancel: _Cancel
) -> Callable[[], None]:
    def deliver() -> None:
        picker = owner()
        if picker is not None:
            picker._show(page, rendered, cancel)

    return deliver
