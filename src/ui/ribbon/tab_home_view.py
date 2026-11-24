"""Pestaña "Inicio / Ver": compone "Abrir", la barra de navegación y la barra de zoom."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QWidget

from application.messages_es import MessageCatalog
from domain.config import ZoomConfig
from ui import strings_es
from ui.ribbon.tool_button import RibbonToolButton
from ui.viewer.nav_bar import NavBar
from ui.viewer.zoom_bar import ZoomBar

_DIVIDER_HEIGHT = 40


def make_divider() -> QFrame:
    """Línea vertical sutil que separa grupos del Ribbon."""
    divider = QFrame()
    divider.setObjectName("ribbonDivider")
    divider.setFrameShape(QFrame.Shape.VLine)
    divider.setFixedSize(1, _DIVIDER_HEIGHT)
    return divider


class HomeTab(QWidget):
    """No duplica controles: la navegación vive en ``NavBar`` y el zoom en ``ZoomBar``."""

    open_requested = Signal()

    def __init__(
        self,
        zoom: ZoomConfig | None = None,
        catalog: MessageCatalog | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.open_button = RibbonToolButton(strings_es.Ribbon.OPEN, "open")
        self.nav_bar = NavBar(catalog)
        self.zoom_bar = ZoomBar(zoom)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 4, 10, 4)
        layout.setSpacing(12)
        center = Qt.AlignmentFlag.AlignVCenter
        layout.addWidget(self.open_button, 0, center)
        layout.addWidget(make_divider(), 0, center)
        layout.addWidget(self.nav_bar, 0, center)
        layout.addWidget(make_divider(), 0, center)
        layout.addWidget(self.zoom_bar, 0, center)
        layout.addStretch(1)

        self.open_button.clicked.connect(self.open_requested)

    def set_document_open(self, document_open: bool) -> None:
        self.nav_bar.set_document_open(document_open)
        self.zoom_bar.set_document_open(document_open)

    def set_page_state(self, current: int, total: int) -> None:
        self.nav_bar.set_page_state(current, total)

    def set_zoom(self, centi_percent: int) -> None:
        self.zoom_bar.set_zoom(centi_percent)

    def configure_zoom(self, zoom: ZoomConfig) -> None:
        self.zoom_bar.configure(zoom)
