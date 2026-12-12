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
    pages_requested = Signal(int)  # fila de la tarjeta cuyas páginas se quieren elegir
    order_changed = Signal()
    pages_changed = Signal()  # cambió la selección de páginas de alguna tarjeta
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
        self.pages_button = RibbonToolButton(ribbon.MERGE_PAGES, "merge_pages")
        self.merge_button = RibbonToolButton(ribbon.MERGE, "merge")

        buttons = QVBoxLayout()
        row = QHBoxLayout()
        row.addWidget(self.add_button)
        row.addWidget(self.remove_button)
        row.addWidget(self.remove_all_button)
        row.addWidget(self.pages_button)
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
        self.pages_button.clicked.connect(self._emit_pages)
        self.list_widget.itemDoubleClicked.connect(
            lambda item: self.pages_requested.emit(self.list_widget.row(item))
        )
        self.list_widget.order_changed.connect(self._on_list_changed)
        self.list_widget.itemSelectionChanged.connect(self._refresh_buttons)
        self._refresh_buttons()

    def files(self) -> list[Path]:
        """Archivos en el orden exacto en que aparecen en la lista."""
        return self.list_widget.paths()

    def page_selections(self) -> list[tuple[int, ...] | None]:
        """Páginas elegidas de cada archivo, en el orden de la lista (``None`` = todas)."""
        return self.list_widget.page_selections()

    def selection_at(self, row: int) -> tuple[int, ...] | None:
        return self.list_widget.selection_at(row)

    def set_file_pages(
        self, row: int, pages: tuple[int, ...] | None, total_pages: int | None = None
    ) -> None:
        """Guarda las páginas de la tarjeta ``row`` (``None`` = todas)."""
        self.list_widget.set_selection_at(row, pages, total_pages)
        self._refresh_buttons()
        self.pages_changed.emit()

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

    def _emit_pages(self) -> None:
        selected = self.list_widget.selectedItems()
        if len(selected) == 1:
            self.pages_requested.emit(self.list_widget.row(selected[0]))

    def _on_list_changed(self) -> None:
        self._refresh_buttons()
        self.order_changed.emit()

    def _refresh_buttons(self) -> None:
        """"Unir" queda bloqueado con tooltip mientras haya menos de 2 archivos (req. 3.5)."""
        reason = None if self.list_widget.has_enough() else strings_es.Ribbon.MERGE_NEEDS_TWO_TOOLTIP
        self.merge_button.set_blocked(reason)
        self.remove_button.setEnabled(bool(self.list_widget.selectedItems()))
        selected = self.list_widget.selectedItems()
        if len(selected) == 1:
            self.pages_button.set_blocked(None)
            row = self.list_widget.row(selected[0])
            name = self.files()[row].name
            label = self.list_widget.selection_label_at(row)
            ribbon = strings_es.Ribbon
            self.pages_button.setToolTip(
                ribbon.MERGE_PAGES_TIP_ALL.format(name=name)
                if self.list_widget.selection_at(row) is None
                else ribbon.MERGE_PAGES_TIP_SOME.format(name=name, label=label)
            )
        else:
            self.pages_button.set_blocked(strings_es.Ribbon.MERGE_PAGES_NEEDS_ONE)
        self.remove_all_button.setEnabled(self.list_widget.count() > 0)
