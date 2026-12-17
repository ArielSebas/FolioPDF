"""Pestaña "Convertir": Word, Markdown (menú), EPUB (menú), detectar texto, imágenes."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QHBoxLayout, QMenu, QToolButton, QWidget

from ui import strings_es
from ui.ribbon.tool_button import RibbonToolButton

MENU_BUTTON_MIN_WIDTH = 88  # 72 px de un botón normal más el sitio de la flecha del menú


class ConvertTab(QWidget):
    to_word_requested = Signal()
    to_markdown_requested = Signal()
    from_markdown_requested = Signal()
    to_epub_requested = Signal()
    from_epub_requested = Signal()
    to_images_requested = Signal()
    from_images_requested = Signal()
    make_searchable_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        ribbon = strings_es.Ribbon
        self.to_word_button = RibbonToolButton(ribbon.TO_WORD, "word")
        # «Markdown» y «EPUB» agrupan dos acciones cada uno. Las de crear un PDF («Markdown a PDF»,
        # «EPUB a PDF») no necesitan un PDF abierto, así que los botones quedan fuera de
        # ``document_tools``: solo las acciones que parten de un PDF esperan un documento.
        self.markdown_button = RibbonToolButton(ribbon.MARKDOWN, "markdown")
        self.markdown_menu, self.to_markdown_action, self.from_markdown_action = self._menu(
            self.markdown_button, ribbon.TO_MARKDOWN, ribbon.FROM_MARKDOWN
        )
        self.epub_button = RibbonToolButton(ribbon.EPUB, "epub")
        self.epub_menu, self.to_epub_action, self.from_epub_action = self._menu(
            self.epub_button, ribbon.TO_EPUB, ribbon.FROM_EPUB
        )
        self.make_searchable_button = RibbonToolButton(ribbon.MAKE_SEARCHABLE, "searchable")
        self.to_images_button = RibbonToolButton(ribbon.TO_IMAGES, "to_images")
        # "Imágenes a PDF" parte de imágenes: no necesita un PDF abierto.
        self.from_images_button = RibbonToolButton(ribbon.FROM_IMAGES, "from_images")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        buttons = (
            self.to_word_button,
            self.markdown_button,
            self.epub_button,
            self.make_searchable_button,
            self.to_images_button,
            self.from_images_button,
        )
        # «Detectar texto (escaneados)» va en 2 líneas: todos reservan el mismo alto para que
        # los iconos queden nivelados (Qt dibuja el icono arriba y centra el texto debajo).
        # Centrados en vertical, igual que el resto de pestañas, para compartir el mismo eje.
        lines = max(button.text().count("\n") + 1 for button in buttons)
        for button in buttons:
            button.reserve_label_lines(lines)
            layout.addWidget(button, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addStretch(1)

        self.to_word_button.clicked.connect(self.to_word_requested)
        self.to_markdown_action.triggered.connect(self.to_markdown_requested)
        self.from_markdown_action.triggered.connect(self.from_markdown_requested)
        self.to_epub_action.triggered.connect(self.to_epub_requested)
        self.from_epub_action.triggered.connect(self.from_epub_requested)
        self.to_images_button.clicked.connect(self.to_images_requested)
        self.from_images_button.clicked.connect(self.from_images_requested)
        self.make_searchable_button.clicked.connect(self.make_searchable_requested)
        self.set_document_open(False)

    @staticmethod
    def _menu(
        button: RibbonToolButton,
        from_pdf: strings_es.ToolText,
        to_pdf: strings_es.ToolText,
    ) -> tuple[QMenu, QAction, QAction]:
        """Menú instantáneo con la acción que parte de un PDF y la que crea un PDF."""
        menu = QMenu(button)
        from_pdf_action = menu.addAction(from_pdf.label)
        to_pdf_action = menu.addAction(to_pdf.label)
        from_pdf_action.setToolTip(from_pdf.tooltip)
        to_pdf_action.setToolTip(to_pdf.tooltip)
        button.setMenu(menu)
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        button.setMinimumWidth(MENU_BUTTON_MIN_WIDTH)  # deja sitio a la flecha
        return menu, from_pdf_action, to_pdf_action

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
        # Solo las acciones que parten de un PDF necesitan el documento.
        ribbon = strings_es.Ribbon
        for action, tool in (
            (self.to_markdown_action, ribbon.TO_MARKDOWN),
            (self.to_epub_action, ribbon.TO_EPUB),
        ):
            action.setEnabled(document_open)
            action.setToolTip(tool.tooltip if document_open else ribbon.NEEDS_DOCUMENT_TOOLTIP)
