"""Pestaña "Convertir": Word, imágenes, PDF buscable."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QStyle, QWidget

from ui import strings_es
from ui.ribbon.tool_button import RibbonToolButton


class ConvertTab(QWidget):
    to_word_requested = Signal()
    to_images_requested = Signal()
    from_images_requested = Signal()
    make_searchable_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        ribbon = strings_es.Ribbon
        self.to_word_button = RibbonToolButton(ribbon.TO_WORD, QStyle.StandardPixmap.SP_FileIcon)
        self.make_searchable_button = RibbonToolButton(
            ribbon.MAKE_SEARCHABLE, QStyle.StandardPixmap.SP_FileDialogContentsView
        )
        self.to_images_button = RibbonToolButton(
            ribbon.TO_IMAGES, QStyle.StandardPixmap.SP_DirIcon
        )
        # "Imágenes a PDF" parte de imágenes: no necesita un PDF abierto.
        self.from_images_button = RibbonToolButton(
            ribbon.FROM_IMAGES, QStyle.StandardPixmap.SP_DirOpenIcon
        )
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        for button in (
            self.to_word_button,
            self.make_searchable_button,
            self.to_images_button,
            self.from_images_button,
        ):
            layout.addWidget(button)
        layout.addStretch(1)

        self.to_word_button.clicked.connect(self.to_word_requested)
        self.to_images_button.clicked.connect(self.to_images_requested)
        self.from_images_button.clicked.connect(self.from_images_requested)
        self.make_searchable_button.clicked.connect(self.make_searchable_requested)
        self.set_document_open(False)

    @property
    def document_tools(self) -> tuple[RibbonToolButton, ...]:
        return (self.to_word_button, self.make_searchable_button, self.to_images_button)

    def set_document_open(self, document_open: bool) -> None:
        for button in self.document_tools:
            button.set_document_open(document_open)
