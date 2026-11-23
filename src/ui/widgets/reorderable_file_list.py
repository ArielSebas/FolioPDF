"""Lista de archivos reordenable con arrastrar y soltar, con límites de cantidad."""
from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent
from PySide6.QtWidgets import QAbstractItemView, QListWidget, QListWidgetItem, QWidget

from domain.operations import move_item

_PATH_ROLE = Qt.ItemDataRole.UserRole


class ReorderableFileList(QListWidget):
    """El orden de la lista es el orden de la operación.

    Reordenar arrastrando usa ``domain.operations.move_item``. También acepta archivos
    soltados desde el Explorador, filtrados por extensión y limitados a ``max_items``.
    """

    order_changed = Signal()
    items_omitted = Signal(int)  # cuántos archivos no entraron por superar el máximo

    def __init__(
        self,
        suffixes: frozenset[str],
        min_items: int,
        max_items: int,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._suffixes = suffixes
        self.min_items = min_items
        self.max_items = max_items
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)

    # -- contenido --------------------------------------------------------------------------

    def paths(self) -> list[Path]:
        """Archivos en el orden exacto en que aparecen."""
        return [Path(str(self.item(row).data(_PATH_ROLE))) for row in range(self.count())]

    def has_enough(self) -> bool:
        return self.count() >= self.min_items

    def add_paths(self, paths: Iterable[Path]) -> int:
        """Agrega al final los archivos con extensión admitida hasta el máximo.

        Devuelve cuántos se agregaron y emite ``items_omitted`` si alguno no cupo.
        """
        added = 0
        omitted = 0
        for path in paths:
            if path.suffix.lower() not in self._suffixes:
                continue
            if self.count() >= self.max_items:
                omitted += 1
                continue
            item = QListWidgetItem(path.name)
            item.setData(_PATH_ROLE, str(path))
            item.setToolTip(str(path))
            self.addItem(item)
            added += 1
        if omitted:
            self.items_omitted.emit(omitted)
        if added:
            self.order_changed.emit()
        return added

    def remove_selected(self) -> None:
        row = self.currentRow()
        if row < 0 or not self.selectedItems():
            return
        self.takeItem(row)
        self.order_changed.emit()

    def clear_items(self) -> None:
        self.clear()
        self.order_changed.emit()

    def move_to(self, from_row: int, to_row: int) -> None:
        """Mueve el elemento de ``from_row`` para que quede en ``to_row`` (``move_item``)."""
        if from_row == to_row:
            return
        ordered = move_item(self.paths(), from_row, to_row)
        self.blockSignals(True)
        self.clear()
        for path in ordered:
            item = QListWidgetItem(path.name)
            item.setData(_PATH_ROLE, str(path))
            item.setToolTip(str(path))
            self.addItem(item)
        self.setCurrentRow(to_row)
        self.blockSignals(False)
        self.order_changed.emit()

    # -- arrastrar y soltar --------------------------------------------------------------------

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls() or event.source() is self:
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        if event.mimeData().hasUrls() or event.source() is self:
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        if event.source() is self:
            self._drop_internal(event)
            return
        mime = event.mimeData()
        if mime.hasUrls():
            event.acceptProposedAction()
            self.add_paths(Path(url.toLocalFile()) for url in mime.urls() if url.isLocalFile())
        else:
            event.ignore()

    def target_row_for(self, position: QPoint) -> int:
        """Fila de inserción (antes de la fila devuelta) según la posición del cursor."""
        index = self.indexAt(position)
        if not index.isValid():
            return self.count()
        below = position.y() > self.visualRect(index).center().y()
        return index.row() + (1 if below else 0)

    def _drop_internal(self, event: QDropEvent) -> None:
        source_row = self.currentRow()
        # Se atiende el movimiento aquí; "ignorar" evita que Qt borre el elemento de origen.
        event.setDropAction(Qt.DropAction.IgnoreAction)
        event.accept()
        if source_row < 0 or self.count() == 0:
            return
        insert_before = self.target_row_for(event.position().toPoint())
        destination = insert_before - 1 if insert_before > source_row else insert_before
        destination = max(0, min(destination, self.count() - 1))
        self.move_to(source_row, destination)
