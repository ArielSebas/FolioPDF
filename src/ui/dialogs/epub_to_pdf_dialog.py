"""Opciones cortas de «EPUB a PDF»: tamaño de página y tamaño de letra.

Con los valores por defecto (A4, letra normal) basta un clic en «Convertir a PDF».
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

from domain.epub_to_pdf import EpubFontSize, EpubPageSize, EpubToPdfOptions
from ui import strings_es

_PAGE_SIZES = (
    (strings_es.EpubToPdfDialog.PAGE_SIZE_A4, EpubPageSize.A4),
    (strings_es.EpubToPdfDialog.PAGE_SIZE_LETTER, EpubPageSize.LETTER),
)
_FONT_SIZES = (
    (strings_es.EpubToPdfDialog.FONT_SMALL, EpubFontSize.SMALL),
    (strings_es.EpubToPdfDialog.FONT_NORMAL, EpubFontSize.NORMAL),
    (strings_es.EpubToPdfDialog.FONT_LARGE, EpubFontSize.LARGE),
)


class EpubToPdfDialog(QDialog):
    """``source_name`` es el nombre (sin carpeta) del archivo ``.epub`` elegido."""

    def __init__(self, source_name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        text = strings_es.EpubToPdfDialog
        self.setWindowTitle(text.TITLE)
        self.setModal(True)
        self.setMinimumWidth(420)

        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.file_label = QLabel(source_name)
        self.file_label.setWordWrap(True)
        form.addRow(text.FILE_LABEL, self.file_label)

        self.page_size_combo = QComboBox()
        for label, page_size in _PAGE_SIZES:
            self.page_size_combo.addItem(label, page_size)
        self.page_size_combo.setCurrentIndex(self.page_size_combo.findData(EpubPageSize.A4))
        form.addRow(text.PAGE_SIZE_LABEL, self.page_size_combo)

        self.font_size_combo = QComboBox()
        for label, font_size in _FONT_SIZES:
            self.font_size_combo.addItem(label, font_size)
        self.font_size_combo.setCurrentIndex(self.font_size_combo.findData(EpubFontSize.NORMAL))
        form.addRow(text.FONT_SIZE_LABEL, self.font_size_combo)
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

    def options(self) -> EpubToPdfOptions:
        # ``currentData()`` devuelve ``str`` planos (PySide6 no conserva los ``StrEnum``).
        return EpubToPdfOptions(
            page_size=EpubPageSize(self.page_size_combo.currentData()),
            font_size=EpubFontSize(self.font_size_combo.currentData()),
        )