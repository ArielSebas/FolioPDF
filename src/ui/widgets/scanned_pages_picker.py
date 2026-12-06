"""Selector visual de páginas escaneadas: una miniatura con casilla por página.

Todas las páginas escaneadas del documento tienen su casilla; el rango elegido solo decide
cuáles se ven. Quitar la marca a una página la deja como imagen en el Word (sin OCR), y esa
decisión se conserva aunque la persona cambie el rango y vuelva a incluir la página.

Las miniaturas se renderizan en un hilo secundario que abre su propio manejador del documento
y lo cierra en ``finally``. El hilo no toca Qt: deja cada página en un ``UiDispatcher`` y el
``QPixmap`` se crea en la interfaz. Mientras llegan, cada página muestra un marcador gris.
Todas las casillas existen desde el principio y la lista se desplaza: no hay tope de páginas.
"""
from __future__ import annotations

import threading
from collections.abc import Callable, Collection, Sequence
from pathlib import Path
from typing import Any, Final

from PySide6.QtCore import QEvent, QSize, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QMouseEvent, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QLabel,
    QListView,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from application.ports.pdf_engine import PdfEnginePort, RenderedPage
from ui import strings_es
from ui.styles.loader import current_tokens, is_theme_change
from ui.viewer.thumbnail_panel import THUMB_HEIGHT, THUMB_WIDTH, fit_in_box, thumbnail_zoom_key
from ui.workers.ui_dispatcher import DispatchedTask, UiDispatcher

PAGE_ROLE: Final = Qt.ItemDataRole.UserRole
RENDER_DELAY_MS: Final = 200
"""Espera tras cambiar el rango antes de pedir más miniaturas (evita un trabajo por tecla)."""
WAIT_ON_CLOSE_MS: Final = 5000


class _Cancel:
    def __init__(self) -> None:
        self._event = threading.Event()

    def set(self) -> None:
        self._event.set()

    def is_set(self) -> bool:
        return self._event.is_set()


class _ClickToggleList(QListWidget):
    """Lista de miniaturas: un clic en cualquier parte de la miniatura marca o desmarca."""

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            item = self.itemAt(event.position().toPoint())
            if item is not None and item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
                state = (
                    Qt.CheckState.Unchecked
                    if item.checkState() == Qt.CheckState.Checked
                    else Qt.CheckState.Checked
                )
                item.setCheckState(state)
                self.setCurrentItem(item)
                event.accept()
                return
        super().mousePressEvent(event)


def _placeholder() -> QIcon:
    pixmap = QPixmap(THUMB_WIDTH, THUMB_HEIGHT)
    pixmap.fill(QColor(current_tokens().surface_alt))
    return QIcon(pixmap)


