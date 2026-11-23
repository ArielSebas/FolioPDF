"""Diálogos de destino: archivo existente y archivo bloqueado."""
from __future__ import annotations

from enum import StrEnum

from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ui import strings_es


class ConflictChoice(StrEnum):
    REPLACE = "REPLACE"
    USE_ALTERNATIVE = "USE_ALTERNATIVE"
    CANCEL = "CANCEL"


class LockedChoice(StrEnum):
    RETRY = "RETRY"
    CHOOSE_OTHER_NAME = "CHOOSE_OTHER_NAME"
    CANCEL = "CANCEL"


class _ChoiceDialog(QDialog):
    """Base: una fila de botones; cerrar la ventana equivale a "Cancelar"."""

    def __init__(self, title: str, lines: list[str], parent: QWidget | None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self._layout = QVBoxLayout(self)
        for line in lines:
            label = QLabel(line)
            label.setWordWrap(True)
            self._layout.addWidget(label)
        self._row = QHBoxLayout()
        self._layout.addLayout(self._row)

    def _add_button(self, text: str, choose: object, *, default: bool = False) -> QPushButton:
        button = QPushButton(text)
        if default:
            button.setDefault(True)
        button.clicked.connect(lambda: self._finish(choose))
        self._row.addWidget(button)
        return button

    def _finish(self, choice: object) -> None:
        raise NotImplementedError


class ConflictDialog(_ChoiceDialog):
    """El destino ya existe: "Reemplazar", "Usar nombre alternativo" o "Cancelar" (req. 11.4).

    No modifica nada: solo informa la elección en ``choice``.
    """

    def __init__(self, file_name: str, alternative_name: str, parent: QWidget | None = None) -> None:
        text = strings_es.ConflictDialog
        super().__init__(
            text.TITLE,
            [text.TEXT.format(name=file_name), text.ALTERNATIVE.format(name=alternative_name)],
            parent,
        )
        self.choice = ConflictChoice.CANCEL
        self.alternative_name = alternative_name
        self.replace_button = self._add_button(text.REPLACE, ConflictChoice.REPLACE)
        self.alternative_button = self._add_button(
            text.USE_ALTERNATIVE, ConflictChoice.USE_ALTERNATIVE, default=True
        )
        self.cancel_button = self._add_button(text.CANCEL, ConflictChoice.CANCEL)

    def _finish(self, choice: object) -> None:
        self.choice = ConflictChoice(str(choice))
        if self.choice is ConflictChoice.CANCEL:
            self.reject()
        else:
            self.accept()


class LockedDialog(_ChoiceDialog):
    """Destino bloqueado: "Reintentar", "Elegir otro nombre" o "Cancelar" (req. 11.6)."""

    def __init__(self, message: str | None = None, parent: QWidget | None = None) -> None:
        text = strings_es.ConflictDialog
        super().__init__(
            text.LOCKED_TITLE, [message if message else text.LOCKED_TEXT], parent
        )
        self.choice = LockedChoice.CANCEL
        self.retry_button = self._add_button(text.RETRY, LockedChoice.RETRY, default=True)
        self.other_name_button = self._add_button(
            text.CHOOSE_OTHER_NAME, LockedChoice.CHOOSE_OTHER_NAME
        )
        self.cancel_button = self._add_button(text.CANCEL, LockedChoice.CANCEL)

    def _finish(self, choice: object) -> None:
        self.choice = LockedChoice(str(choice))
        if self.choice is LockedChoice.CANCEL:
            self.reject()
        else:
            self.accept()
