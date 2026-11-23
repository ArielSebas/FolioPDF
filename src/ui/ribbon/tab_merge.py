"""Pestaña "Unir": lista reordenable de PDFs y botón "Unir"."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QStyle,
    QVBoxLayout,
    QWidget,
)

from domain.operations import MAX_MERGE_FILES, MIN_MERGE_FILES
from ui import strings_es
from ui.ribbon.tool_button import RibbonToolButton

_PATH_ROLE = Qt.ItemDataRole.UserRole
_PDF_SUFFIX = ".pdf"


class MergeListWidget(QListWidget):
    """Lista que se reordena arrastrando y acepta PDFs soltados desde el Explorador."""

    files_dropped = Signal(list)  # list[Path]

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setAcceptDrops(True)
        self.setToolTip(strings_es.Ribbon.MERGE_LIST_HINT)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        mime = event.mimeData()
        if mime.hasUrls():
            paths = [Path(url.toLocalFile()) for url in mime.urls() if url.isLocalFile()]
            event.acceptProposedAction()
            self.files_dropped.emit(paths)
        else:
            super().dropEvent(event)


class MergeTab(QWidget):
    merge_requested = Signal(list)  # list[Path], en el orden de la lista
    add_requested = Signal()
    order_changed = Signal()

    def __init__(self, max_files: int = MAX_MERGE_FILES, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._max_files = max_files
        ribbon = strings_es.Ribbon
        self.list_widget = MergeListWidget()
        self.list_widget.setMaximumHeight(96)
        self.add_button = RibbonToolButton(ribbon.ADD_FILES, QStyle.StandardPixmap.SP_FileIcon)
        self.remove_button = RibbonToolButton(
            ribbon.REMOVE_FILE, QStyle.StandardPixmap.SP_TrashIcon
        )
        self.merge_button = RibbonToolButton(ribbon.MERGE, QStyle.StandardPixmap.SP_DialogApplyButton)

        buttons = QVBoxLayout()
        row = QHBoxLayout()
        row.addWidget(self.add_button)
        row.addWidget(self.remove_button)
        row.addWidget(self.merge_button)
        buttons.addLayout(row)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.addWidget(self.list_widget, 1)
        layout.addLayout(buttons)

        self.add_button.clicked.connect(self.add_requested)
        self.remove_button.clicked.connect(self.remove_selected)
        self.merge_button.clicked.connect(self._emit_merge)
        self.list_widget.files_dropped.connect(self._on_files_dropped)
        model = self.list_widget.model()
        model.rowsMoved.connect(lambda *_: self.order_changed.emit())
        self.list_widget.itemSelectionChanged.connect(self._refresh_buttons)
        self._refresh_buttons()

    def files(self) -> list[Path]:
        """Archivos en el orden exacto en que aparecen en la lista."""
        return [
            Path(str(self.list_widget.item(row).data(_PATH_ROLE)))
            for row in range(self.list_widget.count())
        ]

    def add_files(self, paths: list[Path]) -> int:
        """Agrega PDFs al final hasta el máximo. Devuelve cuántos se agregaron."""
        added = 0
        for path in paths:
            if self.list_widget.count() >= self._max_files:
                break
            if path.suffix.lower() != _PDF_SUFFIX:
                continue
            item = QListWidgetItem(path.name)
            item.setData(_PATH_ROLE, str(path))
            item.setToolTip(str(path))
            self.list_widget.addItem(item)
            added += 1
        self._refresh_buttons()
        if added:
            self.order_changed.emit()
        return added

    def remove_selected(self) -> None:
        for item in self.list_widget.selectedItems():
            self.list_widget.takeItem(self.list_widget.row(item))
        self._refresh_buttons()
        self.order_changed.emit()

    def clear(self) -> None:
        self.list_widget.clear()
        self._refresh_buttons()

    def set_operation_enabled(self, enabled: bool) -> None:
        self.setEnabled(enabled)

    def _on_files_dropped(self, paths: list[Path]) -> None:
        self.add_files(paths)

    def _emit_merge(self) -> None:
        self.merge_requested.emit(self.files())

    def _refresh_buttons(self) -> None:
        """"Unir" queda bloqueado con tooltip mientras haya menos de 2 archivos (req. 3.5)."""
        enough = self.list_widget.count() >= MIN_MERGE_FILES
        self.merge_button.set_blocked(None if enough else strings_es.Ribbon.MERGE_NEEDS_TWO_TOOLTIP)
        self.remove_button.setEnabled(bool(self.list_widget.selectedItems()))
