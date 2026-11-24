"""Ventana principal: Ribbon, bienvenida o visor, miniaturas, progreso y confirmación."""
from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Protocol

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QCloseEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QMainWindow,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from application.messages_es import MessageCatalog
from application.ports.page_cache import PageCachePort
from application.ports.pdf_engine import PdfEnginePort, PdfInfo
from application.ports.system import ShellOpenerPort
from application.use_cases.common import ResultNotice
from domain.config import ZoomConfig
from domain.errors import FolioError, UnexpectedError
from ui import strings_es
from ui.dialogs.message_box import show_error
from ui.ribbon.ribbon_widget import RibbonWidget
from ui.ribbon.tab_convert import ConvertTab
from ui.ribbon.tab_home_view import HomeTab
from ui.ribbon.tab_merge import MergeTab
from ui.ribbon.tab_split_organize import SplitOrganizeTab
from ui.viewer.thumbnail_panel import ThumbnailPanel
from ui.viewer.viewer_widget import ViewerWidget
from ui.welcome.welcome_view import WelcomeView
from ui.widgets.confirmation_panel import ConfirmationPanel
from ui.widgets.progress_panel import ProgressPanel

PdfValidator = Callable[[Path], PdfInfo]
PdfPicker = Callable[[], Path | None]
MessageShower = Callable[[str], None]


class OperationActions(Protocol):
    """Acciones que el Ribbon dispara (las implementa ``OperationController``)."""

    def add_merge_files(self) -> None: ...
    def merge(self, files: Sequence[Path]) -> None: ...
    def split(self, range_text: str) -> None: ...
    def extract(self, range_text: str) -> None: ...
    def delete(self, range_text: str) -> None: ...
    def rotate(self, range_text: str, angle: int) -> None: ...
    def to_word(self) -> None: ...
    def make_searchable(self) -> None: ...
    def to_images(self) -> None: ...
    def from_images(self, preselected: Sequence[Path] = ()) -> None: ...
    def feedback(self) -> None: ...
    def shutdown(self) -> bool: ...

