"""Aviso previo: el archivo nuevo no conservará la contraseña del PDF protegido abierto."""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtWidgets import QCheckBox, QMessageBox, QPushButton, QWidget

from ui import strings_es


@dataclass(frozen=True)
class UnprotectedCopyDecision:
    """``proceed``: seguir con la herramienta. ``remember``: no volver a avisar para este
    documento durante la sesión."""

    proceed: bool
    remember: bool = False


class UnprotectedCopyDialog(QMessageBox):
    """Cuadro modal pequeño con casilla «No volver a avisar» y los botones Continuar y Cancelar."""

    def __init__(self, source_name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        text = strings_es.UnprotectedCopy
        self.setIcon(QMessageBox.Icon.Question)
        self.setWindowTitle(text.TITLE)
        self.setText(text.MESSAGE.format(name=source_name))
        self.remember_check = QCheckBox(text.REMEMBER)
        self.remember_check.setChecked(False)
        self.setCheckBox(self.remember_check)
        self.continue_button: QPushButton = self.addButton(
            text.CONTINUE, QMessageBox.ButtonRole.AcceptRole
        )
        self.continue_button.setObjectName("primaryButton")
        self.cancel_button: QPushButton = self.addButton(
            strings_es.Dialogs.CANCEL, QMessageBox.ButtonRole.RejectRole
        )
        self.setDefaultButton(self.continue_button)
        self.setEscapeButton(self.cancel_button)

    def decision(self) -> UnprotectedCopyDecision:
        """Lo elegido; cerrar la ventana equivale a Cancelar."""
        proceed = self.clickedButton() is self.continue_button
        return UnprotectedCopyDecision(proceed, proceed and self.remember_check.isChecked())
