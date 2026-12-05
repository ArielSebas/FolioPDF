"""Mensajes Humanos en un cuadro de diálogo: texto en español, sin trazas ni códigos."""
from __future__ import annotations

from PySide6.QtWidgets import QMessageBox, QWidget

from ui import strings_es


def build_message_box(
    parent: QWidget | None,
    text: str,
    *,
    title: str | None = None,
    icon: QMessageBox.Icon = QMessageBox.Icon.Warning,
) -> QMessageBox:
    """Crea el cuadro sin mostrarlo (la persona que llama decide cuándo ``exec``)."""
    box = QMessageBox(parent)
    box.setIcon(icon)
    box.setWindowTitle(title if title is not None else strings_es.Dialogs.ERROR_TITLE)
    box.setText(text)
    box.setStandardButtons(QMessageBox.StandardButton.Ok)
    ok_button = box.button(QMessageBox.StandardButton.Ok)
    if ok_button is not None:
        ok_button.setText(strings_es.Dialogs.ACCEPT)
    return box


def _show_and_dispose(box: QMessageBox) -> None:
    box.exec()
    box.deleteLater()  # se destruye en el hilo de la interfaz, no en la recolección de ciclos


def show_error(parent: QWidget | None, text: str) -> None:
    _show_and_dispose(build_message_box(parent, text))


def show_warning(parent: QWidget | None, text: str, title: str | None = None) -> None:
    _show_and_dispose(build_message_box(parent, text, title=title, icon=QMessageBox.Icon.Warning))


def show_info(parent: QWidget | None, text: str) -> None:
    _show_and_dispose(
        build_message_box(
            parent, text, title=strings_es.Dialogs.INFO_TITLE, icon=QMessageBox.Icon.Information
        )
    )
