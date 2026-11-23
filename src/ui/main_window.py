"""Ventana principal: Ribbon, bienvenida o visor, miniaturas, progreso y confirmación."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QMainWindow,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from domain.config import ZoomConfig
from ui import strings_es
from ui.ribbon.ribbon_widget import RibbonWidget
from ui.ribbon.tab_convert import ConvertTab
from ui.ribbon.tab_home_view import HomeTab
from ui.ribbon.tab_merge import MergeTab
from ui.ribbon.tab_split_organize import SplitOrganizeTab

MIN_WINDOW_WIDTH = 960
MIN_WINDOW_HEIGHT = 600
_WELCOME_PAGE = 0
_VIEWER_PAGE = 1


def _slot(name: str) -> QFrame:
    """Contenedor vacío con un diseño vertical; las tareas siguientes colocan su vista dentro."""
    frame = QFrame()
    frame.setObjectName(name)
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(0, 0, 0, 0)
    return frame


def _fill(slot: QFrame, widget: QWidget) -> None:
    layout = slot.layout()
    assert layout is not None
    while layout.count():
        item = layout.takeAt(0)
        old = item.widget() if item is not None else None
        if old is not None:
            old.setParent(None)
            old.deleteLater()
    layout.addWidget(widget)


class MainWindow(QMainWindow):
    """Muestra la bienvenida mientras no hay PDF abierto y el visor cuando lo hay.

    Las vistas concretas (bienvenida, visor, miniaturas, progreso y confirmación) se
    colocan con los métodos ``set_*_widget``; hasta entonces cada una es un contenedor vacío.
    """

    def __init__(self, zoom: ZoomConfig | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(strings_es.MainWindow.TITLE)
        self._document_path: Path | None = None
        self._operation_running = False

        self.home_tab = HomeTab(zoom)
        self.merge_tab = MergeTab()
        self.organize_tab = SplitOrganizeTab()
        self.convert_tab = ConvertTab()
        self.ribbon = RibbonWidget(self.home_tab, self.merge_tab, self.organize_tab, self.convert_tab)
        self.ribbon.setObjectName("ribbonTabs")
        ribbon_frame = QFrame()
        ribbon_frame.setObjectName("ribbon")
        QVBoxLayout(ribbon_frame).addWidget(self.ribbon)
        ribbon_layout = ribbon_frame.layout()
        assert ribbon_layout is not None
        ribbon_layout.setContentsMargins(0, 0, 0, 0)

        self.welcome_slot = _slot("welcomeSlot")
        self.viewer_slot = _slot("viewerSlot")
        self.thumbnails_slot = _slot("thumbnailsSlot")
        self.progress_slot = _slot("progressSlot")
        self.confirmation_slot = _slot("confirmationSlot")
        self.progress_slot.hide()
        self.confirmation_slot.hide()

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self.thumbnails_slot)
        splitter.addWidget(self.viewer_slot)
        splitter.setStretchFactor(1, 1)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.welcome_slot)
        self.stack.addWidget(splitter)

        content = QWidget()
        content.setObjectName("contentArea")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(ribbon_frame)
        layout.addWidget(self.stack, 1)
        layout.addWidget(self.progress_slot)
        layout.addWidget(self.confirmation_slot)
        self.setCentralWidget(content)

        # El ancho mínimo asegura que "Sugerencias" quepa a la derecha en cada pestaña.
        self.setMinimumSize(
            max(MIN_WINDOW_WIDTH, self.ribbon.minimumSizeHint().width()), MIN_WINDOW_HEIGHT
        )
        self.set_document_open(None)

    # -- estado -------------------------------------------------------------------------

    @property
    def document_path(self) -> Path | None:
        return self._document_path

    @property
    def has_document(self) -> bool:
        return self._document_path is not None

    @property
    def operation_running(self) -> bool:
        return self._operation_running

    def set_document_open(
        self, path: Path | None, total_pages: int = 0, current_page: int = 1
    ) -> None:
        """Cambia entre bienvenida y visor y habilita las herramientas que requieren un PDF."""
        self._document_path = path
        is_open = path is not None
        self.stack.setCurrentIndex(_VIEWER_PAGE if is_open else _WELCOME_PAGE)
        self.home_tab.set_document_open(is_open)
        self.organize_tab.set_document_open(is_open, total_pages)
        self.convert_tab.set_document_open(is_open)
        if path is not None:
            self.home_tab.set_page_state(current_page, total_pages)
            self.setWindowTitle(strings_es.MainWindow.DOCUMENT_TITLE.format(name=path.name))
        else:
            self.setWindowTitle(strings_es.MainWindow.TITLE)

    def set_operation_running(self, running: bool) -> None:
        """Bloquea las herramientas durante una operación; "Sugerencias" sigue disponible."""
        self._operation_running = running
        self.ribbon.set_tools_enabled(not running)

    # -- vistas intercambiables -----------------------------------------------------------

    def set_welcome_widget(self, widget: QWidget) -> None:
        _fill(self.welcome_slot, widget)

    def set_viewer_widget(self, widget: QWidget) -> None:
        _fill(self.viewer_slot, widget)

    def set_thumbnails_widget(self, widget: QWidget) -> None:
        _fill(self.thumbnails_slot, widget)

    def set_progress_widget(self, widget: QWidget) -> None:
        _fill(self.progress_slot, widget)

    def set_confirmation_widget(self, widget: QWidget) -> None:
        _fill(self.confirmation_slot, widget)

    def show_progress(self, visible: bool) -> None:
        self.progress_slot.setVisible(visible)

    def show_confirmation(self, visible: bool) -> None:
        self.confirmation_slot.setVisible(visible)
