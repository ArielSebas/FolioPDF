"""Piezas compartidas por «Numerar páginas» y «Marca de agua»: cabecera y rango."""
from __future__ import annotations

from PySide6.QtWidgets import QLabel, QLineEdit, QVBoxLayout, QWidget

from ui.validators import page_range_validator


def add_header(dialog: QWidget, layout: QVBoxLayout, file_info: str) -> QLabel:
    """Nombre del archivo (nunca la ruta). Nace con padre."""
    file_label = QLabel(file_info, dialog)
    file_label.setObjectName("confirmationPath")
    file_label.setWordWrap(True)
    layout.addWidget(file_label)
    return file_label


def make_range_edit(parent: QWidget, placeholder: str) -> QLineEdit:
    edit = QLineEdit(parent)
    edit.setPlaceholderText(placeholder)
    edit.setClearButtonEnabled(True)
    edit.setValidator(page_range_validator(edit))
    edit.setProperty("state", "")
    return edit
