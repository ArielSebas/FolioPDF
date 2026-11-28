"""Barra compacta «Buscar en el documento» (Ctrl+F), integrada encima del visor.

Solo es interfaz: avisa con señales y muestra el contador. La búsqueda la coordina
``SearchController``.
"""
from __future__ import annotations

from typing import Final

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QToolButton, QWidget

from ui import strings_es
from ui.strings_es import ToolText

QUERY_DEBOUNCE_MS: Final = 250
FIELD_MIN_WIDTH: Final = 220
FIELD_MAX_WIDTH: Final = 360


class _SearchField(QLineEdit):
    """Enter pide la siguiente coincidencia y Shift+Enter la anterior."""

    next_pressed = Signal()
    previous_pressed = Signal()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                self.previous_pressed.emit()
            else:
                self.next_pressed.emit()
            event.accept()
            return
        super().keyPressEvent(event)


def _button(tool: ToolText, object_name: str = "searchBarButton") -> QToolButton:
    button = QToolButton()
    button.setObjectName(object_name)
    button.setText(tool.label)
    button.setToolTip(tool.tooltip_with_shortcut())
    button.setAccessibleName(tool.label)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
    return button


class SearchBar(QWidget):
    """Oculta por defecto. ``query_changed`` sale con retardo al escribir y de inmediato con
    Enter si el texto cambió desde la última consulta."""

    query_changed = Signal(str)
    next_requested = Signal()
    previous_requested = Signal()
    close_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        text = strings_es.Search
        self.setObjectName("searchBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._submitted = ""
        self.field = _SearchField()
        self.field.setPlaceholderText(text.PLACEHOLDER)
        self.field.setToolTip(text.FIELD_TOOLTIP)
        self.field.setAccessibleName(text.PLACEHOLDER)
        self.field.setClearButtonEnabled(True)
        self.field.setMinimumWidth(FIELD_MIN_WIDTH)
        self.field.setMaximumWidth(FIELD_MAX_WIDTH)
        self.count_label = QLabel()
        self.count_label.setObjectName("searchCount")
        self.count_label.setAccessibleName(text.PLACEHOLDER)
        self.previous_button = _button(text.PREVIOUS)
        self.next_button = _button(text.NEXT)
        self.close_button = _button(text.CLOSE, "searchBarClose")
        self.close_button.setText(text.SYMBOL_CLOSE)
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(QUERY_DEBOUNCE_MS)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 4, 10, 4)
        layout.setSpacing(6)
        for widget in (self.field, self.count_label, self.previous_button, self.next_button):
            layout.addWidget(widget, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addStretch(1)
        layout.addWidget(self.close_button, 0, Qt.AlignmentFlag.AlignVCenter)

        self.field.textChanged.connect(lambda _text: self._debounce.start())
        self._debounce.timeout.connect(self._emit_query)
        self.field.next_pressed.connect(self._on_next)
        self.field.previous_pressed.connect(self._on_previous)
        self.next_button.clicked.connect(self.next_requested)
        self.previous_button.clicked.connect(self.previous_requested)
        self.close_button.clicked.connect(self.close_requested)
        self.set_status(0, 0)
        self.hide()

    # -- estado -------------------------------------------------------------------------------

    @property
    def query(self) -> str:
        return self.field.text()

    def focus_field(self) -> None:
        """Da el foco al campo y selecciona lo que hubiera escrito antes."""
        self.field.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.field.selectAll()

    def clear_query(self) -> None:
        """Vacía el campo sin avisar y cancela cualquier consulta pendiente."""
        self._debounce.stop()
        self._submitted = ""
        self.field.blockSignals(True)
        self.field.clear()
        self.field.blockSignals(False)
        self.set_status(0, 0)

    def mark_submitted(self, query: str) -> None:
        """Registra la consulta que ya está en marcha (evita repetirla con Enter)."""
        self._submitted = query

    def set_status(
        self, current: int, total: int, *, searching: bool = False, truncated: bool = False
    ) -> None:
        """«2 de 14», «Sin resultados» (hay consulta pero no coincidencias) o vacío."""
        text = strings_es.Search
        has_query = bool(self.field.text().strip())
        if searching:
            label = text.SEARCHING
        elif not has_query:
            label = ""
        elif total <= 0:
            label = text.NO_RESULTS
        else:
            template = text.COUNT_TRUNCATED if truncated else text.COUNT
            label = template.format(current=current, total=total)
        self.count_label.setText(label)
        empty = has_query and total <= 0 and not searching
        self.count_label.setProperty("state", "empty" if empty else "ok")
        self.count_label.style().unpolish(self.count_label)
        self.count_label.style().polish(self.count_label)
        enabled = total > 1
        self.previous_button.setEnabled(enabled)
        self.next_button.setEnabled(enabled)

    def show_failure(self) -> None:
        """La búsqueda falló: lo dice con el mismo estilo que «Sin resultados»."""
        self.set_status(0, 0)
        self.count_label.setText(strings_es.Search.FAILED)
        self.count_label.setProperty("state", "empty")
        self.count_label.style().unpolish(self.count_label)
        self.count_label.style().polish(self.count_label)

    # -- eventos internos ---------------------------------------------------------------------

    def _emit_query(self) -> None:
        query = self.field.text()
        self._submitted = query
        self.query_changed.emit(query)

    def _flush_pending_query(self) -> bool:
        """Con Enter, si el texto cambió y aún no se consultó, se consulta ya."""
        if self.field.text() != self._submitted:
            self._debounce.stop()
            self._emit_query()
            return True
        return False

    def _on_next(self) -> None:
        if not self._flush_pending_query():
            self.next_requested.emit()

    def _on_previous(self) -> None:
        if not self._flush_pending_query():
            self.previous_requested.emit()
