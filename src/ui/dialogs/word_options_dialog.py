"""Opciones de conversión a Word: modo de OCR y rango opcional."""
from __future__ import annotations

from collections.abc import Callable

from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QMessageBox,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from application.messages_es import MessageCatalog
from domain.errors import FolioError
from domain.ocr_selection import OcrMode
from domain.page_range import parse_page_ranges
from ui import strings_es

_MODE_ORDER = (OcrMode.AUTO, OcrMode.FORCE_OCR, OcrMode.DISABLED)


class WordOptionsDialog(QDialog):
    """"Automático (recomendado)" viene seleccionado (req. 6.4).

    ``scanned_page_count`` es el número de páginas escaneadas detectadas (``None`` si se
    desconoce). Con "Sin OCR" y páginas escaneadas se avisa antes de convertir; ``confirm``
    se puede inyectar para probar sin cuadros modales.
    """

    def __init__(
        self,
        total_pages: int,
        scanned_page_count: int | None = None,
        *,
        catalog: MessageCatalog | None = None,
        confirm: Callable[[], bool] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._total = total_pages
        self._scanned = scanned_page_count or 0
        self._catalog = catalog if catalog is not None else MessageCatalog()
        self._confirm = confirm if confirm is not None else self._ask_confirmation
        self.setWindowTitle(strings_es.OcrOptions.TITLE)
        self.setModal(True)

        layout = QVBoxLayout(self)
        self.radios: dict[OcrMode, QRadioButton] = {}
        self._group = QButtonGroup(self)
        for mode, option in zip(_MODE_ORDER, strings_es.OcrOptions.OPTIONS, strict=True):
            radio = QRadioButton(option.label)
            radio.setToolTip(option.tooltip)
            radio.setChecked(mode is OcrMode.AUTO)
            self._group.addButton(radio)
            self.radios[mode] = radio
            layout.addWidget(radio)

        self.warning_label = QLabel(strings_es.WordDialog.SCANNED_WARNING.format(count=self._scanned))
        self.warning_label.setObjectName("errorText")
        self.warning_label.setWordWrap(True)
        self.warning_label.setVisible(False)
        layout.addWidget(self.warning_label)

        layout.addWidget(QLabel(strings_es.WordDialog.RANGE_LABEL))
        self.range_edit = QLineEdit()
        self.range_edit.setPlaceholderText(strings_es.Ribbon.RANGE_PLACEHOLDER)
        self.range_edit.setClearButtonEnabled(True)
        layout.addWidget(self.range_edit)
        hint = QLabel(strings_es.RangeDialog.TOTAL_HINT.format(total=total_pages))
        hint.setObjectName("hintText")
        layout.addWidget(hint)
        self.error_label = QLabel()
        self.error_label.setObjectName("errorText")
        self.error_label.setWordWrap(True)
        layout.addWidget(self.error_label)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        cancel = self.buttons.button(QDialogButtonBox.StandardButton.Cancel)
        if ok is not None:
            ok.setText(strings_es.WordDialog.CONVERT)
        if cancel is not None:
            cancel.setText(strings_es.Dialogs.CANCEL)
        layout.addWidget(self.buttons)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self._group.buttonToggled.connect(lambda *_: self._refresh_warning())

    @property
    def ocr_mode(self) -> OcrMode:
        for mode, radio in self.radios.items():
            if radio.isChecked():
                return mode
        return OcrMode.AUTO

    def range_text(self) -> str:
        """Rango escrito; vacío significa todas las páginas."""
        return self.range_edit.text().strip()

    def accept(self) -> None:
        text = self.range_text()
        if text:
            try:
                parse_page_ranges(text, self._total)
            except FolioError as error:
                self.error_label.setText(self._catalog.message_for(error))
                return
        self.error_label.clear()
        if self.ocr_mode is OcrMode.DISABLED and self._scanned > 0 and not self._confirm():
            return
        super().accept()

    def _refresh_warning(self) -> None:
        self.warning_label.setVisible(self.ocr_mode is OcrMode.DISABLED and self._scanned > 0)

    def _ask_confirmation(self) -> bool:
        text = strings_es.WordDialog
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(text.CONFIRM_TITLE)
        box.setText(text.CONFIRM_TEXT)
        proceed = box.addButton(text.CONTINUE, QMessageBox.ButtonRole.AcceptRole)
        box.addButton(strings_es.Dialogs.CANCEL, QMessageBox.ButtonRole.RejectRole)
        box.exec()
        return box.clickedButton() is proceed
