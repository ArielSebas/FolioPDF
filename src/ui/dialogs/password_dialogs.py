"""Diálogos que piden la contraseña de un PDF ya protegido: al abrirlo y al quitársela.

Compactos y de ancho fijo. El campo está oculto (con opción de mostrar), un intento fallido se
explica en línea y se puede reintentar o cancelar. Al aceptar se vacía el campo: la contraseña
solo queda en el ``Password`` que devuelve ``password()``. Solo se muestra el nombre del archivo.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Final

from PySide6.QtCore import Qt
from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from domain.security import Password
from ui import strings_es
from ui.dialogs.fixed_dialog import fit_dialog, repolish

DIALOG_WIDTH: Final = 420

PasswordVerifier = Callable[[Password], str | None]
"""Comprueba una contraseña antes de cerrar el diálogo: ``None`` si sirve o el motivo (ya en
español) para mostrarlo en línea. El diálogo sigue abierto mientras no sirva."""


class _PasswordPromptDialog(QDialog):
    """Base: texto, campo oculto con «Mostrar», error en línea y Aceptar/Cancelar."""

    def __init__(
        self,
        title: str,
        text: str,
        button_label: str,
        parent: QWidget | None = None,
        error_text: str = "",
        verify: PasswordVerifier | None = None,
    ) -> None:
        super().__init__(parent)
        prompt = strings_es.PasswordPrompt
        self._password: Password | None = None
        self._verify = verify
        self.setWindowTitle(title)
        self.setModal(True)

        layout = QVBoxLayout(self)
        layout.setSpacing(6)
        self.text_label = QLabel(text, self)
        self.text_label.setWordWrap(True)
        layout.addWidget(self.text_label)
        layout.addWidget(QLabel(prompt.FIELD_LABEL, self))
        self.password_edit = QLineEdit(self)
        self.password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.password_edit.setAccessibleName(prompt.FIELD_LABEL)
        self.password_edit.setProperty("state", "")
        layout.addWidget(self.password_edit)
        self.show_check = QCheckBox(prompt.SHOW.label, self)
        self.show_check.setToolTip(prompt.SHOW.tooltip)
        layout.addWidget(self.show_check)
        self.error_label = QLabel(self)
        self.error_label.setObjectName("fieldError")
        self.error_label.setWordWrap(True)
        layout.addWidget(self.error_label)
        layout.addStretch(1)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        cancel = self.buttons.button(QDialogButtonBox.StandardButton.Cancel)
        if ok is not None:
            ok.setText(button_label)
        if cancel is not None:
            cancel.setText(strings_es.Dialogs.CANCEL)
        layout.addWidget(self.buttons)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)

        self.show_check.toggled.connect(self.set_password_visible)
        self.password_edit.textChanged.connect(self._on_edited)
        self.set_error(error_text)

    def set_password_visible(self, visible: bool) -> None:
        mode = QLineEdit.EchoMode.Normal if visible else QLineEdit.EchoMode.Password
        self.password_edit.setEchoMode(mode)
        if self.show_check.isChecked() != visible:
            self.show_check.setChecked(visible)

    def set_error(self, message: str) -> None:
        """Muestra (o, vacío, quita) el motivo del fallo bajo el campo, con borde rojo."""
        self.error_label.setText(message)
        self.error_label.setVisible(bool(message))
        repolish(self.password_edit, "error" if message else "")
        fit_dialog(self, DIALOG_WIDTH)

    def _on_edited(self, _value: str) -> None:
        if self.error_label.text():
            self.set_error("")

    def password(self) -> Password | None:
        """La contraseña escrita tras aceptar; ``None`` si se canceló."""
        return self._password

    def accept(self) -> None:
        value = self.password_edit.text()
        if not value:
            self.set_error(strings_es.PasswordPrompt.EMPTY)
            self.password_edit.setFocus()
            return
        candidate = Password(value)
        if self._verify is not None:
            reason = self._verify(candidate)
            if reason:  # no sirve: el diálogo sigue abierto para reintentar
                self.set_error(reason)
                self.password_edit.selectAll()
                self.password_edit.setFocus()
                return
        self._password = candidate
        self.password_edit.clear()
        super().accept()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        fit_dialog(self, DIALOG_WIDTH)
        self.password_edit.setFocus(Qt.FocusReason.OtherFocusReason)


class PdfPasswordDialog(_PasswordPromptDialog):
    """Al abrir un PDF protegido (Abrir PDF, arrastrar y soltar, Recientes)."""

    def __init__(self, file_name: str, parent: QWidget | None = None, error_text: str = "") -> None:
        prompt = strings_es.PasswordPrompt
        super().__init__(
            prompt.OPEN_TITLE,
            prompt.OPEN_TEXT.format(name=file_name),
            prompt.OPEN_BUTTON,
            parent,
            error_text,
        )


class UnlockPdfDialog(_PasswordPromptDialog):
    """Al quitar la contraseña de un PDF que no está abierto en el visor."""

    def __init__(
        self,
        file_name: str,
        parent: QWidget | None = None,
        error_text: str = "",
        verify: PasswordVerifier | None = None,
    ) -> None:
        prompt = strings_es.PasswordPrompt
        super().__init__(
            prompt.UNLOCK_TITLE,
            prompt.UNLOCK_TEXT.format(name=file_name),
            prompt.UNLOCK_BUTTON,
            parent,
            error_text,
            verify,
        )
