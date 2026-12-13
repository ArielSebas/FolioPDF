"""Pestaña "Cortar y Organizar": campo de rango y acciones sobre páginas.

El giro es explícito: "Girar páginas" solo gira en pantalla (vista previa) y "Guardar giro"
guarda la orientación en un PDF nuevo. Escribir en el campo o cambiar el ángulo no gira nada.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QMenu,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ui import strings_es
from ui.ribbon.tool_button import RibbonToolButton
from ui.validators import page_range_validator


DEFAULT_ROTATION = 90  # la parte principal de "Girar páginas" gira 90° a la derecha
_LONGEST_TOTAL = 9_999  # por encima del máximo de páginas configurable (2000 por defecto)


class SplitOrganizeTab(QWidget):
    split_requested = Signal(str)  # texto del rango
    extract_requested = Signal(str)
    delete_requested = Signal(str)
    insert_requested = Signal()
    rotate_preview_requested = Signal(str, int)  # rango (vacío = todas) y ángulo elegido
    save_rotation_requested = Signal()
    discard_preview_requested = Signal()
    range_typed = Signal(str)  # solo cuando la persona escribe; nunca al llamar a set_range_text

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        ribbon = strings_es.Ribbon
        self.range_edit = QLineEdit()
        self.range_edit.setPlaceholderText(ribbon.RANGE_PLACEHOLDER)
        self.range_edit.setClearButtonEnabled(True)
        self.range_edit.setValidator(page_range_validator(self.range_edit))
        self.range_edit.setAccessibleName(ribbon.RANGE_LABEL)
        self.range_edit.setMinimumWidth(120)
        self.range_edit.setToolTip(ribbon.RANGE_TOOLTIP)
        self.total_hint = QLabel()
        self.total_hint.setObjectName("hintText")

        self.preview_label = QLabel(ribbon.ROTATE_PREVIEW_BADGE)
        self.preview_label.setObjectName("previewBadge")
        self.preview_label.setToolTip(ribbon.ROTATE_PREVIEW_TOOLTIP)
        # Ancho fijo: la etiqueta nunca se recorta aunque se estreche la ventana.
        self.preview_label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.discard_button = QToolButton()
        self.discard_button.setObjectName("previewDiscardButton")
        self.discard_button.setText(ribbon.DISCARD_PREVIEW.label)
        self.discard_button.setToolTip(ribbon.DISCARD_PREVIEW.tooltip)
        self.discard_button.setAccessibleName(ribbon.DISCARD_PREVIEW.tooltip)
        self.discard_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.discard_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.discard_button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.preview_box = QWidget()
        preview_row = QHBoxLayout(self.preview_box)
        preview_row.setContentsMargins(0, 0, 0, 0)
        preview_row.setSpacing(4)
        preview_row.addWidget(self.preview_label)
        preview_row.addWidget(self.discard_button)
        policy = QSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        policy.setRetainSizeWhenHidden(True)  # mostrarlo no mueve ni recorta los botones
        self.preview_box.setSizePolicy(policy)
        self.preview_box.setVisible(False)

        self.split_button = RibbonToolButton(ribbon.SPLIT, "split")
        self.extract_button = RibbonToolButton(ribbon.EXTRACT, "extract")
        self.delete_button = RibbonToolButton(ribbon.DELETE, "delete")
        self.insert_button = RibbonToolButton(ribbon.INSERT_PAGES, "insert_pages")
        self.rotate_button = RibbonToolButton(ribbon.ROTATE, "rotate")
        # Parte principal: 90° a la derecha. Flecha: menú con los tres giros, que giran ya.
        self.rotate_menu = QMenu(self.rotate_button)
        self.rotate_actions: dict[int, QAction] = {}
        for label, angle in ribbon.ROTATE_OPTIONS:
            action = self.rotate_menu.addAction(label)
            action.triggered.connect(lambda _checked=False, angle=angle: self._emit_rotate(angle))
            self.rotate_actions[angle] = action
        self.rotate_button.setMenu(self.rotate_menu)
        self.rotate_button.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self.save_rotation_button = RibbonToolButton(ribbon.SAVE_ROTATION, "save_rotation")

        range_row = QHBoxLayout()
        range_row.addWidget(QLabel(ribbon.RANGE_LABEL))
        range_row.addWidget(self.range_edit)
        range_row.addWidget(self.total_hint)
        info_row = QHBoxLayout()
        info_row.addWidget(self.preview_box)
        info_row.addStretch(1)
        range_group = QVBoxLayout()
        range_group.setSpacing(4)
        range_group.addStretch(1)
        range_group.addLayout(range_row)
        range_group.addLayout(info_row)
        range_group.addStretch(1)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.setSpacing(6)
        layout.addLayout(range_group)
        for button in (
            self.split_button,
            self.extract_button,
            self.delete_button,
            self.insert_button,
        ):
            layout.addWidget(button)
        layout.addWidget(self.rotate_button)
        layout.addWidget(self.save_rotation_button)
        layout.addStretch(1)

        self.split_button.clicked.connect(lambda: self.split_requested.emit(self.range_text()))
        self.extract_button.clicked.connect(lambda: self.extract_requested.emit(self.range_text()))
        self.delete_button.clicked.connect(lambda: self.delete_requested.emit(self.range_text()))
        self.insert_button.clicked.connect(self.insert_requested)
        self.rotate_button.clicked.connect(lambda: self._emit_rotate(DEFAULT_ROTATION))
        self.range_edit.textEdited.connect(self.range_typed)
        self.save_rotation_button.clicked.connect(self.save_rotation_requested)
        self.discard_button.clicked.connect(self.discard_preview_requested)
        self._document_open = False
        self._preview_active = False
        self.set_document_open(False)

    def event(self, event: QEvent) -> bool:
        handled = super().event(event)
        if event.type() in (QEvent.Type.Polish, QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._reserve_hint_width()
            self._align_discard_button()
        return handled

    def _align_discard_button(self) -> None:
        """«Descartar» mide lo mismo de alto que la píldora «Vista previa sin guardar»."""
        self.preview_label.ensurePolished()
        self.discard_button.ensurePolished()
        self.discard_button.setFixedHeight(self.preview_label.sizeHint().height())

    def _reserve_hint_width(self) -> None:
        """Reserva sitio para "de N páginas" con el N más largo: el texto no pisa el campo."""
        longest = strings_es.Ribbon.RANGE_TOTAL_HINT.format(total=_LONGEST_TOTAL)
        self.total_hint.ensurePolished()
        self.total_hint.setMinimumWidth(self.total_hint.fontMetrics().horizontalAdvance(longest) + 4)

    @property
    def document_tools(self) -> tuple[RibbonToolButton, ...]:
        return (
            self.split_button,
            self.extract_button,
            self.delete_button,
            self.insert_button,
            self.rotate_button,
        )

    def range_text(self) -> str:
        return self.range_edit.text().strip()

    def set_range_text(self, text: str) -> None:
        """Rellena el campo desde el código (p. ej. la selección de miniaturas).

        ``setText`` no emite ``textEdited``, así que ``range_typed`` no se dispara y no hay bucle.
        """
        if self.range_edit.text() != text:
            self.range_edit.setText(text)

    def _emit_rotate(self, angle: int) -> None:
        self.rotate_preview_requested.emit(self.range_text(), angle)

    def set_preview_active(self, active: bool) -> None:
        """Muestra el aviso de vista previa y habilita "Guardar giro" solo con un giro activo."""
        self._preview_active = active
        self.preview_box.setVisible(active)
        self._refresh_save_button()

    def set_document_open(self, document_open: bool, total_pages: int = 0) -> None:
        """Habilita las acciones y muestra el total de páginas junto al campo (req. 2.8)."""
        self._document_open = document_open
        for button in self.document_tools:
            button.set_document_open(document_open)
        self.range_edit.setEnabled(document_open)
        if document_open and total_pages > 0:
            self.total_hint.setText(strings_es.Ribbon.RANGE_TOTAL_HINT.format(total=total_pages))
        else:
            self.total_hint.clear()
            self.range_edit.clear()
        self._refresh_save_button()

    def _refresh_save_button(self) -> None:
        if not self._document_open:
            self.save_rotation_button.set_document_open(False)
        elif not self._preview_active:
            self.save_rotation_button.set_blocked(strings_es.Ribbon.SAVE_ROTATION_NEEDS_PREVIEW)
        else:
            self.save_rotation_button.set_blocked(None)
