"""DiÃ¡logo Â«Marca de aguaÂ»: texto, disposiciÃ³n, opacidad, tamaÃ±o, color y alcance.

Ancho fijo y compacto, como Â«Comprimir PDFÂ». Una hoja en miniatura (dibujada solo con Qt) muestra
en vivo el texto girado, con el color y la opacidad elegidos. El texto vacÃ­o o invÃ¡lido y un rango
invÃ¡lido se avisan en lÃ­nea (borde rojo que se limpia al editar); las opciones se validan con el
dominio. Todo widget nace con padre para que ninguno se abra como ventana suelta.
"""
from __future__ import annotations

from typing import Final

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPixmap, QShowEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from application.messages_es import MessageCatalog
from application.use_cases.common import range_errors_with_total
from domain.errors import FolioError
from domain.watermark import (
    DEFAULT_OPACITY,
    MAX_OPACITY,
    MIN_OPACITY,
    WatermarkColor,
    WatermarkLayout,
    WatermarkOptions,
    WatermarkScope,
    WatermarkSize,
    build_watermark_plan,
    normalize_watermark_text,
)
from ui import strings_es
from ui.dialogs.fixed_dialog import fit_dialog, repolish
from ui.dialogs.stamp_common import add_header, make_range_edit
from ui.widgets.jump_slider import JumpSlider
from ui.widgets.stamp_preview import WatermarkPreview

DIALOG_WIDTH: Final = 520
_SWATCH_PX: Final = 12
_LAYOUTS: Final = tuple(WatermarkLayout(name) for name, _label in strings_es.WatermarkDialog.LAYOUTS)
_SIZES: Final = tuple(WatermarkSize(name) for name, _label in strings_es.WatermarkDialog.SIZES)
_COLORS: Final = tuple(WatermarkColor(name) for name, _label in strings_es.WatermarkDialog.COLORS)


def pages_text(count: int) -> str:
    text = strings_es.WatermarkDialog
    return text.PAGES_ONE if count == 1 else text.PAGES_MANY.format(count=count)


def _swatch(color: WatermarkColor) -> QIcon:
    pixmap = QPixmap(_SWATCH_PX, _SWATCH_PX)
    pixmap.fill(QColor(*color.rgb))
    return QIcon(pixmap)


