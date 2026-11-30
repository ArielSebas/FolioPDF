"""Piezas compartidas por «Numerar páginas» y «Marca de agua»: cabecera, aviso ámbar y rango."""
from __future__ import annotations

from PySide6.QtWidgets import QFrame, QLabel, QLineEdit, QVBoxLayout, QWidget

from ui.validators import page_range_validator


def add_header(
    dialog: QWidget,
    layout: QVBoxLayout,
    file_info: str,
    protected_notice: str,
    source_is_protected: bool,
) -> tuple[QLabel, QFrame, QLabel]:
    """Nombre del archivo (nunca la ruta) y, solo si el PDF tiene contraseña, la banda ámbar
    ``protectionBanner`` que avisa de que la copia no la conservará. Todo nace con padre."""
    file_label = QLabel(file_info, dialog)
    file_label.setObjectName("confirmationPath")
    file_label.setWordWrap(True)
    layout.addWidget(file_label)
    box = QFrame(dialog)
    box.setObjectName("protectionBanner")
    inner = QVBoxLayout(box)
    inner.setContentsMargins(10, 8, 10, 8)
    label = QLabel(protected_notice, box)
    label.setObjectName("protectionText")
    label.setWordWrap(True)
    inner.addWidget(label)
    box.setVisible(source_is_protected)
    layout.addWidget(box)
    return file_label, box, label


def make_range_edit(parent: QWidget, placeholder: str) -> QLineEdit:
    edit = QLineEdit(parent)
    edit.setPlaceholderText(placeholder)
    edit.setClearButtonEnabled(True)
    edit.setValidator(page_range_validator(edit))
    edit.setProperty("state", "")
    return edit
