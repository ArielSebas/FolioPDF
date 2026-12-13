"""Opciones cortas de «Markdown a PDF»: tamaño de página y márgenes.
Con los valores por defecto (A4, márgenes normales) basta un clic en «Convertir a PDF».
"""
from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from domain.markdown_to_pdf import MarkdownMargins, MarkdownPageSize, MarkdownToPdfOptions
from ui import strings_es

_PAGE_SIZES = (
    (strings_es.MarkdownToPdfDialog.PAGE_SIZE_A4, MarkdownPageSize.A4),
    (strings_es.MarkdownToPdfDialog.PAGE_SIZE_LETTER, MarkdownPageSize.LETTER),
)
_MARGINS = (
    (strings_es.MarkdownToPdfDialog.MARGINS_NARROW, MarkdownMargins.NARROW),
    (strings_es.MarkdownToPdfDialog.MARGINS_NORMAL, MarkdownMargins.NORMAL),
    (strings_es.MarkdownToPdfDialog.MARGINS_WIDE, MarkdownMargins.WIDE),
)


class MarkdownToPdfDialog(QDialog):
    """``source_name`` es el nombre (sin carpeta) del archivo ``.md`` elegido."""

    def __init__(self, source_name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        text = strings_es.MarkdownToPdfDialog
        self.setWindowTitle(text.TITLE)
        self.setModal(True)
        self.setMinimumWidth(420)

        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.file_label = QLabel(source_name)
        self.file_label.setWordWrap(True)
        form.addRow(text.FILE_LABEL, self.file_label)

        self.page_size_combo = QComboBox()
        for label, size in _PAGE_SIZES:
            self.page_size_combo.addItem(label, size)
        self.page_size_combo.setCurrentIndex(self.page_size_combo.findData(MarkdownPageSize.A4))
        form.addRow(text.PAGE_SIZE_LABEL, self.page_size_combo)

        self.margins_combo = QComboBox()
        for label, margins in _MARGINS:
            self.margins_combo.addItem(label, margins)
        self.margins_combo.setCurrentIndex(self.margins_combo.findData(MarkdownMargins.NORMAL))
        form.addRow(text.MARGINS_LABEL, self.margins_combo)
        layout.addLayout(form)

        self.note_label = QLabel(text.OFFLINE_NOTE)
        self.note_label.setObjectName("hintText")
        self.note_label.setWordWrap(True)
        layout.addWidget(self.note_label)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        cancel = self.buttons.button(QDialogButtonBox.StandardButton.Cancel)
        if ok is not None:
            ok.setText(text.CONVERT)
            ok.setDefault(True)
        if cancel is not None:
            cancel.setText(strings_es.Dialogs.CANCEL)
        layout.addWidget(self.buttons)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)

    def options(self) -> MarkdownToPdfOptions:
        return MarkdownToPdfOptions(
            page_size=MarkdownPageSize(self.page_size_combo.currentData()),
            margins=MarkdownMargins(self.margins_combo.currentData()),
        )
