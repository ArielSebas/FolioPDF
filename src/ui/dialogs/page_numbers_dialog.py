"""DiÃ¡logo Â«Numerar pÃ¡ginasÂ»: posiciÃ³n, formato, tamaÃ±o, nÃºmero inicial y alcance.

Ancho fijo y compacto, como Â«Comprimir PDFÂ». Una hoja en miniatura (dibujada solo con Qt) muestra
en vivo dÃ³nde y cÃ³mo quedarÃ¡ el nÃºmero. Un rango invÃ¡lido se avisa en lÃ­nea (borde rojo que se
limpia al editar); las opciones se validan con el dominio. Todo widget nace con padre para que
ninguno se abra como ventana suelta.
"""
from __future__ import annotations

from typing import Final

from PySide6.QtCore import Qt
from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QRadioButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from application.messages_es import MessageCatalog
from application.use_cases.common import range_errors_with_total
from domain.errors import FolioError
from domain.page_numbers import (
    DEFAULT_FONT_SIZE,
    DEFAULT_START_NUMBER,
    MAX_FONT_SIZE,
    MAX_START_NUMBER,
    MIN_FONT_SIZE,
    MIN_START_NUMBER,
    PageNumberFormat,
    PageNumberOptions,
    PageNumberPosition,
    PageNumberScope,
    build_page_number_plan,
    format_page_number,
    selected_pages,
)
from ui import strings_es
from ui.dialogs.fixed_dialog import fit_dialog, repolish
from ui.dialogs.stamp_common import add_header, make_range_edit
from ui.widgets.stamp_preview import PageNumberPreview

DIALOG_WIDTH: Final = 520
_FORMATS: Final = tuple(PageNumberFormat)
_POSITIONS: Final = tuple(PageNumberPosition(name) for name, _label in strings_es.PageNumbersDialog.POSITIONS)


def pages_text(count: int) -> str:
    text = strings_es.PageNumbersDialog
    return text.PAGES_ONE if count == 1 else text.PAGES_MANY.format(count=count)


