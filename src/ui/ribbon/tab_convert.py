"""Pestaña "Convertir": Word, Markdown (menú), detectar texto (escaneados), imágenes."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QMenu, QToolButton, QWidget

from ui import strings_es
from ui.ribbon.tool_button import RibbonToolButton

MARKDOWN_MIN_WIDTH = 88  # 72 px de un botón normal más el sitio de la flecha del menú


class ConvertTab(QWidget):
    to_word_requested = Signal()
    to_markdown_requested = Signal()
    from_markdown_requested = Signal()
    to_images_requested = Signal()
    from_images_requested = Signal()
    make_searchable_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        ribbon = strings_es.Ribbon
        self.to_word_button = RibbonToolButton(ribbon.TO_WORD, "word")
        # «Markdown» agrupa dos acciones. «Markdown a PDF» no necesita un PDF abierto, así que el
        # botón queda fuera de ``document_tools``: solo «PDF a Markdown» espera un documento.
        self.markdown_button = RibbonToolButton(ribbon.MARKDOWN, "markdown")
        self.markdown_menu = QMenu(self.markdown_button)
        self.to_markdown_action = self.markdown_menu.addAction(ribbon.TO_MARKDOWN.label)
        self.to_markdown_action.setToolTip(ribbon.TO_MARKDOWN.tooltip)
        self.from_markdown_action = self.markdown_menu.addAction(ribbon.FROM_MARKDOWN.label)
        self.from_markdown_action.setToolTip(ribbon.FROM_MARKDOWN.tooltip)
        self.markdown_button.setMenu(self.markdown_menu)
        self.markdown_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.markdown_button.setMinimumWidth(MARKDOWN_MIN_WIDTH)
        self.make_searchable_button = RibbonToolButton(ribbon.MAKE_SEARCHABLE, "searchable")
        self.to_images_button = RibbonToolButton(ribbon.TO_IMAGES, "to_images")
        # "Imágenes a PDF" parte de imágenes: no necesita un PDF abierto.
        self.from_images_button = RibbonToolButton(ribbon.FROM_IMAGES, "from_images")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        buttons = (
            self.to_word_button,
            self.markdown_button,
            self.make_searchable_button,
            self.to_images_button,
            self.from_images_button,
        )
        # «Detectar texto (escaneados)» va en 2 líneas: todos reservan el mismo alto para que
        # los 5 iconos queden nivelados (Qt dibuja el icono arriba y centra el texto debajo).
        # Centrados en vertical, igual que el resto de pestañas, para compartir el mismo eje.
        lines = max(button.text().count("\n") + 1 for button in buttons)
        for button in buttons:
            button.reserve_label_lines(lines)
            layout.addWidget(button, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addStretch(1)

        self.to_word_button.clicked.connect(self.to_word_requested)
        self.to_markdown_action.triggered.connect(self.to_markdown_requested)
        self.from_markdown_action.triggered.connect(self.from_markdown_requested)
        self.to_images_button.clicked.connect(self.to_images_requested)
        self.from_images_button.clicked.connect(self.from_images_requested)
        self.make_searchable_button.clicked.connect(self.make_searchable_requested)
        self.set_document_open(False)

    @property
    def document_tools(self) -> tuple[RibbonToolButton, ...]:
        return (
            self.to_word_button,
            self.make_searchable_button,
            self.to_images_button,
        )

    def set_document_open(self, document_open: bool) -> None:
        for button in self.document_tools:
            button.set_document_open(document_open)
        # Solo «PDF a Markdown» necesita el documento; «Markdown a PDF» siempre está disponible.
        self.to_markdown_action.setEnabled(document_open)
        self.to_markdown_action.setToolTip(
            strings_es.Ribbon.TO_MARKDOWN.tooltip
            if document_open
            else strings_es.Ribbon.NEEDS_DOCUMENT_TOOLTIP
        )