class ScannedPagesPicker(QWidget):
    """``scanned_pages`` son índices base 0. Sin ``engine`` o ``source`` no hay miniaturas."""

    selection_changed = Signal()

    def __init__(
        self,
        engine: PdfEnginePort | None,
        source: Path | None,
        scanned_pages: Sequence[int],
        parent: QWidget | None = None,
        *,
        texts: Any = None,
    ) -> None:
        super().__init__(parent)
        # Word y Markdown usan el mismo selector con sus propios textos (mismos nombres).
        text = texts if texts is not None else strings_es.WordDialog
        self._text = text
        self._engine = engine
        self._source = source
        self._pages = sorted(set(scanned_pages))
        self._visible: list[int] = list(self._pages)
        self._unchecked: set[int] = set()
        self._rendered: set[int] = set()
        self._items: dict[int, QListWidgetItem] = {}
        self._cancel = _Cancel()
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._dispatcher = UiDispatcher(parent=self)
        self._render_timer = QTimer(self)
        self._render_timer.setSingleShot(True)
        self._render_timer.setInterval(RENDER_DELAY_MS)
        self._render_timer.timeout.connect(self.start_rendering)

        self.hint_label = QLabel(text.PICKER_HINT)
        self.hint_label.setObjectName("hintText")
        self.hint_label.setWordWrap(True)

        self.mark_all_button = QPushButton(text.MARK_ALL.label)
        self.mark_all_button.setToolTip(text.MARK_ALL.tooltip)
        self.unmark_all_button = QPushButton(text.UNMARK_ALL.label)
        self.unmark_all_button.setToolTip(text.UNMARK_ALL.tooltip)
        self.count_label = QLabel()
        self.count_label.setObjectName("hintText")

        top = QHBoxLayout()
        top.addWidget(self.mark_all_button)
        top.addWidget(self.unmark_all_button)
        top.addStretch(1)
        top.addWidget(self.count_label)

        self.list = _ClickToggleList()
        self.list.setObjectName("scannedPages")
        self.list.setViewMode(QListView.ViewMode.IconMode)
        self.list.setMovement(QListView.Movement.Static)
        self.list.setResizeMode(QListView.ResizeMode.Adjust)
        self.list.setWrapping(True)
        self.list.setUniformItemSizes(True)
        self.list.setSpacing(8)
        self.list.setIconSize(QSize(THUMB_WIDTH, THUMB_HEIGHT))
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list.setMinimumHeight(230)
        icon = _placeholder()
        for page in self._pages:
            item = QListWidgetItem(icon, text.PICKER_CAPTION.format(page=page + 1))
            item.setData(PAGE_ROLE, page)
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
            item.setToolTip(text.PICKER_ITEM_TOOLTIP)
            self.list.addItem(item)
            self._items[page] = item

        self.empty_label = QLabel(text.PICKER_EMPTY)
        self.empty_label.setObjectName("hintText")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.hint_label)
        layout.addLayout(top)
        layout.addWidget(self.list, 1)
        layout.addWidget(self.empty_label)

        self.mark_all_button.clicked.connect(lambda: self._set_all(Qt.CheckState.Checked))
        self.unmark_all_button.clicked.connect(lambda: self._set_all(Qt.CheckState.Unchecked))
        self.list.itemChanged.connect(self._on_item_changed)
        self._refresh()
        self.start_rendering()

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if is_theme_change(event):
            icon = _placeholder()  # sigue los colores del tema
            for page, item in self._items.items():
                if page not in self._rendered:
                    item.setIcon(icon)
                if page in self._unchecked:
                    item.setBackground(QColor(current_tokens().warn_bg))

    # -- estado -------------------------------------------------------------------------------

    def visible_pages(self) -> list[int]:
        """Páginas escaneadas del rango actual (base 0, ordenadas)."""
        return list(self._visible)

    def checked_pages(self) -> list[int]:
        """Páginas visibles que se convertirán a texto."""
        return [page for page in self._visible if page not in self._unchecked]

    def keep_as_image(self) -> frozenset[int]:
        """Páginas visibles sin marca: quedan como imagen. Las de fuera del rango no cuentan."""
        return frozenset(page for page in self._visible if page in self._unchecked)

    def set_visible_pages(self, pages: Collection[int] | None) -> None:
        """Muestra solo las páginas escaneadas que están en ``pages`` (``None`` = todas).

        Conserva las marcas de las páginas ocultas para cuando vuelvan a estar en el rango.
        """
        allowed = None if pages is None else set(pages)
        self._visible = [page for page in self._pages if allowed is None or page in allowed]
        shown = set(self._visible)
        for page, item in self._items.items():
            item.setHidden(page not in shown)
        self._refresh()
        self.selection_changed.emit()
        if self._engine is not None and self._source is not None:
            self._render_timer.start()

    def _set_all(self, state: Qt.CheckState) -> None:
        self.list.blockSignals(True)
        try:
            for page in self._visible:
                self._items[page].setCheckState(state)
                self._track(page, state)
        finally:
            self.list.blockSignals(False)
        self._refresh()
        self.selection_changed.emit()

    def _on_item_changed(self, item: QListWidgetItem) -> None:
        self._track(int(item.data(PAGE_ROLE)), item.checkState())
        self._refresh()
        self.selection_changed.emit()

    def _track(self, page: int, state: Qt.CheckState) -> None:
        if state == Qt.CheckState.Checked:
            self._unchecked.discard(page)
        else:
            self._unchecked.add(page)
        self._items[page].setBackground(
            QColor(current_tokens().warn_bg)  # fondo de la página que queda como imagen
            if state != Qt.CheckState.Checked
            else QColor(Qt.GlobalColor.transparent)
        )

    def _refresh(self) -> None:
        total = len(self._visible)
        self.count_label.setText(
            self._text.PICKER_COUNT.format(selected=len(self.checked_pages()), total=total)
        )
        self.empty_label.setVisible(total == 0)
        self.list.setVisible(total > 0)
        self.mark_all_button.setEnabled(total > 0)
        self.unmark_all_button.setEnabled(total > 0)

    # -- miniaturas en segundo plano -------------------------------------------------------------

    def start_rendering(self) -> None:
        """Pide las miniaturas que faltan de las páginas visibles (cancela el pedido anterior)."""
        engine, source = self._engine, self._source
        if engine is None or source is None:
            return
        pending = [page for page in self._visible if page not in self._rendered]
        if not pending:
            return
        self._cancel.set()
        self._cancel = cancel = _Cancel()
        dispatcher = self._dispatcher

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
                    dispatcher.post(self._deliverer(page, rendered, cancel))
            finally:
                handle.close()

        dispatcher.begin()
        self._pool.start(DispatchedTask(work, dispatcher))

    def _deliverer(self, page: int, rendered: RenderedPage | None, cancel: _Cancel) -> Callable[[], None]:
        return lambda: self._show(page, rendered, cancel)

    def _show(self, page: int, rendered: RenderedPage | None, cancel: _Cancel) -> None:
        if rendered is None or cancel.is_set():
            return
        image = QImage(
            rendered.pixels,
            rendered.width_px,
            rendered.height_px,
            rendered.width_px * 3,
            QImage.Format.Format_RGB888,
        ).copy()
        item = self._items.get(page)
        if item is None:
            return
        # Centrada en vertical: las páginas horizontales no quedan pegadas abajo.
        canvas = fit_in_box(image, THUMB_WIDTH, THUMB_HEIGHT, Qt.AlignmentFlag.AlignVCenter)
        item.setIcon(QIcon(canvas))
        self._rendered.add(page)

    def loaded_thumbnails(self) -> int:
        return len(self._rendered)

    def wait_for_thumbnails(self, timeout_ms: int = WAIT_ON_CLOSE_MS) -> bool:
        finished = self._pool.waitForDone(timeout_ms)
        self._dispatcher.flush()
        return finished

    def shutdown(self) -> None:
        """Cancela el renderizado y espera al hilo. Llamar antes de destruir el widget."""
        self._render_timer.stop()
        self._cancel.set()
        self._pool.waitForDone(WAIT_ON_CLOSE_MS)
        self._dispatcher.flush()
