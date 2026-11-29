"""Opciones de exportación a imágenes: formato, calidad, calidad JPG y rango opcional."""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from application.messages_es import MessageCatalog
from application.ports.pdf_engine import PdfEnginePort
from domain.config import DEFAULT_MAX_IMAGE_SIDE_PX
from domain.errors import FolioError
from domain.images import (
    DEFAULT_JPG_QUALITY,
    MAX_JPG_QUALITY,
    MIN_JPG_QUALITY,
    ImageExportOptions,
    ImageFormat,
    ImageQuality,
)
from domain.page_range import format_page_selection, parse_page_ranges
from ui import strings_es
from ui.validators import page_range_validator
from ui.widgets.page_picker_widget import PagePickerWidget, initial_selection


class ImageExportDialog(QDialog):
    """PNG y "Estándar (150 DPI)" por defecto; la calidad JPG solo aplica al formato JPG."""

    def __init__(
        self,
        total_pages: int,
        *,
        max_side_px: int = DEFAULT_MAX_IMAGE_SIDE_PX,
        engine: PdfEnginePort | None = None,
        source: Path | None = None,
        initial_pages: Sequence[int] = (),
        catalog: MessageCatalog | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        text = strings_es.ImageExportDialog
        self._total = total_pages
        self._max_side_px = max_side_px
        self._catalog = catalog if catalog is not None else MessageCatalog()
        self.setWindowTitle(text.TITLE)
        self.setModal(True)
        self.setMinimumWidth(480)

        self.format_combo = QComboBox()
        self.format_combo.addItem(text.FORMAT_PNG, ImageFormat.PNG)
        self.format_combo.addItem(text.FORMAT_JPG, ImageFormat.JPG)
        self.quality_combo = QComboBox()
        for label, quality in (
            (text.QUALITY_SCREEN, ImageQuality.SCREEN_96),
            (text.QUALITY_STANDARD, ImageQuality.STANDARD_150),
            (text.QUALITY_HIGH, ImageQuality.HIGH_300),
        ):
            self.quality_combo.addItem(label, quality)
        self.quality_combo.setCurrentIndex(self.quality_combo.findData(ImageQuality.STANDARD_150))
        self.jpg_quality_spin = QSpinBox()
        self.jpg_quality_spin.setRange(MIN_JPG_QUALITY, MAX_JPG_QUALITY)
        self.jpg_quality_spin.setValue(DEFAULT_JPG_QUALITY)
        self.jpg_quality_spin.setSuffix(text.JPG_QUALITY_SUFFIX)
        self.jpg_quality_spin.setToolTip(text.JPG_QUALITY_TOOLTIP)
        self.jpg_quality_spin.setAccessibleName(text.JPG_QUALITY_LABEL)
        self.range_edit = QLineEdit()
        self.range_edit.setPlaceholderText(strings_es.Ribbon.RANGE_PLACEHOLDER)
        self.range_edit.setClearButtonEnabled(True)
        self.range_edit.setValidator(page_range_validator(self.range_edit))
        self.error_label = QLabel()
        self.error_label.setObjectName("errorText")
        self.error_label.setWordWrap(True)

        layout = QVBoxLayout(self)
        self.jpg_quality_label = QLabel(text.JPG_QUALITY_LABEL)
        for label_text, widget in (
            (text.FORMAT_LABEL, self.format_combo),
            (text.QUALITY_LABEL, self.quality_combo),
        ):
            layout.addWidget(QLabel(label_text))
            layout.addWidget(widget)
        layout.addWidget(self.jpg_quality_label)
        layout.addWidget(self.jpg_quality_spin)
        layout.addWidget(QLabel(text.RANGE_LABEL))
        layout.addWidget(self.range_edit)
        hint = QLabel(strings_es.RangeDialog.TOTAL_HINT.format(total=total_pages))
        hint.setObjectName("hintText")
        layout.addWidget(hint)
        chosen = initial_selection(initial_pages, total_pages)
        if chosen:
            self.range_edit.setText(format_page_selection(chosen, total_pages))
        # Único elemento que crece al estirar el diálogo: los controles quedan agrupados.
        self.page_picker = PagePickerWidget(total_pages, engine, source, chosen)
        self.page_picker.bind_line_edit(self.range_edit)
        layout.addWidget(self.page_picker, 1)
        layout.addWidget(self.error_label)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        cancel = self.buttons.button(QDialogButtonBox.StandardButton.Cancel)
        if ok is not None:
            ok.setText(text.EXPORT)
        if cancel is not None:
            cancel.setText(strings_es.Dialogs.CANCEL)
        layout.addWidget(self.buttons)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.format_combo.currentIndexChanged.connect(lambda _: self._refresh_jpg_state())
        self._refresh_jpg_state()

    def image_format(self) -> ImageFormat:
        return ImageFormat(self.format_combo.currentData())

    def options(self) -> ImageExportOptions:
        """Opciones elegidas. El dominio rechaza una calidad JPG fuera de 1 a 100."""
        return ImageExportOptions(
            format=self.image_format(),
            quality=ImageQuality(self.quality_combo.currentData()),
            jpg_quality=self.jpg_quality_spin.value(),
            max_side_px=self._max_side_px,
        )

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
        self.page_picker.shutdown()
        super().accept()

    def done(self, result: int) -> None:
        self.page_picker.shutdown()
        super().done(result)

    def _refresh_jpg_state(self) -> None:
        is_jpg = self.image_format() is ImageFormat.JPG
        self.jpg_quality_spin.setEnabled(is_jpg)
        self.jpg_quality_label.setEnabled(is_jpg)
