"""Pestaña "Unir": lista reordenable de PDFs y botón "Unir"."""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from domain.operations import MAX_MERGE_FILES
from ui import strings_es
from ui.ribbon.tool_button import RibbonToolButton
from ui.widgets.merge_list_widget import MergeListWidget


class MergeTab(QWidget):
    merge_requested = Signal(list)  # list[Path], en el orden de la lista
    add_requested = Signal()
    order_changed = Signal()
    encrypted_rejected = Signal(list)  # list[str]: PDFs protegidos que no se agregaron

    def __init__(
        self,
        max_files: int = MAX_MERGE_FILES,
        parent: QWidget | None = None,
        is_encrypted: Callable[[Path], bool] | None = None,
    ) -> None:
        super().__init__(parent)
        ribbon = strings_es.Ribbon
        self.list_widget = MergeListWidget(max_files, is_encrypted=is_encrypted)
        self.list_widget.encrypted_rejected.connect(self.encrypted_rejected)
        self.add_button = RibbonToolButton(ribbon.ADD_FILES, "add")
        self.remove_button = RibbonToolButton(ribbon.REMOVE_FILE, "remove")
        self.remove_all_button = RibbonToolButton(ribbon.REMOVE_ALL, "remove_all")
        self.merge_button = RibbonToolButton(ribbon.MERGE, "merge")

        buttons = QVBoxLayout()
        row = QHBoxLayout()
        row.addWidget(self.add_button)
        row.addWidget(self.remove_button)
        row.addWidget(self.remove_all_button)
        row.addWidget(self.merge_button)
        buttons.addLayout(row)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.addWidget(self.list_widget, 1, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(buttons)

        self.add_button.clicked.connect(self.add_requested)
        self.remove_button.clicked.connect(self.remove_selected)
        self.remove_all_button.clicked.connect(self.clear)
        self.merge_button.clicked.connect(self._emit_merge)
        self.list_widget.order_changed.connect(self._on_list_changed)
        self.list_widget.itemSelectionChanged.connect(self._refresh_buttons)
        self._refresh_buttons()

    def files(self) -> list[Path]:
        """Archivos en el orden exacto en que aparecen en la lista."""
        return self.list_widget.paths()

    def add_files(self, paths: list[Path]) -> int:
        """Agrega PDFs al final hasta el máximo. Devuelve cuántos se agregaron."""
        return self.list_widget.add_paths(paths)

    def set_encryption_check(self, check: Callable[[Path], bool] | None) -> None:
        """Comprobación opcional para rechazar PDFs cifrados al agregarlos o arrastrarlos."""
        self.list_widget.set_encryption_check(check)

    def remove_selected(self) -> None:
        self.list_widget.remove_selected()

    def clear(self) -> None:
        self.list_widget.clear_items()

    def set_operation_enabled(self, enabled: bool) -> None:
        self.setEnabled(enabled)

    def _emit_merge(self) -> None:
        self.merge_requested.emit(self.files())

    def _on_list_changed(self) -> None:
        self._refresh_buttons()
        self.order_changed.emit()

    def _refresh_buttons(self) -> None:
        """"Unir" queda bloqueado con tooltip mientras haya menos de 2 archivos (req. 3.5)."""
        reason = None if self.list_widget.has_enough() else strings_es.Ribbon.MERGE_NEEDS_TWO_TOOLTIP
        self.merge_button.set_blocked(reason)
        self.remove_button.setEnabled(bool(self.list_widget.selectedItems()))
        self.remove_all_button.setEnabled(self.list_widget.count() > 0)
