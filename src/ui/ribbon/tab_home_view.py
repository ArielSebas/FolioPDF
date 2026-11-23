"""Pestaña "Inicio / Ver": compone "Abrir", la barra de navegación y la barra de zoom."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QStyle, QWidget

from application.messages_es import MessageCatalog
from domain.config import ZoomConfig
from ui import strings_es
from ui.ribbon.tool_button import RibbonToolButton
from ui.viewer.nav_bar import NavBar
from ui.viewer.zoom_bar import ZoomBar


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
        self.open_button = RibbonToolButton(
            strings_es.Ribbon.OPEN, QStyle.StandardPixmap.SP_DialogOpenButton
        )
        self.nav_bar = NavBar(catalog)
        self.zoom_bar = ZoomBar(zoom)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.addWidget(self.open_button)
        layout.addWidget(self.nav_bar)
        layout.addWidget(self.zoom_bar)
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
