"""Barra de navegación: anterior, página actual editable, total y siguiente."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QStyle, QVBoxLayout, QWidget

from application.messages_es import MessageCatalog
from domain.errors import FolioError
from domain.navigation import parse_page_input
from ui import strings_es
from ui.ribbon.tool_button import RibbonToolButton

_PAGE_EDIT_WIDTH = 56


class NavBar(QWidget):
    page_requested = Signal(int)  # página válida escrita por la persona (base 1)
    previous_requested = Signal()
    next_requested = Signal()

    def __init__(self, catalog: MessageCatalog | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._catalog = catalog if catalog is not None else MessageCatalog()
        self._current = 0
        self._total = 0
        ribbon = strings_es.Ribbon
        self.previous_button = RibbonToolButton(
            ribbon.PREVIOUS_PAGE, QStyle.StandardPixmap.SP_ArrowLeft
        )
        self.next_button = RibbonToolButton(ribbon.NEXT_PAGE, QStyle.StandardPixmap.SP_ArrowRight)
        self.previous_button.set_compact()
        self.next_button.set_compact()
        self.page_edit = QLineEdit()
        self.page_edit.setFixedWidth(_PAGE_EDIT_WIDTH)
        self.page_edit.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.page_edit.setToolTip(strings_es.Viewer.PAGE_INPUT_TOOLTIP)
        self.page_edit.setAccessibleName(strings_es.Viewer.PAGE_RANGE_LABEL)
        self.total_label = QLabel()
        self.message_label = QLabel()
        self.message_label.setObjectName("errorText")
        self.message_label.setWordWrap(True)

        row = QHBoxLayout()
        for widget in (self.previous_button, self.page_edit, self.total_label, self.next_button):
            row.addWidget(widget)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(row)
        layout.addWidget(self.message_label)

        self.previous_button.clicked.connect(self.previous_requested)
        self.next_button.clicked.connect(self.next_requested)
        self.page_edit.returnPressed.connect(self._on_enter)
        self.set_document_open(False)

    @property
    def indicator_text(self) -> str:
        """Texto visible con el formato "actual / total" (req. 15.3)."""
        return strings_es.Ribbon.PAGE_INDICATOR.format(current=self._current, total=self._total)

    def set_document_open(self, document_open: bool) -> None:
        self.previous_button.set_document_open(document_open)
        self.next_button.set_document_open(document_open)
        self.page_edit.setEnabled(document_open)
        if document_open:
            self.set_page_state(self._current, self._total)
        else:
            self._current = 0
            self._total = 0
            self._show_state()

    def set_page_state(self, current: int, total: int) -> None:
        """Muestra la página actual y el total; deshabilita anterior/siguiente en los extremos."""
        self._current = current
        self._total = total
        self.message_label.clear()
        self._show_state()
        if total > 0 and self.previous_button.blocked_reason is None:
            self.previous_button.setEnabled(current > 1)
            self.next_button.setEnabled(current < total)

    def _show_state(self) -> None:
        self.page_edit.setText(str(self._current) if self._current else "")
        self.total_label.setText(strings_es.Viewer.PAGE_TOTAL.format(total=self._total))

    def _on_enter(self) -> None:
        try:
            page = parse_page_input(self.page_edit.text(), self._total)
        except FolioError as error:
            # La página y el contenido se conservan; solo se explica el rango válido (req. 15.5).
            self.page_edit.setText(str(self._current))
            self.message_label.setText(self._catalog.message_for(error))
            return
        except ValueError:
            return
        self.message_label.clear()
        self.page_requested.emit(page)
