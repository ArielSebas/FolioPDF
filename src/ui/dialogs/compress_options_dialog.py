"""Opciones de «Comprimir PDF»: datos del archivo y elección del nivel (Equilibrada por defecto).

Además de los tres niveles ofrece «Personalizada — forzar compresión», con un deslizador de
intensidad y una advertencia en rojo que solo aparecen al elegirla. El diálogo tiene tamaño
fijo (sin estirarse al maximizar): se recalcula solo cuando aparece o se oculta la parte
personalizada, así los controles quedan siempre juntos y sin recortes.
"""
from __future__ import annotations

from typing import Final

from PySide6.QtCore import Qt
from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QRadioButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from domain.compression import (
    DEFAULT_COMPRESSION_LEVEL,
    DEFAULT_CUSTOM_STRENGTH,
    MAX_CUSTOM_STRENGTH,
    MIN_CUSTOM_STRENGTH,
    CompressionLevel,
)
from ui import strings_es
from ui.compression_text import format_file_info
from ui.dialogs.compress_choice import CompressChoice
from ui.strings_es import ToolText

DIALOG_WIDTH: Final = 520


def level_texts() -> dict[CompressionLevel, ToolText]:
    text = strings_es.CompressDialog
    return {
        CompressionLevel.LOW: text.LEVEL_LOW,
        CompressionLevel.MEDIUM: text.LEVEL_MEDIUM,
        CompressionLevel.HIGH: text.LEVEL_HIGH,
    }


class CompressOptionsDialog(QDialog):
    """Muestra solo el nombre del archivo (nunca la ruta), sus páginas y su tamaño actual."""

    def __init__(
        self,
        file_name: str,
        page_count: int,
        size_bytes: int,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        text = strings_es.CompressDialog
        self.setWindowTitle(text.TITLE)
        self.setModal(True)
        layout = QVBoxLayout(self)
        layout.setSpacing(4)
        self.intro_label = QLabel(text.INTRO)
        self.intro_label.setWordWrap(True)
        layout.addWidget(self.intro_label)
        self.file_label = QLabel(format_file_info(file_name, page_count, size_bytes))
        self.file_label.setObjectName("confirmationPath")
        self.file_label.setWordWrap(True)
        layout.addWidget(self.file_label)
        layout.addSpacing(6)
        layout.addWidget(QLabel(text.LEVEL_LABEL))
        self._group = QButtonGroup(self)
        self.radios: dict[CompressionLevel, QRadioButton] = {}
        for level, tool in level_texts().items():
            radio = QRadioButton(tool.label)
            radio.setToolTip(tool.tooltip)
            radio.setChecked(level is DEFAULT_COMPRESSION_LEVEL)
            self._group.addButton(radio)
            self.radios[level] = radio
            layout.addWidget(radio)
            layout.addWidget(self._description(tool.tooltip))
        self.custom_radio = QRadioButton(text.LEVEL_CUSTOM.label)
        self.custom_radio.setToolTip(text.LEVEL_CUSTOM.tooltip)
        self._group.addButton(self.custom_radio)
        layout.addWidget(self.custom_radio)
        layout.addWidget(self._description(text.LEVEL_CUSTOM.tooltip))
        self._build_custom_box(layout)
        layout.addSpacing(6)
        self.note_label = QLabel(text.NOTE)
        self.note_label.setObjectName("hintText")
        self.note_label.setWordWrap(True)
        layout.addWidget(self.note_label)
        layout.addStretch(1)  # el espacio sobrante (si lo hubiera) va antes de los botones
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        cancel = self.buttons.button(QDialogButtonBox.StandardButton.Cancel)
        if ok is not None:
            ok.setText(text.COMPRESS)
        if cancel is not None:
            cancel.setText(strings_es.Dialogs.CANCEL)
        layout.addWidget(self.buttons)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.custom_radio.toggled.connect(self._on_custom_toggled)
        self.slider.valueChanged.connect(self._on_strength_changed)
        self._on_strength_changed(self.slider.value())
        self._fit()

    @staticmethod
    def _description(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("hintText")
        label.setWordWrap(True)
        label.setContentsMargins(24, 0, 0, 6)
        return label

    def _build_custom_box(self, layout: QVBoxLayout) -> None:
        text = strings_es.CompressDialog
        self.custom_box = QWidget()
        box = QVBoxLayout(self.custom_box)
        box.setContentsMargins(24, 0, 0, 0)
        box.setSpacing(4)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.soft_label = QLabel(text.CUSTOM_SOFT)
        self.soft_label.setObjectName("hintText")
        self.extreme_label = QLabel(text.CUSTOM_EXTREME)
        self.extreme_label.setObjectName("hintText")
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(MIN_CUSTOM_STRENGTH, MAX_CUSTOM_STRENGTH)
        self.slider.setValue(DEFAULT_CUSTOM_STRENGTH)
        self.slider.setToolTip(text.CUSTOM_SLIDER_TOOLTIP)
        self.slider.setAccessibleName(text.CUSTOM_STRENGTH.format(value=""))
        row.addWidget(self.soft_label)
        row.addWidget(self.slider, 1)
        row.addWidget(self.extreme_label)
        box.addLayout(row)
        self.strength_label = QLabel()
        self.strength_label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        box.addWidget(self.strength_label)
        self.warning_label = QLabel(text.CUSTOM_WARNING)
        self.warning_label.setObjectName("errorText")  # rojo del tema para errores y avisos
        self.warning_label.setWordWrap(True)
        box.addWidget(self.warning_label)
        self.custom_box.setVisible(False)
        layout.addWidget(self.custom_box)

    # -- tamaño fijo ---------------------------------------------------------------------

    def _fit(self) -> None:
        """Ancho fijo y alto justo para el contenido visible: no se estira ni se recorta."""
        layout = self.layout()
        if layout is None:
            return
        layout.activate()
        height = max(layout.totalHeightForWidth(DIALOG_WIDTH), layout.totalMinimumSize().height())
        self.setFixedSize(DIALOG_WIDTH, height)

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self._fit()  # con la hoja de estilos ya aplicada las fuentes miden lo real

    # -- estado --------------------------------------------------------------------------

    def _on_custom_toggled(self, checked: bool) -> None:
        self.custom_box.setVisible(checked)
        self._fit()

    def _on_strength_changed(self, value: int) -> None:
        self.strength_label.setText(strings_es.CompressDialog.CUSTOM_STRENGTH.format(value=value))

    def is_custom(self) -> bool:
        return self.custom_radio.isChecked()

    def level(self) -> CompressionLevel:
        for level, radio in self.radios.items():
            if radio.isChecked():
                return level
        return DEFAULT_COMPRESSION_LEVEL

    def choice(self) -> CompressChoice:
        if self.is_custom():
            return CompressChoice(CompressionLevel.HIGH, self.slider.value())
        return CompressChoice(self.level())
