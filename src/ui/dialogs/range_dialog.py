"""Diálogo para escribir un rango de páginas, con el total de páginas como ayuda."""
from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from application.messages_es import MessageCatalog
from domain.errors import ErrorCode, FolioError
from domain.page_range import parse_page_ranges
from ui import strings_es
from ui.validators import page_range_validator


class RangeDialog(QDialog):
    """Valida el rango con el dominio antes de cerrar: ante un error explica qué corregir y
    el diálogo sigue abierto con lo escrito."""

    def __init__(
        self,
        total_pages: int,
        *,
        title: str = strings_es.RangeDialog.TITLE,
        prompt: str = strings_es.RangeDialog.PROMPT,
        allow_empty: bool = False,
        catalog: MessageCatalog | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._total = total_pages
        self._allow_empty = allow_empty
        self._catalog = catalog if catalog is not None else MessageCatalog()
        self.setWindowTitle(title)
        self.setModal(True)

        self.prompt_label = QLabel(prompt)
        self.total_label = QLabel(strings_es.RangeDialog.TOTAL_HINT.format(total=total_pages))
        self.total_label.setObjectName("hintText")
        self.range_edit = QLineEdit()
        self.range_edit.setPlaceholderText(strings_es.Ribbon.RANGE_PLACEHOLDER)
        self.range_edit.setClearButtonEnabled(True)
        self.range_edit.setValidator(page_range_validator(self.range_edit))
        self.range_edit.setAccessibleName(strings_es.Viewer.PAGE_RANGE_LABEL)
        self.error_label = QLabel()
        self.error_label.setObjectName("errorText")
        self.error_label.setWordWrap(True)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self._relabel_buttons()

        layout = QVBoxLayout(self)
        layout.addWidget(self.prompt_label)
        layout.addWidget(self.range_edit)
        layout.addWidget(self.total_label)
        if allow_empty:
            hint = QLabel(strings_es.RangeDialog.OPTIONAL_HINT)
            hint.setObjectName("hintText")
            layout.addWidget(hint)
        layout.addWidget(self.error_label)
        layout.addWidget(self.buttons)

        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.range_edit.setFocus()

    def range_text(self) -> str:
        return self.range_edit.text().strip()

    def accept(self) -> None:
        text = self.range_text()
        if not text:
            if self._allow_empty:
                self.error_label.clear()
                super().accept()
            else:
                self.error_label.setText(self._catalog.message(ErrorCode.EMPTY_RANGE, {"total": self._total}))
            return
        try:
            parse_page_ranges(text, self._total)
        except FolioError as error:
            self.error_label.setText(self._catalog.message_for(error))
            return
        self.error_label.clear()
        super().accept()

    def _relabel_buttons(self) -> None:
        ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        cancel = self.buttons.button(QDialogButtonBox.StandardButton.Cancel)
        if ok is not None:
            ok.setText(strings_es.Dialogs.ACCEPT)
        if cancel is not None:
            cancel.setText(strings_es.Dialogs.CANCEL)

