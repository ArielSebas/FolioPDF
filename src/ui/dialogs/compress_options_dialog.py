"""Opciones de «Comprimir PDF»: datos del archivo y elección del nivel (Equilibrada por defecto)."""
from __future__ import annotations

from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from domain.compression import DEFAULT_COMPRESSION_LEVEL, CompressionLevel
from ui import strings_es
from ui.compression_text import format_file_info
from ui.strings_es import ToolText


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
        self.setMinimumWidth(480)
        layout = QVBoxLayout(self)
        self.intro_label = QLabel(text.INTRO)
        self.intro_label.setWordWrap(True)
        layout.addWidget(self.intro_label)
        self.file_label = QLabel(format_file_info(file_name, page_count, size_bytes))
        self.file_label.setObjectName("confirmationPath")
        self.file_label.setWordWrap(True)
        layout.addWidget(self.file_label)
        layout.addWidget(QLabel(text.LEVEL_LABEL))
        self._group = QButtonGroup(self)
        self.radios: dict[CompressionLevel, QRadioButton] = {}
        for level, tool in level_texts().items():
            radio = QRadioButton(tool.label)
            radio.setToolTip(tool.tooltip)
            radio.setChecked(level is DEFAULT_COMPRESSION_LEVEL)
            description = QLabel(tool.tooltip)
            description.setObjectName("hintText")
            description.setWordWrap(True)
            description.setContentsMargins(24, 0, 0, 6)
            self._group.addButton(radio)
            self.radios[level] = radio
            layout.addWidget(radio)
            layout.addWidget(description)
        self.note_label = QLabel(text.NOTE)
        self.note_label.setObjectName("hintText")
        self.note_label.setWordWrap(True)
        layout.addWidget(self.note_label)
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

    def level(self) -> CompressionLevel:
        for level, radio in self.radios.items():
            if radio.isChecked():
                return level
        return DEFAULT_COMPRESSION_LEVEL
