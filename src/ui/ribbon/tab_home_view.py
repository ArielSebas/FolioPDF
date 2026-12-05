"""Pestaña "Inicio / Ver": compone la barra de navegación y la barra de zoom.

Abrir o cambiar de PDF no está aquí: "Cambiar PDF" vive en la esquina del Ribbon y se ve en todas
las pestañas.
"""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QFrame, QHBoxLayout, QMenu, QToolButton, QWidget

from application.messages_es import MessageCatalog
from domain.config import ZoomConfig
from ui import strings_es
from ui.ribbon.icons import make_icon
from ui.ribbon.tool_button import RibbonToolButton
from ui.viewer.nav_bar import NavBar
from ui.viewer.zoom_bar import ZoomBar

_DIVIDER_HEIGHT = 40
_MENU_NAME_MAX_CHARS = 48
_MENU_FOLDER_MAX_CHARS = 24


def _shorten(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def menu_item_text(path: Path) -> str:
    """«archivo.pdf  —  Documentos» con «&» duplicado (si no, Qt lo toma como atajo)."""
    folder = path.parent.name or str(path.parent)
    text = strings_es.Recent.MENU_ITEM.format(
        name=_shorten(path.name, _MENU_NAME_MAX_CHARS),
        folder=_shorten(folder, _MENU_FOLDER_MAX_CHARS),
    )
    return text.replace("&", "&&")


def make_divider() -> QFrame:
    """Línea vertical sutil que separa grupos del Ribbon."""
    divider = QFrame()
    divider.setObjectName("ribbonDivider")
    divider.setFrameShape(QFrame.Shape.VLine)
    divider.setFixedSize(1, _DIVIDER_HEIGHT)
    return divider


class HomeTab(QWidget):
    """No duplica controles: la navegación vive en ``NavBar`` y el zoom en ``ZoomBar``.

    «Recientes» es un botón con menú que sirve con o sin PDF abierto."""

    recent_open_requested = Signal(object)  # Path
    clear_recent_requested = Signal()
    search_requested = Signal()
    print_requested = Signal()
    night_reading_toggled = Signal(bool)

    def __init__(
        self,
        zoom: ZoomConfig | None = None,
        catalog: MessageCatalog | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.nav_bar = NavBar(catalog)
        self.zoom_bar = ZoomBar(zoom)
        self.recent_button = RibbonToolButton(strings_es.Ribbon.RECENT, "recent")
        self.search_button = RibbonToolButton(strings_es.Ribbon.SEARCH, "search")
        self.print_button = RibbonToolButton(strings_es.Ribbon.PRINT, "print")
        self.night_button = RibbonToolButton(strings_es.Ribbon.NIGHT_READING, "night_reading")
        self.night_button.setCheckable(True)  # arranca desmarcado: es un estado de la sesión
        self.night_button.toggled.connect(self.night_reading_toggled)
        # «Lectura nocturna» va en 2 líneas: los cuatro botones reservan el mismo alto.
        for button in (self.recent_button, self.search_button, self.print_button, self.night_button):
            button.reserve_label_lines(2)
        self.recent_menu = QMenu(self.recent_button)
        self.recent_menu.setToolTipsVisible(True)  # la ruta completa va en el tooltip
        self.recent_button.setMenu(self.recent_menu)
        self.recent_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.recent_actions: list[QAction] = []
        self.clear_recent_action = QAction(strings_es.Recent.CLEAR.label, self)
        self.clear_recent_action.setToolTip(strings_es.Recent.CLEAR.tooltip)
        self.clear_recent_action.triggered.connect(self.clear_recent_requested)
        self.search_button.clicked.connect(self.search_requested)
        self.print_button.clicked.connect(self.print_requested)
        self.set_recent_files(())

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 4, 10, 4)
        layout.setSpacing(12)
        center = Qt.AlignmentFlag.AlignVCenter
        layout.addWidget(self.recent_button, 0, center)
        layout.addWidget(self.search_button, 0, center)
        layout.addWidget(self.print_button, 0, center)
        layout.addWidget(self.night_button, 0, center)
        layout.addWidget(make_divider(), 0, center)
        layout.addWidget(self.nav_bar, 0, center)
        layout.addWidget(make_divider(), 0, center)
        layout.addWidget(self.zoom_bar, 0, center)
        layout.addStretch(1)

    def set_recent_files(self, paths: Sequence[Path]) -> None:
        """Reconstruye el menú. Sin archivos muestra «Sin archivos recientes» (deshabilitado)."""
        self.recent_menu.clear()
        self.recent_actions = []
        if not paths:
            empty = self.recent_menu.addAction(strings_es.Recent.EMPTY)
            if empty is not None:
                empty.setEnabled(False)
            self.recent_actions = []
        for path in paths:
            action = self.recent_menu.addAction(make_icon("pdf_document"), menu_item_text(path))
            if action is None:
                continue
            action.setToolTip(str(path))
            action.triggered.connect(
                lambda _checked=False, path=path: self.recent_open_requested.emit(path)
            )
            self.recent_actions.append(action)
        self.recent_menu.addSeparator()
        self.recent_menu.addAction(self.clear_recent_action)
        self.clear_recent_action.setEnabled(bool(paths))

    def set_document_open(self, document_open: bool) -> None:
        self.search_button.set_document_open(document_open)
        self.print_button.set_document_open(document_open)
        self.night_button.set_document_open(document_open)
        self.nav_bar.set_document_open(document_open)
        self.zoom_bar.set_document_open(document_open)

    def set_night_reading_checked(self, checked: bool) -> None:
        """Refleja el estado del visor (p. ej. tras el atajo) sin emitir ``night_reading_toggled``."""
        blocked = self.night_button.blockSignals(True)
        self.night_button.setChecked(checked)
        self.night_button.blockSignals(blocked)

    def set_page_state(self, current: int, total: int) -> None:
        self.nav_bar.set_page_state(current, total)

    def set_zoom(self, centi_percent: int) -> None:
        self.zoom_bar.set_zoom(centi_percent)

    def configure_zoom(self, zoom: ZoomConfig) -> None:
        self.zoom_bar.configure(zoom)
