"""Diálogo «Proteger PDF»: contraseña con confirmación, permisos y aviso de que no hay recuperación.

Ancho fijo y compacto, como «Comprimir PDF». La contraseña se valida con el dominio
(``ProtectPdfOptions.create``): vacía, demasiado larga o distinta de su confirmación se avisa en
línea (borde rojo que se limpia al editar). Una contraseña corta o simple solo recibe un aviso
suave. Al aceptar se vacían los campos: la contraseña solo queda dentro de ``options()``.
Todo widget nace con padre para que ninguno se abra como ventana suelta.
"""
from __future__ import annotations

from typing import Final

from PySide6.QtCore import Qt
from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from application.messages_es import MessageCatalog
from domain.errors import ErrorCode, FolioError
from domain.security import (
    MAX_PASSWORD_LENGTH,
    PasswordStrength,
    ProtectPdfOptions,
    password_strength,
)
from ui import strings_es
from ui.dialogs.fixed_dialog import fit_dialog, repolish

DIALOG_WIDTH: Final = 460


def pages_text(count: int) -> str:
    text = strings_es.ProtectDialog
    return text.PAGES_ONE if count == 1 else text.PAGES_MANY.format(count=count)


class ProtectPdfDialog(QDialog):
    """Muestra solo el nombre del archivo (nunca la ruta) y sus páginas."""

    def __init__(
        self,
        file_name: str,
        page_count: int,
        parent: QWidget | None = None,
        catalog: MessageCatalog | None = None,
    ) -> None:
        super().__init__(parent)
        text = strings_es.ProtectDialog
        self._catalog = catalog if catalog is not None else MessageCatalog()
        self._options: ProtectPdfOptions | None = None
        self.setWindowTitle(text.TITLE)
        self.setModal(True)

        layout = QVBoxLayout(self)
        layout.setSpacing(4)
        self.intro_label = QLabel(text.INTRO, self)
        self.intro_label.setWordWrap(True)
        layout.addWidget(self.intro_label)
        self.file_label = QLabel(
            text.FILE_INFO.format(name=file_name, pages=pages_text(page_count)), self
        )
        self.file_label.setObjectName("confirmationPath")
        self.file_label.setWordWrap(True)
        layout.addWidget(self.file_label)
        layout.addSpacing(6)

        self.password_edit = self._password_field(text.PASSWORD_LABEL, layout)
        self.confirm_edit = self._password_field(text.CONFIRM_LABEL, layout)

        row = QHBoxLayout()
        self.show_check = QCheckBox(text.SHOW.label, self)
        self.show_check.setToolTip(text.SHOW.tooltip)
        self.strength_label = QLabel(self)
        self.strength_label.setObjectName("passwordStrength")
        self.strength_label.setVisible(False)
        row.addWidget(self.show_check)
        row.addStretch(1)
        row.addWidget(self.strength_label)
        layout.addLayout(row)

        self.hint_label = QLabel(text.LENGTH_HINT.format(maximum=MAX_PASSWORD_LENGTH), self)
        self.hint_label.setObjectName("hintText")
        self.hint_label.setWordWrap(True)
        layout.addWidget(self.hint_label)
        self.error_label = QLabel(self)
        self.error_label.setObjectName("fieldError")
        self.error_label.setWordWrap(True)
        self.error_label.setVisible(False)
        layout.addWidget(self.error_label)
        layout.addSpacing(6)

        layout.addWidget(QLabel(text.PERMISSIONS_LABEL, self))
        self.allow_print_check = QCheckBox(text.ALLOW_PRINT.label, self)
        self.allow_print_check.setToolTip(text.ALLOW_PRINT.tooltip)
        self.allow_print_check.setChecked(True)
        self.allow_copy_check = QCheckBox(text.ALLOW_COPY.label, self)
        self.allow_copy_check.setToolTip(text.ALLOW_COPY.tooltip)
        self.allow_copy_check.setChecked(True)
        layout.addWidget(self.allow_print_check)
        layout.addWidget(self.allow_copy_check)
        layout.addSpacing(6)

        self.warning_box = QFrame(self)
        self.warning_box.setObjectName("warningBanner")
        banner = QVBoxLayout(self.warning_box)
        banner.setContentsMargins(10, 8, 10, 8)
        self.warning_label = QLabel(text.OFFLINE_WARNING, self.warning_box)
        self.warning_label.setObjectName("warningText")
        self.warning_label.setWordWrap(True)
        banner.addWidget(self.warning_label)
        layout.addWidget(self.warning_box)
        self.note_label = QLabel(text.NOTE, self)
        self.note_label.setObjectName("hintText")
        self.note_label.setWordWrap(True)
        layout.addWidget(self.note_label)
        layout.addStretch(1)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        cancel = self.buttons.button(QDialogButtonBox.StandardButton.Cancel)
        if ok is not None:
            ok.setText(text.PROTECT)
        if cancel is not None:
            cancel.setText(strings_es.Dialogs.CANCEL)
        layout.addWidget(self.buttons)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)

        self.show_check.toggled.connect(self.set_password_visible)
        self.password_edit.textChanged.connect(self._on_password_edited)
        self.confirm_edit.textChanged.connect(self._on_confirmation_edited)
        self._fit()

    def _password_field(self, label: str, layout: QVBoxLayout) -> QLineEdit:
        caption = QLabel(label, self)
        edit = QLineEdit(self)
        edit.setEchoMode(QLineEdit.EchoMode.Password)
        edit.setAccessibleName(label)
        edit.setProperty("state", "")
        layout.addWidget(caption)
        layout.addWidget(edit)
        return edit

    # -- estado ---------------------------------------------------------------------------

    def set_password_visible(self, visible: bool) -> None:
        """Muestra u oculta lo escrito en los dos campos a la vez."""
        mode = QLineEdit.EchoMode.Normal if visible else QLineEdit.EchoMode.Password
        self.password_edit.setEchoMode(mode)
        self.confirm_edit.setEchoMode(mode)
        if self.show_check.isChecked() != visible:
            self.show_check.setChecked(visible)

    def options(self) -> ProtectPdfOptions | None:
        """Las opciones validadas tras aceptar; ``None`` si se canceló."""
        return self._options

    def _clear_errors(self) -> None:
        for edit in (self.password_edit, self.confirm_edit):
            if edit.property("state") == "error":
                repolish(edit, "")
        if self.error_label.isVisible():
            self.error_label.setVisible(False)
            self._fit()

    def _on_password_edited(self, value: str) -> None:
        self._clear_errors()
        self._update_strength(value)

    def _on_confirmation_edited(self, _value: str) -> None:
        self._clear_errors()

    def _update_strength(self, value: str) -> None:
        text = strings_es.ProtectDialog
        if not value:
            self.strength_label.setVisible(False)
            self.strength_label.setToolTip("")
            return
        strength = password_strength(value)
        names = {
            PasswordStrength.WEAK: text.STRENGTH_WEAK,
            PasswordStrength.FAIR: text.STRENGTH_FAIR,
            PasswordStrength.STRONG: text.STRENGTH_STRONG,
        }
        self.strength_label.setText(text.STRENGTH.format(level=names[strength]))
        self.strength_label.setToolTip(
            text.STRENGTH_WEAK_HINT if strength is PasswordStrength.WEAK else ""
        )
        repolish(self.strength_label, strength.value.lower())
        self.strength_label.setVisible(True)

    def strength(self) -> PasswordStrength | None:
        """Fortaleza de lo escrito, o ``None`` si el campo está vacío."""
        value = self.password_edit.text()
        return password_strength(value) if value else None

    # -- aceptar --------------------------------------------------------------------------

    def accept(self) -> None:
        try:
            options = ProtectPdfOptions.create(
                self.password_edit.text(),
                self.confirm_edit.text(),
                allow_print=self.allow_print_check.isChecked(),
                allow_copy=self.allow_copy_check.isChecked(),
            )
        except FolioError as error:
            self._show_error(error)
            return
        self._options = options
        self.password_edit.clear()  # la contraseña ya solo vive en ``options``
        self.confirm_edit.clear()
        super().accept()

    def _show_error(self, error: FolioError) -> None:
        offender = self.confirm_edit if error.code is ErrorCode.PASSWORD_MISMATCH else self.password_edit
        repolish(offender, "error")
        self.error_label.setText(self._catalog.message_for(error))
        self.error_label.setVisible(True)
        self._fit()
        offender.setFocus()

    # -- tamaño ---------------------------------------------------------------------------

    def _fit(self) -> None:
        fit_dialog(self, DIALOG_WIDTH)

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self._fit()  # con la hoja de estilos aplicada las fuentes miden lo real
        self.password_edit.setFocus(Qt.FocusReason.OtherFocusReason)
