"""Pestaña "Herramientas": comprimir, proteger, quitar contraseña, numerar y marca de agua."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QWidget

from ui import strings_es
from ui.ribbon.tool_button import RibbonToolButton


class ToolsTab(QWidget):
    """Una fila de botones grandes, igual que «Convertir».

    Todos necesitan un PDF abierto salvo «Quitar contraseña»: si el PDF abierto está protegido
    lo usa y, si no, deja elegir el archivo. Con una operación en curso, la ventana bloquea la
    pestaña entera.
    """

    compress_requested = Signal()
    protect_requested = Signal()
    unlock_requested = Signal()
    number_pages_requested = Signal()
    watermark_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        ribbon = strings_es.Ribbon
        self.compress_button = RibbonToolButton(ribbon.COMPRESS, "compress")
        self.protect_button = RibbonToolButton(ribbon.PROTECT, "lock_closed")
        self.unlock_button = RibbonToolButton(ribbon.UNLOCK, "lock_open")
        self.number_pages_button = RibbonToolButton(ribbon.NUMBER_PAGES, "number_pages")
        self.watermark_button = RibbonToolButton(ribbon.WATERMARK, "watermark")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        for button in (
            self.compress_button,
            self.protect_button,
            self.unlock_button,
            self.number_pages_button,
            self.watermark_button,
        ):
            layout.addWidget(button, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addStretch(1)
        self.compress_button.clicked.connect(self.compress_requested)
        self.protect_button.clicked.connect(self.protect_requested)
        self.unlock_button.clicked.connect(self.unlock_requested)
        self.number_pages_button.clicked.connect(self.number_pages_requested)
        self.watermark_button.clicked.connect(self.watermark_requested)
        self.set_document_open(False)

    @property
    def document_tools(self) -> tuple[RibbonToolButton, ...]:
        return (
            self.compress_button,
            self.protect_button,
            self.number_pages_button,
            self.watermark_button,
        )

    def set_document_open(self, document_open: bool) -> None:
        for button in self.document_tools:
            button.set_document_open(document_open)
