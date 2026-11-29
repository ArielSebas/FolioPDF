"""Pestaña "Herramientas": utilidades que trabajan sobre el PDF abierto (hoy, comprimir)."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QWidget

from ui import strings_es
from ui.ribbon.tool_button import RibbonToolButton


class ToolsTab(QWidget):
    """Una fila de botones grandes, igual que «Convertir». Pensada para sumar más herramientas
    sin saturar «Cortar y Organizar» ni «Convertir»."""

    compress_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        ribbon = strings_es.Ribbon
        self.compress_button = RibbonToolButton(ribbon.COMPRESS, "compress")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.addWidget(self.compress_button, 0, Qt.AlignmentFlag.AlignTop)
        layout.addStretch(1)
        self.compress_button.clicked.connect(self.compress_requested)
        self.set_document_open(False)

    @property
    def document_tools(self) -> tuple[RibbonToolButton, ...]:
        return (self.compress_button,)

    def set_document_open(self, document_open: bool) -> None:
        for button in self.document_tools:
            button.set_document_open(document_open)