class PageNumbersDialog(QDialog):
    """Muestra solo el nombre del archivo (nunca la ruta) y sus pÃ¡ginas."""

    def __init__(
        self,
        file_name: str,
        page_count: int,
        parent: QWidget | None = None,
        catalog: MessageCatalog | None = None,
        *,
        source_is_protected: bool = False,
    ) -> None:
        super().__init__(parent)
        text = strings_es.PageNumbersDialog
        self._total = page_count
        self._catalog = catalog if catalog is not None else MessageCatalog()
        self._options: PageNumberOptions | None = None
        self.setWindowTitle(text.TITLE)
        self.setModal(True)

        layout = QVBoxLayout(self)
        layout.setSpacing(6)
        self.file_label, self.protection_box, self.protection_label = add_header(
            self,
            layout,
            text.FILE_INFO.format(name=file_name, pages=pages_text(page_count)),
            text.PROTECTED_SOURCE_NOTICE,
            source_is_protected,
        )

        body = QHBoxLayout()
        body.setSpacing(14)
        form = QVBoxLayout()
        form.setSpacing(4)
        body.addLayout(form, 1)
        layout.addLayout(body)

        form.addWidget(QLabel(text.POSITION_LABEL, self))
        self.position_combo = QComboBox(self)
        for _name, label in text.POSITIONS:
            self.position_combo.addItem(label)
        self.position_combo.setCurrentIndex(_POSITIONS.index(PageNumberPosition.BOTTOM_CENTER))
        form.addWidget(self.position_combo)

        form.addWidget(QLabel(text.FORMAT_LABEL, self))
        self.format_combo = QComboBox(self)
        for number_format in _FORMATS:
            sample = format_page_number(number_format, 1, page_count)
            self.format_combo.addItem(sample)
        form.addWidget(self.format_combo)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(4)
        grid.addWidget(QLabel(text.SIZE_LABEL, self), 0, 0)
        grid.addWidget(QLabel(text.START_LABEL, self), 0, 1)
        self.size_spin = QSpinBox(self)
        self.size_spin.setRange(MIN_FONT_SIZE, MAX_FONT_SIZE)
        self.size_spin.setValue(DEFAULT_FONT_SIZE)
        self.size_spin.setSuffix(text.SIZE_SUFFIX)
        self.start_spin = QSpinBox(self)
        self.start_spin.setRange(MIN_START_NUMBER, MAX_START_NUMBER)
        self.start_spin.setValue(DEFAULT_START_NUMBER)
        grid.addWidget(self.size_spin, 1, 0)
        grid.addWidget(self.start_spin, 1, 1)
        form.addLayout(grid)

        form.addSpacing(2)
        form.addWidget(QLabel(text.SCOPE_LABEL, self))
        self._scope_group = QButtonGroup(self)
        self.all_radio = self._radio(text.SCOPE_ALL, form)
        self.skip_radio = self._radio(text.SCOPE_SKIP_FIRST, form)
        self.skip_radio.setEnabled(page_count > 1)  # con 1 sola pÃ¡gina no quedarÃ­a nada que numerar
        custom_row = QHBoxLayout()
        self.custom_radio = QRadioButton(text.SCOPE_CUSTOM.label, self)
        self.custom_radio.setToolTip(text.SCOPE_CUSTOM.tooltip)
        self._scope_group.addButton(self.custom_radio)
        self.range_edit = make_range_edit(self, text.RANGE_PLACEHOLDER)
        self.range_edit.setEnabled(False)
        custom_row.addWidget(self.custom_radio)
        custom_row.addWidget(self.range_edit, 1)
        form.addLayout(custom_row)
        self.all_radio.setChecked(True)

        self.error_label = QLabel(self)
        self.error_label.setObjectName("fieldError")
        self.error_label.setWordWrap(True)
        self.error_label.setVisible(False)
        form.addWidget(self.error_label)
        form.addStretch(1)

        side = QVBoxLayout()
        side.setSpacing(4)
        self.preview = PageNumberPreview(self)
        self.preview_caption = QLabel(text.PREVIEW_CAPTION, self)
        self.preview_caption.setObjectName("hintText")
        self.preview_caption.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        side.addWidget(self.preview, 0, Qt.AlignmentFlag.AlignHCenter)
        side.addWidget(self.preview_caption)
        side.addStretch(1)
        body.addLayout(side)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        cancel = self.buttons.button(QDialogButtonBox.StandardButton.Cancel)
        if ok is not None:
            ok.setText(text.NUMBER)
        if cancel is not None:
            cancel.setText(strings_es.Dialogs.CANCEL)
        layout.addWidget(self.buttons)

        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.position_combo.currentIndexChanged.connect(self._on_changed)
        self.format_combo.currentIndexChanged.connect(self._on_changed)
        self.size_spin.valueChanged.connect(self._on_changed)
        self.start_spin.valueChanged.connect(self._on_changed)
        self._scope_group.buttonToggled.connect(self._on_scope_toggled)
        self.range_edit.textChanged.connect(self._on_changed)
        self._refresh_preview()
        self._fit()

    def _radio(self, tool: strings_es.ToolText, form: QVBoxLayout) -> QRadioButton:
        radio = QRadioButton(tool.label, self)
        radio.setToolTip(tool.tooltip)
        self._scope_group.addButton(radio)
        form.addWidget(radio)
        return radio

    # -- estado ---------------------------------------------------------------------------
    def options(self) -> PageNumberOptions | None:
        """Las opciones validadas tras aceptar; ``None`` si se cancelÃ³."""
        return self._options

    def position(self) -> PageNumberPosition:
        return _POSITIONS[self.position_combo.currentIndex()]

    def number_format(self) -> PageNumberFormat:
        return _FORMATS[self.format_combo.currentIndex()]

    def scope(self) -> PageNumberScope:
        if self.custom_radio.isChecked():
            return PageNumberScope.CUSTOM
        return PageNumberScope.SKIP_FIRST if self.skip_radio.isChecked() else PageNumberScope.ALL

    def _current_options(self) -> PageNumberOptions:
        scope = self.scope()
        return PageNumberOptions(
            position=self.position(),
            number_format=self.number_format(),
            start_number=self.start_spin.value(),
            scope=scope,
            range_text=self.range_edit.text().strip() if scope is PageNumberScope.CUSTOM else None,
            font_size=self.size_spin.value(),
        )

    def sample_text(self) -> str:
        """NÃºmero de la primera pÃ¡gina que se numerarÃ¡, con el formato elegido."""
        number_format = self.number_format()
        start = self.start_spin.value()
        try:
            count = len(selected_pages(self._current_options(), self._total))
        except FolioError:  # rango a medio escribir o invÃ¡lido: la muestra usa todas las pÃ¡ginas
            count = self._total
        return format_page_number(number_format, start, start + max(count, 1) - 1)

    def _refresh_preview(self) -> None:
        self.preview.set_options(
            self.position(), self.sample_text(), self.size_spin.value()
        )

    def _on_scope_toggled(self, *_args: object) -> None:
        custom = self.custom_radio.isChecked()
        self.range_edit.setEnabled(custom)
        if custom:
            self.range_edit.setFocus(Qt.FocusReason.OtherFocusReason)
        self._on_changed()

    def _on_changed(self, *_args: object) -> None:
        self._clear_error()
        self._refresh_preview()

    def _clear_error(self) -> None:
        if self.range_edit.property("state") == "error":
            repolish(self.range_edit, "")
        if self.error_label.isVisible():
            self.error_label.setVisible(False)
            self._fit()

    # -- aceptar --------------------------------------------------------------------------
    def accept(self) -> None:
        try:
            options = self._current_options()
            with range_errors_with_total(self._total):
                build_page_number_plan(options, self._total)
        except FolioError as error:
            self._show_error(error)
            return
        self._options = options
        super().accept()

    def _show_error(self, error: FolioError) -> None:
        repolish(self.range_edit, "error")
        self.error_label.setText(self._catalog.message_for(error))
        self.error_label.setVisible(True)
        self._fit()
        self.range_edit.setFocus()

    # -- tamaÃ±o ---------------------------------------------------------------------------
    def _fit(self) -> None:
        fit_dialog(self, DIALOG_WIDTH)

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self._fit()  # con la hoja de estilos aplicada las fuentes miden lo real