class WatermarkDialog(QDialog):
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
        text = strings_es.WatermarkDialog
        self._total = page_count
        self._catalog = catalog if catalog is not None else MessageCatalog()
        self._options: WatermarkOptions | None = None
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

        form.addWidget(QLabel(text.TEXT_LABEL, self))
        self.text_edit = QLineEdit(self)
        self.text_edit.setPlaceholderText(text.TEXT_PLACEHOLDER)
        self.text_edit.setClearButtonEnabled(True)
        self.text_edit.setAccessibleName(text.TEXT_LABEL)
        self.text_edit.setProperty("state", "")
        form.addWidget(self.text_edit)

        form.addWidget(QLabel(text.LAYOUT_LABEL, self))
        self.layout_combo = QComboBox(self)
        for _name, label in text.LAYOUTS:
            self.layout_combo.addItem(label)
        form.addWidget(self.layout_combo)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(4)
        grid.addWidget(QLabel(text.SIZE_LABEL, self), 0, 0)
        grid.addWidget(QLabel(text.COLOR_LABEL, self), 0, 1)
        self.size_combo = QComboBox(self)
        for _name, label in text.SIZES:
            self.size_combo.addItem(label)
        self.size_combo.setCurrentIndex(_SIZES.index(WatermarkSize.MEDIUM))
        self.color_combo = QComboBox(self)
        self.color_combo.setIconSize(QSize(_SWATCH_PX, _SWATCH_PX))
        for (_name, label), color in zip(text.COLORS, _COLORS, strict=True):
            self.color_combo.addItem(_swatch(color), label)
        grid.addWidget(self.size_combo, 1, 0)
        grid.addWidget(self.color_combo, 1, 1)
        form.addLayout(grid)

        opacity_row = QHBoxLayout()
        opacity_row.addWidget(QLabel(text.OPACITY_LABEL, self))
        opacity_row.addStretch(1)
        self.opacity_label = QLabel(self)
        opacity_row.addWidget(self.opacity_label)
        form.addLayout(opacity_row)
        self.opacity_slider = JumpSlider(Qt.Orientation.Horizontal, self)
        self.opacity_slider.setRange(MIN_OPACITY, MAX_OPACITY)
        self.opacity_slider.setPageStep(5)
        self.opacity_slider.setValue(DEFAULT_OPACITY)
        self.opacity_slider.setToolTip(text.OPACITY_TOOLTIP)
        self.opacity_slider.setAccessibleName(text.OPACITY_LABEL)
        form.addWidget(self.opacity_slider)

        form.addSpacing(2)
        form.addWidget(QLabel(text.SCOPE_LABEL, self))
        self._scope_group = QButtonGroup(self)
        self.all_radio = QRadioButton(text.SCOPE_ALL.label, self)
        self.all_radio.setToolTip(text.SCOPE_ALL.tooltip)
        self._scope_group.addButton(self.all_radio)
        form.addWidget(self.all_radio)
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
        self.preview = WatermarkPreview(self)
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
            ok.setText(text.ADD)
        if cancel is not None:
            cancel.setText(strings_es.Dialogs.CANCEL)
        layout.addWidget(self.buttons)

        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.text_edit.textChanged.connect(self._on_text_changed)
        self.layout_combo.currentIndexChanged.connect(self._refresh_preview)
        self.size_combo.currentIndexChanged.connect(self._refresh_preview)
        self.color_combo.currentIndexChanged.connect(self._refresh_preview)
        self.opacity_slider.valueChanged.connect(self._on_opacity_changed)
        self._scope_group.buttonToggled.connect(self._on_scope_toggled)
        self.range_edit.textChanged.connect(self._clear_errors)
        self._on_opacity_changed(self.opacity_slider.value())
        self._fit()

    # -- estado ---------------------------------------------------------------------------
    def options(self) -> WatermarkOptions | None:
        """Las opciones validadas tras aceptar; ``None`` si se cancelÃ³."""
        return self._options

    def watermark_layout(self) -> WatermarkLayout:
        return _LAYOUTS[self.layout_combo.currentIndex()]

    def watermark_size(self) -> WatermarkSize:
        return _SIZES[self.size_combo.currentIndex()]

    def watermark_color(self) -> WatermarkColor:
        return _COLORS[self.color_combo.currentIndex()]

    def scope(self) -> WatermarkScope:
        return WatermarkScope.CUSTOM if self.custom_radio.isChecked() else WatermarkScope.ALL

    def _current_options(self) -> WatermarkOptions:
        scope = self.scope()
        return WatermarkOptions(
            text=self.text_edit.text(),
            layout=self.watermark_layout(),
            opacity=self.opacity_slider.value(),
            size=self.watermark_size(),
            color=self.watermark_color(),
            scope=scope,
            range_text=self.range_edit.text().strip() if scope is WatermarkScope.CUSTOM else None,
        )

    def _refresh_preview(self, *_args: object) -> None:
        self.preview.set_options(
            self.text_edit.text(),
            self.watermark_layout(),
            self.opacity_slider.value(),
            self.watermark_size(),
            self.watermark_color(),
        )

    def _on_opacity_changed(self, value: int) -> None:
        self.opacity_label.setText(strings_es.WatermarkDialog.OPACITY_VALUE.format(value=value))
        self._refresh_preview()

    def _on_scope_toggled(self, *_args: object) -> None:
        custom = self.custom_radio.isChecked()
        self.range_edit.setEnabled(custom)
        if custom:
            self.range_edit.setFocus(Qt.FocusReason.OtherFocusReason)
        self._clear_errors()

    def _on_text_changed(self, value: str) -> None:
        """Avisa en el acto de un texto que nunca servirÃ¡ (muy largo o con caracteres raros);
        el vacÃ­o solo se reclama al aceptar."""
        self._clear_errors()
        self._refresh_preview()
        if not value.strip():
            return
        try:
            normalize_watermark_text(value)
        except FolioError as error:
            self._show_error(error, self.text_edit)

    def _clear_errors(self, *_args: object) -> None:
        for edit in (self.text_edit, self.range_edit):
            if edit.property("state") == "error":
                repolish(edit, "")
        if self.error_label.isVisible():
            self.error_label.setVisible(False)
            self._fit()

    # -- aceptar --------------------------------------------------------------------------
    def accept(self) -> None:
        offender = self.text_edit
        try:
            normalize_watermark_text(self.text_edit.text())
            offender = self.range_edit
            options = self._current_options()
            with range_errors_with_total(self._total):
                build_watermark_plan(options, self._total)
        except FolioError as error:
            self._show_error(error, offender)
            return
        self._options = options
        super().accept()

    def _show_error(self, error: FolioError, offender: QLineEdit) -> None:
        repolish(offender, "error")
        self.error_label.setText(self._catalog.message_for(error))
        self.error_label.setVisible(True)
        self._fit()
        offender.setFocus()

    # -- tamaÃ±o ---------------------------------------------------------------------------
    def _fit(self) -> None:
        fit_dialog(self, DIALOG_WIDTH)

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self._fit()  # con la hoja de estilos aplicada las fuentes miden lo real
        self.text_edit.setFocus(Qt.FocusReason.OtherFocusReason)

