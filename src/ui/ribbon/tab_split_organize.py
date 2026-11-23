"""Pestaña "Cortar y Organizar": campo de rango y acciones sobre páginas."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QLineEdit, QStyle, QWidget

from ui import strings_es
from ui.ribbon.tool_button import RibbonToolButton


class SplitOrganizeTab(QWidget):
    split_requested = Signal(str)  # texto del rango
    extract_requested = Signal(str)
    delete_requested = Signal(str)
    rotate_requested = Signal(str, int)  # texto del rango (puede ir vacío) y ángulo

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        ribbon = strings_es.Ribbon
        self.range_edit = QLineEdit()
        self.range_edit.setPlaceholderText(ribbon.RANGE_PLACEHOLDER)
        self.range_edit.setClearButtonEnabled(True)
        self.range_edit.setAccessibleName(ribbon.RANGE_LABEL)
        self.range_edit.setMinimumWidth(180)
        self.total_hint = QLabel()
        self.total_hint.setObjectName("hintText")
        self.angle_combo = QComboBox()
        for label, angle in ribbon.ROTATE_OPTIONS:
            self.angle_combo.addItem(label, angle)
        self.angle_combo.setAccessibleName(ribbon.ROTATE_ANGLE_LABEL)

        self.split_button = RibbonToolButton(ribbon.SPLIT, QStyle.StandardPixmap.SP_FileDialogContentsView)
        self.extract_button = RibbonToolButton(ribbon.EXTRACT, QStyle.StandardPixmap.SP_ArrowRight)
        self.delete_button = RibbonToolButton(ribbon.DELETE, QStyle.StandardPixmap.SP_TrashIcon)
        self.rotate_button = RibbonToolButton(ribbon.ROTATE, QStyle.StandardPixmap.SP_BrowserReload)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.addWidget(QLabel(ribbon.RANGE_LABEL))
        layout.addWidget(self.range_edit)
        layout.addWidget(self.total_hint)
        for button in self.document_tools:
            layout.addWidget(button)
        layout.addWidget(QLabel(ribbon.ROTATE_ANGLE_LABEL))
        layout.addWidget(self.angle_combo)
        layout.addStretch(1)

        self.split_button.clicked.connect(lambda: self.split_requested.emit(self.range_text()))
        self.extract_button.clicked.connect(lambda: self.extract_requested.emit(self.range_text()))
        self.delete_button.clicked.connect(lambda: self.delete_requested.emit(self.range_text()))
        self.rotate_button.clicked.connect(
            lambda: self.rotate_requested.emit(self.range_text(), self.selected_angle())
        )
        self.set_document_open(False)

    @property
    def document_tools(self) -> tuple[RibbonToolButton, ...]:
        return (self.split_button, self.extract_button, self.delete_button, self.rotate_button)

    def range_text(self) -> str:
        return self.range_edit.text().strip()

    def selected_angle(self) -> int:
        return int(self.angle_combo.currentData())

    def set_document_open(self, document_open: bool, total_pages: int = 0) -> None:
        """Habilita las acciones y muestra el total de páginas junto al campo (req. 2.8)."""
        for button in self.document_tools:
            button.set_document_open(document_open)
        self.range_edit.setEnabled(document_open)
        self.angle_combo.setEnabled(document_open)
        if document_open and total_pages > 0:
            self.total_hint.setText(strings_es.Ribbon.RANGE_TOTAL_HINT.format(total=total_pages))
        else:
            self.total_hint.clear()
            self.range_edit.clear()
