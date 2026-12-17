"""Opciones de PDF a EPUB: rango, OCR de páginas escaneadas, capítulos, título y autor.

Reutiliza el diálogo de PDF a Markdown (rango, selector de páginas y páginas escaneadas) con los
textos de EPUB y sin la casilla de separar páginas, y le añade lo propio de un libro.
"""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from PySide6.QtWidgets import QCheckBox, QLabel, QLineEdit, QWidget

from application.messages_es import MessageCatalog
from application.ports.pdf_engine import PdfEnginePort
from domain.pdf_to_epub import MAX_TEXT_CHARS, PdfToEpubOptions
from ui import strings_es
from ui.dialogs.epub_choice import EpubChoice
from ui.dialogs.markdown_options_dialog import MarkdownOptionsDialog


class PdfToEpubDialog(MarkdownOptionsDialog):
    def __init__(
        self,
        total_pages: int,
        scanned_pages: Sequence[int] = (),
        *,
        engine: PdfEnginePort | None = None,
        source: Path | None = None,
        initial_pages: Sequence[int] = (),
        catalog: MessageCatalog | None = None,
        parent: QWidget | None = None,
    ) -> None:
        text = strings_es.EpubDialog
        super().__init__(
            total_pages,
            scanned_pages,
            engine=engine,
            source=source,
            initial_pages=initial_pages,
            catalog=catalog,
            parent=parent,
            texts=text,
            show_page_breaks=False,
        )
        self.setWindowTitle(text.TITLE)
        layout = self.root_layout
        before_advanced = layout.indexOf(self.advanced_toggle)

        self.chapters_check = QCheckBox(text.CHAPTERS.label)
        self.chapters_check.setToolTip(text.CHAPTERS.tooltip)
        self.chapters_check.setChecked(True)
        layout.insertWidget(before_advanced, self.chapters_check)

        self.title_edit = self._optional_field(text.TITLE_PLACEHOLDER)
        self.author_edit = self._optional_field(text.AUTHOR_PLACEHOLDER)
        position = before_advanced + 1
        for label, edit in (
            (text.TITLE_LABEL, self.title_edit),
            (text.AUTHOR_LABEL, self.author_edit),
        ):
            layout.insertWidget(position, QLabel(label))
            layout.insertWidget(position + 1, edit)
            position += 2

        self.note_label = QLabel(text.NOTE)
        self.note_label.setObjectName("hintText")
        self.note_label.setWordWrap(True)
        layout.insertWidget(layout.indexOf(self.buttons), self.note_label)
        self._fit_to_screen()

    @staticmethod
    def _optional_field(placeholder: str) -> QLineEdit:
        edit = QLineEdit()
        edit.setPlaceholderText(placeholder)
        edit.setMaxLength(MAX_TEXT_CHARS)
        edit.setClearButtonEnabled(True)
        return edit

    # -- resultado ----------------------------------------------------------------------------
    @property
    def split_chapters(self) -> bool:
        return self.chapters_check.isChecked()

    def epub_choice(self) -> EpubChoice:
        return EpubChoice(
            self.ocr_mode,
            self.range_text() or None,
            self.skip_ocr_pages(),
            PdfToEpubOptions(
                title=self.title_edit.text().strip() or None,
                author=self.author_edit.text().strip() or None,
                split_chapters=self.split_chapters,
            ),
        )