MIN_WINDOW_WIDTH = 960
MIN_WINDOW_HEIGHT = 600
_WELCOME_PAGE = 0
_VIEWER_PAGE = 1
_THUMBNAIL_PANEL_WIDTH = 170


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

    document_opened = Signal(object)  # Path
    word_options_requested = Signal(object)  # Path: abrir las opciones de conversión a Word
    images_dropped = Signal(list)  # list[Path]: imágenes soltadas en la bienvenida

    def __init__(
        self,
        zoom: ZoomConfig | None = None,
        parent: QWidget | None = None,
        *,
        validate_pdf: PdfValidator | None = None,
        pick_pdf: PdfPicker | None = None,
        show_message: MessageShower | None = None,
        catalog: MessageCatalog | None = None,
        pdf_engine: PdfEnginePort | None = None,
        page_cache: PageCachePort | None = None,
        render_buffer: int = 2,
        thumb_buffer: int = 5,
        shell_opener: ShellOpenerPort | None = None,
    ) -> None:
        """``validate_pdf``, ``pick_pdf`` y ``show_message`` se inyectan para poder probar sin
        diálogos reales; por defecto se usan el selector y el cuadro de mensaje de Qt.
        Con ``pdf_engine`` y ``page_cache`` se crean el visor y el panel de miniaturas."""
        super().__init__(parent)
        self.setWindowTitle(strings_es.MainWindow.TITLE)
        self._document_path: Path | None = None
        self._total_pages = 0
        self._actions: OperationActions | None = None
        self._operation_running = False
        self._validate_pdf = validate_pdf
        self._pick_pdf = pick_pdf if pick_pdf is not None else self._default_pick_pdf
        self._show_message = show_message if show_message is not None else self._default_message
        self._catalog = catalog if catalog is not None else MessageCatalog()

        self._zoom_cfg = zoom if zoom is not None else ZoomConfig()
        self.viewer: ViewerWidget | None = None
        self.thumbnails: ThumbnailPanel | None = None
        self.home_tab = HomeTab(self._zoom_cfg, self._catalog)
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
        self.progress_panel = ProgressPanel()
        _fill(self.progress_slot, self.progress_panel)
        self.confirmation_panel: ConfirmationPanel | None = None
        if shell_opener is not None:
            self.confirmation_panel = ConfirmationPanel(shell_opener, self._catalog)
            self.confirmation_panel.dismissed.connect(self.confirmation_slot.hide)
            _fill(self.confirmation_slot, self.confirmation_panel)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self.thumbnails_slot)
        splitter.addWidget(self.viewer_slot)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([_THUMBNAIL_PANEL_WIDTH, MIN_WINDOW_WIDTH - _THUMBNAIL_PANEL_WIDTH])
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
        self.welcome_view = WelcomeView()
        self.set_welcome_widget(self.welcome_view)
        self.welcome_view.pdfs_dropped.connect(self._on_pdfs_dropped)
        self.welcome_view.images_dropped.connect(self._on_images_dropped)
        self.welcome_view.unsupported_dropped.connect(self._on_unsupported_dropped)
        self.welcome_view.open_pdf_requested.connect(self.prompt_open_pdf)
        self.welcome_view.to_word_requested.connect(self._on_welcome_to_word)
        self.welcome_view.merge_requested.connect(self._on_welcome_merge)
        self.welcome_view.split_requested.connect(self._on_welcome_split)
        self.home_tab.open_requested.connect(self.prompt_open_pdf)
        if pdf_engine is not None and page_cache is not None:
            self._build_viewer(pdf_engine, page_cache, render_buffer, thumb_buffer)
        self._create_shortcuts()
        self.set_document_open(None)

    # -- visor y atajos -------------------------------------------------------------------

    def _build_viewer(
        self,
        engine: PdfEnginePort,
        cache: PageCachePort,
        render_buffer: int,
        thumb_buffer: int,
    ) -> None:
        viewer = ViewerWidget(engine, cache, self._zoom_cfg, render_buffer)
        thumbnails = ThumbnailPanel(engine, thumb_buffer)
        self.viewer = viewer
        self.thumbnails = thumbnails
        self.set_viewer_widget(viewer)
        self.set_thumbnails_widget(thumbnails)
        viewer.document_loaded.connect(self._on_document_loaded)
        viewer.document_failed.connect(self._on_viewer_failed)
        viewer.current_page_changed.connect(self._on_page_changed)
        viewer.zoom_changed.connect(self.home_tab.set_zoom)
        thumbnails.page_requested.connect(viewer.go_to_page)
        nav = self.home_tab.nav_bar
        nav.page_requested.connect(viewer.go_to_page)
        nav.previous_requested.connect(lambda: viewer.go_to_page(viewer.current_page - 1))
        nav.next_requested.connect(lambda: viewer.go_to_page(viewer.current_page + 1))
        zoom_bar = self.home_tab.zoom_bar
        zoom_bar.zoom_changed.connect(viewer.set_zoom)
        zoom_bar.zoom_in_requested.connect(viewer.zoom_in)
        zoom_bar.zoom_out_requested.connect(viewer.zoom_out)
        zoom_bar.fit_width_requested.connect(viewer.fit_width)

    def _create_shortcuts(self) -> None:
        """Atajos de la ventana (un botón de una pestaña oculta no los recibiría)."""
        self.shortcut_open = QShortcut(QKeySequence("Ctrl+O"), self)
        self.shortcut_open.activated.connect(self.prompt_open_pdf)
        self.shortcut_zoom_in = QShortcut(QKeySequence("Ctrl++"), self)
        self.shortcut_zoom_in.activated.connect(self._zoom_in_by_shortcut)
        self.shortcut_zoom_in_alt = QShortcut(QKeySequence("Ctrl+="), self)
        self.shortcut_zoom_in_alt.activated.connect(self._zoom_in_by_shortcut)
        self.shortcut_zoom_out = QShortcut(QKeySequence("Ctrl+-"), self)
        self.shortcut_zoom_out.activated.connect(self._zoom_out_by_shortcut)

    def _zoom_in_by_shortcut(self) -> None:
        if self.viewer is not None and self.viewer.has_document() and not self._operation_running:
            self.viewer.zoom_in()

    def _zoom_out_by_shortcut(self) -> None:
        if self.viewer is not None and self.viewer.has_document() and not self._operation_running:
            self.viewer.zoom_out()

    def _on_document_loaded(self, total: int, sizes: list[tuple[float, float]]) -> None:
        if self.thumbnails is not None and self._document_path is not None:
            self.thumbnails.set_document(self._document_path, sizes)
            self.thumbnails.set_current_page(1)
        self.home_tab.set_page_state(1, total)

    def _on_page_changed(self, page: int) -> None:
        if self.viewer is not None:
            self.home_tab.set_page_state(page, self.viewer.total_pages)
        if self.thumbnails is not None:
            self.thumbnails.set_current_page(page)

    def _on_viewer_failed(self, error: object) -> None:
        folio_error = error if isinstance(error, FolioError) else UnexpectedError()
        self._show_message(self._catalog.message_for(folio_error))
        self.set_document_open(None)

    def bind_operations(self, actions: OperationActions) -> None:
        """Conecta los botones del Ribbon con las acciones y el cierre con ``shutdown``."""
        self._actions = actions
        self.merge_tab.add_requested.connect(actions.add_merge_files)
        self.merge_tab.merge_requested.connect(actions.merge)
        organize = self.organize_tab
        organize.split_requested.connect(actions.split)
        organize.extract_requested.connect(actions.extract)
        organize.delete_requested.connect(actions.delete)
        organize.rotate_requested.connect(actions.rotate)
        convert = self.convert_tab
        convert.to_word_requested.connect(actions.to_word)
        convert.make_searchable_requested.connect(actions.make_searchable)
        convert.to_images_requested.connect(actions.to_images)
        convert.from_images_requested.connect(lambda: actions.from_images())
        self.word_options_requested.connect(lambda _path: actions.to_word())
        self.images_dropped.connect(actions.from_images)
        self.ribbon.feedback_requested.connect(actions.feedback)

    def closeEvent(self, event: QCloseEvent) -> None:
        # Con una operación activa: se cancela y se espera el plazo configurado; los
        # temporales los elimina el propio caso de uso al cancelarse.
        if self._actions is not None:
            self._actions.shutdown()
        if self.viewer is not None:
            self.viewer.shutdown()
        if self.thumbnails is not None:
            self.thumbnails.shutdown()
        super().closeEvent(event)

    # -- abrir documentos -----------------------------------------------------------------

    def open_pdf(self, path: Path) -> bool:
        """Valida y abre ``path``. Si falla muestra un Mensaje_Humano y no cambia de vista."""
        error = self._try_open(path)
        if error is not None:
            self._show_message(error)
            return False
        return True

    def prompt_open_pdf(self) -> bool:
        """Abre el selector filtrado a PDF. Cancelar no hace nada ni muestra mensajes."""
        path = self._pick_pdf()
        if path is None:
            return False
        return self.open_pdf(path)

    def _try_open(self, path: Path) -> str | None:
        """Devuelve el Mensaje_Humano del fallo, o ``None`` si el PDF se abrió."""
        try:
            if self._validate_pdf is None:
                raise UnexpectedError()
            info = self._validate_pdf(path)
        except FolioError as error:
            return self._catalog.message_for(error)
        except Exception:
            return self._catalog.message_for(UnexpectedError())
        self.set_document_open(path, info.page_count)
        if self.viewer is not None:
            self.viewer.open_document(path)
        self.document_opened.emit(path)
        return None

    def _on_pdfs_dropped(self, paths: list[Path]) -> None:
        """Abre el primer PDF válido soltado; si ninguno lo es, explica el fallo del primero."""
        first_error: str | None = None
        for path in paths:
            error = self._try_open(path)
            if error is None:
                return
            first_error = first_error or error
        if first_error is not None:
            self._show_message(first_error)

    def _on_unsupported_dropped(self, _paths: list[Path]) -> None:
        self._show_message(strings_es.Welcome.UNSUPPORTED_FILES)

    def _on_images_dropped(self, paths: list[Path]) -> None:
        self.ribbon.setCurrentWidget(self.convert_tab)
        self.images_dropped.emit(paths)

    def _on_welcome_to_word(self) -> None:
        path = self._pick_pdf()
        if path is not None and self.open_pdf(path):
            self.word_options_requested.emit(path)

    def _on_welcome_merge(self) -> None:
        self.ribbon.setCurrentWidget(self.merge_tab)

    def _on_welcome_split(self) -> None:
        path = self._pick_pdf()
        if path is not None and self.open_pdf(path):
            self.ribbon.setCurrentWidget(self.organize_tab)

    def _default_pick_pdf(self) -> Path | None:
        selected, _ = QFileDialog.getOpenFileName(
            self,
            strings_es.Viewer.OPEN_DIALOG_TITLE,
            "",
            strings_es.Viewer.OPEN_DIALOG_FILTER,
        )
        return Path(selected) if selected else None

    def _default_message(self, text: str) -> None:
        show_error(self, text)

    # -- estado -------------------------------------------------------------------------

    @property
    def document_path(self) -> Path | None:
        return self._document_path

    @property
    def total_pages(self) -> int:
        return self._total_pages

    def show_message(self, text: str) -> None:
        """Muestra un Mensaje_Humano con el mecanismo configurado (inyectable en pruebas)."""
        self._show_message(text)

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
        self._total_pages = total_pages if path is not None else 0
        is_open = path is not None
        self.stack.setCurrentIndex(_VIEWER_PAGE if is_open else _WELCOME_PAGE)
        self.home_tab.set_document_open(is_open)
        self.organize_tab.set_document_open(is_open, total_pages)
        self.convert_tab.set_document_open(is_open)
        if path is None:
            if self.viewer is not None:
                self.viewer.close_document()
            if self.thumbnails is not None:
                self.thumbnails.clear_document()
            self.setWindowTitle(strings_es.MainWindow.TITLE)
        else:
            self.home_tab.set_page_state(current_page, total_pages)
            self.setWindowTitle(strings_es.MainWindow.DOCUMENT_TITLE.format(name=path.name))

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

    def begin_progress(self, stage: str | None = None) -> None:
        """Muestra el panel de progreso de inmediato y oculta la confirmación anterior."""
        self.confirmation_slot.hide()
        self.progress_panel.start(stage)
        self.progress_slot.show()

    def end_progress(self) -> None:
        self.progress_panel.finish()
        self.progress_slot.hide()

    def show_result(
        self, outputs: Sequence[Path], notices: Sequence[ResultNotice] = ()
    ) -> None:
        """Muestra el panel de confirmación con la ruta del resultado."""
        if self.confirmation_panel is None:
            return
        self.confirmation_panel.show_result(outputs, notices)
        self.confirmation_slot.show()

    def show_progress(self, visible: bool) -> None:
        self.progress_slot.setVisible(visible)

    def show_confirmation(self, visible: bool) -> None:
        self.confirmation_slot.setVisible(visible)
