"""Ventana principal: Ribbon, bienvenida o visor, miniaturas, progreso y confirmación."""
from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from PySide6.QtCore import QByteArray, QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QCloseEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QMainWindow,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from application.cancellation import CancellationToken
from application.messages_es import MessageCatalog
from application.ports.page_cache import PageCachePort
from application.ports.pdf_engine import PdfEnginePort, PdfInfo
from application.ports.system import ShellOpenerPort
from application.use_cases.common import ResultNotice
from application.use_cases.find_moved_file import FindMovedFile
from application.use_cases.recent_files import RecentFiles
from application.use_cases.search_document import ReadDocumentToc, SearchDocument
from domain.config import ZoomConfig
from application.use_cases.common import range_errors_with_total
from domain.errors import (
    EncryptedMergeNotAllowedError,
    ErrorCode,
    FolioError,
    PasswordProtectedError,
    UnexpectedError,
)
from domain.security import Password
from domain.page_range import format_page_selection, parse_page_ranges
from domain.rotation import normalize_angle
from ui import strings_es
from ui.app_icon import load_app_icon
from ui.dialogs.about_dialog import AboutDialog, UrlOpener
from ui.dialogs.appearance_dialog import AppearanceDialog
from ui.dialogs.message_box import show_error
from ui.dialogs.password_dialogs import PdfPasswordDialog
from ui.dialogs.shortcuts_dialog import ShortcutsDialog
from ui.dialogs.missing_recent_dialog import (
    MissingChoice,
    MissingRecentDialog,
    MissingRecentOutcome,
)
from ui.printing.print_controller import PrintController
from ui.printing.print_dialog import PrintDialogRunner, PrinterCatalog
from ui.ribbon.ribbon_widget import RibbonWidget
from ui.ribbon.tab_convert import ConvertTab
from ui.ribbon.tab_home_view import HomeTab
from ui.ribbon.tab_merge import MergeTab
from ui.ribbon.tab_split_organize import SplitOrganizeTab
from ui.ribbon.tab_tools import ToolsTab
from ui.styles.theme_controller import ThemeController
from domain.toc import TocEntry
from ui.viewer.document_text_service import DocumentTextService
from ui.viewer.search_bar import SearchBar
from ui.viewer.search_controller import SearchController
from ui.viewer.side_panels import SidePanels
from ui.viewer.viewer_drop_area import ViewerDropArea
from ui.viewer.thumbnail_panel import ThumbnailPanel
from ui.viewer.viewer_widget import ViewerWidget
from ui.welcome.recent_thumbnails import RecentThumbnailLoader
from ui.welcome.welcome_view import WelcomeView
from ui.widgets.confirmation_panel import ConfirmationPanel
from ui.widgets.progress_panel import ProgressPanel

PdfValidator = Callable[[Path], PdfInfo]
PdfPicker = Callable[[], Path | None]
MessageShower = Callable[[str], None]
FolderPdfPicker = Callable[[Path | None, str], Path | None]
MissingRecentPrompt = Callable[[Path], MissingRecentOutcome]
PasswordPrompt = Callable[[Path, str], Password | None]
"""Pide la contraseña de un PDF protegido (ruta y, tras un fallo, el motivo); ``None`` = cancelar."""
PasswordChecker = Callable[[Path, Password], bool]
"""Comprueba la contraseña y, si sirve, la deja recordada solo en memoria (``True``)."""
PasswordForgetter = Callable[[Path | None], None]


@dataclass(frozen=True)
class _OpenResult:
    """Desenlace de abrir un PDF: abierto, fallo con su mensaje o cancelado por la persona
    (sin mensaje, por ejemplo al cerrar el diálogo de contraseña)."""

    opened: bool = False
    message: str | None = None

    @property
    def cancelled(self) -> bool:
        return not self.opened and self.message is None


class OperationActions(Protocol):
    """Acciones que el Ribbon dispara (las implementa ``OperationController``)."""

    def add_merge_files(self) -> None: ...
    def merge(self, files: Sequence[Path]) -> None: ...
    def choose_merge_pages(self, row: int) -> None: ...
    def split(self, range_text: str) -> None: ...
    def extract(self, range_text: str) -> None: ...
    def delete(self, range_text: str) -> None: ...
    def insert_pages(self) -> None: ...
    def rotate(self, range_text: str, angle: int) -> None: ...
    def to_word(self) -> None: ...
    def to_markdown(self) -> None: ...
    def from_markdown(self) -> None: ...
    def to_epub(self) -> None: ...
    def from_epub(self) -> None: ...
    def make_searchable(self) -> None: ...
    def compress(self) -> None: ...
    def protect(self) -> None: ...
    def unlock(self) -> None: ...
    def number_pages(self) -> None: ...
    def watermark(self) -> None: ...
    def to_images(self) -> None: ...
    def from_images(self, preselected: Sequence[Path] = ()) -> None: ...
    def feedback(self) -> None: ...
    def shutdown(self) -> bool: ...

MIN_WINDOW_WIDTH = 960
MAX_MIN_WINDOW_WIDTH = 1020
_RIBBON_SIDE_MARGIN = 4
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
    document_closed = Signal()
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
        app_version: str = "",
        open_url: UrlOpener | None = None,
        recent_files: RecentFiles | None = None,
        find_moved_file: FindMovedFile | None = None,
        pick_pdf_from: FolderPdfPicker | None = None,
        missing_recent_prompt: MissingRecentPrompt | None = None,
        print_dialog: PrintDialogRunner | None = None,
        printer_catalog: PrinterCatalog | None = None,
        authenticate_pdf: PasswordChecker | None = None,
        forget_password: PasswordForgetter | None = None,
        ask_password: PasswordPrompt | None = None,
        theme_controller: ThemeController | None = None,
    ) -> None:
        """``validate_pdf``, ``pick_pdf`` y ``show_message`` se inyectan para poder probar sin
        diálogos reales; por defecto se usan el selector y el cuadro de mensaje de Qt.
        Con ``pdf_engine`` y ``page_cache`` se crean el visor y el panel de miniaturas.
        Con ``recent_files`` se registra cada PDF abierto y se ofrece el historial.
        Con ``authenticate_pdf`` un PDF protegido pide su contraseña (``ask_password`` o el
        diálogo por defecto) en vez de fallar; la contraseña nunca se guarda en disco."""
        super().__init__(parent)
        self.setWindowTitle(strings_es.MainWindow.TITLE)
        self.setWindowIcon(load_app_icon())
        self._document_path: Path | None = None
        self._total_pages = 0
        self._actions: OperationActions | None = None
        self._rotation_preview: tuple[str, int] | None = None
        self._saving_rotation = False
        self._operation_running = False
        self._merge_dirty = False
        self._confirm_close: Callable[[str, str], bool] | None = None
        self._document_protected = False
        self._authenticate_pdf = authenticate_pdf
        self._forget_password = forget_password
        self._theme_controller = theme_controller
        self._ask_password = ask_password if ask_password is not None else self._default_ask_password
        self._validate_pdf = validate_pdf
        self._pick_pdf = pick_pdf if pick_pdf is not None else self._default_pick_pdf
        self._show_message = show_message if show_message is not None else self._default_message
        self._catalog = catalog if catalog is not None else MessageCatalog()
        self._app_version = app_version
        self._open_url: UrlOpener = open_url if open_url is not None else (lambda _url: False)
        self._recent_files = recent_files
        self._find_moved_file = find_moved_file
        self._pick_pdf_from = (
            pick_pdf_from if pick_pdf_from is not None else self._default_pick_pdf_from
        )
        self._missing_recent_prompt = (
            missing_recent_prompt
            if missing_recent_prompt is not None
            else self._default_missing_prompt
        )
        self._recent_thumbnails = (
            RecentThumbnailLoader(pdf_engine, self)
            if pdf_engine is not None and recent_files is not None
            else None
        )

        self._zoom_cfg = zoom if zoom is not None else ZoomConfig()
        self.viewer: ViewerWidget | None = None
        self.thumbnails: ThumbnailPanel | None = None
        self.viewer_drop_area: ViewerDropArea | None = None
        self.search_bar: SearchBar | None = None
        self.search_controller: SearchController | None = None
        self.text_service: DocumentTextService | None = None
        self.home_tab = HomeTab(self._zoom_cfg, self._catalog)
        self.merge_tab = MergeTab()
        self._merge_engine: PdfEnginePort | None = pdf_engine
        if pdf_engine is not None:
            self.merge_tab.set_encryption_check(self._pdf_is_encrypted)
        self.merge_tab.encrypted_rejected.connect(self._on_merge_encrypted_rejected)
        self.merge_tab.order_changed.connect(self._on_merge_queue_changed)
        self.merge_tab.pages_changed.connect(self._on_merge_queue_changed)
        self.organize_tab = SplitOrganizeTab()
        self.convert_tab = ConvertTab()
        self.tools_tab = ToolsTab()
        self.ribbon = RibbonWidget(
            self.home_tab, self.merge_tab, self.organize_tab, self.convert_tab, self.tools_tab
        )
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

        # Cabecera «Páginas», divisor libre y pestañas laterales para recuperar un panel oculto.
        self.side_panels = SidePanels(self.thumbnails_slot, self.viewer_slot, _THUMBNAIL_PANEL_WIDTH)
        self.splitter = self.side_panels.splitter
        self.splitter.setSizes([_THUMBNAIL_PANEL_WIDTH, MIN_WINDOW_WIDTH - _THUMBNAIL_PANEL_WIDTH])
        self.stack = QStackedWidget()
        self.stack.addWidget(self.welcome_slot)
        self.stack.addWidget(self.side_panels)

        content = QWidget()
        content.setObjectName("contentArea")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(ribbon_frame)
        layout.addWidget(self.stack, 1)
        layout.addWidget(self.progress_slot)
        layout.addWidget(self.confirmation_slot)
        self.setCentralWidget(content)

        # El ancho mínimo asegura que "Sugerencias" quepa a la derecha en cada pestaña y que
        # las etiquetas del Ribbon no se recorten, sin pasar de MAX_MIN_WINDOW_WIDTH.
        self.setMinimumSize(self._minimum_width(), MIN_WINDOW_HEIGHT)
        self.welcome_view = WelcomeView(thumbnails=self._recent_thumbnails)
        self.set_welcome_widget(self.welcome_view)
        self.welcome_view.pdfs_dropped.connect(self._on_pdfs_dropped)
        self.welcome_view.images_dropped.connect(self._on_images_dropped)
        self.welcome_view.unsupported_dropped.connect(self._on_unsupported_dropped)
        self.welcome_view.open_pdf_requested.connect(self.prompt_open_pdf)
        self.welcome_view.to_word_requested.connect(self._on_welcome_to_word)
        self.welcome_view.merge_requested.connect(self._on_welcome_merge)
        self.welcome_view.split_requested.connect(self._on_welcome_split)
        self.ribbon.open_requested.connect(self.prompt_open_pdf)
        self.welcome_view.recent_open_requested.connect(self.open_recent)
        self.welcome_view.clear_recent_requested.connect(self.clear_recent)
        self.home_tab.recent_open_requested.connect(self.open_recent)
        self.home_tab.clear_recent_requested.connect(self.clear_recent)
        self.home_tab.search_requested.connect(self.open_search)
        self.home_tab.print_requested.connect(self.print_document)
        self.side_panels.toc_panel.page_requested.connect(self._on_page_activated)
        self.ribbon.about_requested.connect(self.show_about)
        self.ribbon.shortcuts_requested.connect(self.show_shortcuts)
        self.ribbon.appearance_requested.connect(self.show_appearance)
        if pdf_engine is not None and page_cache is not None:
            self._build_viewer(pdf_engine, page_cache, render_buffer, thumb_buffer)
        self.print_controller = PrintController(
            self,
            pdf_engine,
            self._catalog,
            parent_widget=self,
            run_dialog=print_dialog,
            printer_catalog=printer_catalog,
        )
        self._create_shortcuts()
        self.set_document_open(None)
        self._refresh_recent()

    def show_about(self) -> None:
        """Abre "Acerca de" (disponible siempre, también durante una operación)."""
        dialog = AboutDialog(self._app_version, self._open_url, self)
        dialog.exec()
        dialog.deleteLater()

    def show_shortcuts(self) -> None:
        """Abre «Atajos de teclado» (siempre disponible, también durante una operación)."""
        dialog = ShortcutsDialog(self)
        dialog.exec()
        dialog.deleteLater()

    def show_appearance(self) -> None:
        """Abre «Apariencia» (siempre disponible). Sin controlador de tema no hace nada."""
        if self._theme_controller is None:
            return
        dialog = AppearanceDialog(self._theme_controller, self)
        dialog.exec()
        dialog.deleteLater()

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
        search_bar = SearchBar()
        text_service = DocumentTextService(SearchDocument(engine), ReadDocumentToc(engine), self)
        self.search_bar = search_bar
        self.text_service = text_service
        self.search_controller = SearchController(viewer, search_bar, text_service, self)
        text_service.toc_loaded.connect(self._on_toc_loaded)
        # Barra de búsqueda (oculta) encima del visor; también recibe los PDF que se sueltan.
        area = ViewerDropArea()
        self.viewer_drop_area = area
        area.pdfs_dropped.connect(self._on_viewer_pdfs_dropped)
        area_layout = QVBoxLayout(area)
        area_layout.setContentsMargins(0, 0, 0, 0)
        area_layout.setSpacing(0)
        area_layout.addWidget(search_bar)
        area_layout.addWidget(viewer, 1)
        self.set_viewer_widget(area)
        self.set_thumbnails_widget(thumbnails)
        viewer.document_loaded.connect(self._on_document_loaded)
        viewer.rotation_preview_changed.connect(self._on_viewer_preview_changed)
        self.home_tab.night_reading_toggled.connect(viewer.set_night_mode)
        viewer.night_mode_changed.connect(self.home_tab.set_night_reading_checked)
        viewer.night_mode_changed.connect(thumbnails.set_night_mode)
        organize = self.organize_tab
        organize.rotate_preview_requested.connect(self.preview_rotation)
        organize.discard_preview_requested.connect(self.discard_rotation_preview)
        organize.save_rotation_requested.connect(self._save_rotation)
        self.ribbon.currentChanged.connect(self._on_tab_changed)
        viewer.document_failed.connect(self._on_viewer_failed)
        viewer.current_page_changed.connect(self._on_page_changed)
        viewer.zoom_changed.connect(self.home_tab.set_zoom)
        thumbnails.page_requested.connect(viewer.go_to_page)
        thumbnails.page_activated.connect(self._on_page_activated)
        # Miniaturas -> campo (selection_edited) y campo escrito a mano -> miniaturas
        # (range_typed). Ambas señales solo salen por acción de la persona, así que no hay bucle.
        thumbnails.selection_edited.connect(self._on_thumbnail_selection)
        organize.range_typed.connect(self._on_range_typed)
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
        self.shortcut_open.activated.connect(self._open_by_shortcut)
        self.shortcut_print = QShortcut(QKeySequence("Ctrl+P"), self)
        self.shortcut_print.activated.connect(self._print_by_shortcut)
        self.shortcut_zoom_in = QShortcut(QKeySequence("Ctrl++"), self)
        self.shortcut_zoom_in.activated.connect(self._zoom_in_by_shortcut)
        self.shortcut_zoom_in_alt = QShortcut(QKeySequence("Ctrl+="), self)
        self.shortcut_zoom_in_alt.activated.connect(self._zoom_in_by_shortcut)
        self.shortcut_zoom_out = QShortcut(QKeySequence("Ctrl+-"), self)
        self.shortcut_zoom_out.activated.connect(self._zoom_out_by_shortcut)
        self.shortcut_night = QShortcut(QKeySequence("Ctrl+Shift+N"), self)
        self.shortcut_night.activated.connect(self._night_by_shortcut)
        self.shortcut_find = QShortcut(QKeySequence("Ctrl+F"), self)
        self.shortcut_find.activated.connect(self.open_search)
        self.shortcut_find_next = QShortcut(QKeySequence("F3"), self)
        self.shortcut_find_next.activated.connect(self._find_next_by_shortcut)
        self.shortcut_find_previous = QShortcut(QKeySequence("Shift+F3"), self)
        self.shortcut_find_previous.activated.connect(self._find_previous_by_shortcut)
        # Esc solo se registra mientras la barra está abierta: si no, no se le quita a nadie.
        self.shortcut_close_search = QShortcut(QKeySequence("Esc"), self)
        self.shortcut_close_search.setEnabled(False)
        if self.search_controller is not None:
            self.shortcut_close_search.activated.connect(self.search_controller.close_bar)
            self.search_controller.visibility_changed.connect(self.shortcut_close_search.setEnabled)

    def nativeEvent(
        self, eventType: QByteArray | bytes | bytearray | memoryview, message: int
    ) -> tuple[bool, int]:
        """Windows envía los cambios de tema y de acento directamente a la ventana principal:
        se pasan al observador del tema, sin consumirlos ni lanzar nunca."""
        try:
            controller = self._theme_controller
            watcher = controller.watcher if controller is not None else None
            if watcher is not None:
                watcher.handle_native_event(eventType, message)
        except Exception:  # noqa: BLE001 - un detalle estético nunca debe afectar a la ventana
            pass
        try:
            result = super().nativeEvent(eventType, message)
        except (TypeError, ValueError):  # el valor por defecto de Qt es «no manejado»
            return False, 0
        return result if isinstance(result, tuple) else (False, 0)

    def _night_by_shortcut(self) -> None:
        if self.viewer is not None and self.viewer.has_document():
            self.viewer.set_night_mode(not self.viewer.night_mode)

    def open_search(self) -> None:
        """Ctrl+F / «Buscar»: abre la barra de búsqueda si hay un PDF abierto en el visor."""
        if self.search_controller is not None and self.has_document:
            self.search_controller.open_bar()

    def _find_next_by_shortcut(self) -> None:
        controller = self.search_controller
        if controller is None or not self.has_document:
            return
        if controller.is_open:
            controller.next_match()
        else:
            controller.open_bar()

    def _find_previous_by_shortcut(self) -> None:
        controller = self.search_controller
        if controller is None or not self.has_document:
            return
        if controller.is_open:
            controller.previous_match()
        else:
            controller.open_bar()

    def _open_by_shortcut(self) -> None:
        """Ctrl+O respeta el bloqueo de operaciones, igual que el botón "Cambiar PDF"."""
        if not self._operation_running:
            self.prompt_open_pdf()

    def print_document(self) -> bool:
        """Ctrl+P / «Imprimir»: abre el diálogo del sistema si hay un PDF y ninguna operación activa."""
        if not self.has_document or self._operation_running:
            return False
        return self.print_controller.start()

    def _print_by_shortcut(self) -> None:
        self.print_document()

    def _refresh_print_shortcut(self) -> None:
        self.shortcut_print.setEnabled(self.has_document and not self._operation_running)

    def _zoom_in_by_shortcut(self) -> None:
        if self.viewer is not None and self.viewer.has_document() and not self._operation_running:
            self.viewer.zoom_in()

    def _zoom_out_by_shortcut(self) -> None:
        if self.viewer is not None and self.viewer.has_document() and not self._operation_running:
            self.viewer.zoom_out()

    def _on_toc_loaded(self, _token: int, entries: object) -> None:
        if isinstance(entries, tuple):
            toc = [entry for entry in entries if isinstance(entry, TocEntry)]
            self.side_panels.toc_panel.set_entries(toc)
            if self.viewer is not None and self.viewer.has_document():
                self.side_panels.toc_panel.highlight_page(self.viewer.current_page)

    def _on_document_loaded(self, total: int, sizes: list[tuple[float, float]]) -> None:
        if self.text_service is not None and self._document_path is not None:
            self.text_service.load_toc(self._document_path)
        if self.thumbnails is not None and self._document_path is not None:
            self.thumbnails.set_document(self._document_path, sizes)
            self.thumbnails.set_current_page(1)
        self.home_tab.set_page_state(1, total)

    def _on_page_activated(self, page: int) -> None:
        """Doble clic en una miniatura: si el documento estaba oculto, vuelve a mostrarlo."""
        if not self.splitter.document_visible():
            self.splitter.restore()
        if self.viewer is not None:
            self.viewer.go_to_page(page)

    def selected_thumbnail_pages(self) -> list[int]:
        """Páginas (base 0) marcadas en el panel de miniaturas del visor."""
        return self.thumbnails.selected_rows() if self.thumbnails is not None else []

    def _on_thumbnail_selection(self, rows: list[int]) -> None:
        """Escribe en «Páginas:» la selección de miniaturas, en forma compacta ("1-3, 5-6")."""
        if self._total_pages <= 0:
            return
        valid = [row for row in rows if 0 <= row < self._total_pages]
        self.organize_tab.set_range_text(format_page_selection(valid, self._total_pages))

    def _on_range_typed(self, text: str) -> None:
        """Refleja en las miniaturas lo escrito a mano; un texto aún incompleto no las toca."""
        if self.thumbnails is None or self._total_pages <= 0:
            return
        if not text.strip():
            self.thumbnails.set_selected_pages([])
            return
        try:
            rows = parse_page_ranges(text, self._total_pages)
        except FolioError:
            return
        self.thumbnails.set_selected_pages(rows)

    def _on_page_changed(self, page: int) -> None:
        if self.viewer is not None:
            self.home_tab.set_page_state(page, self.viewer.total_pages)
        if self.thumbnails is not None:
            self.thumbnails.set_current_page(page)
        # Solo resalta la entrada del índice: no navega, así que no hay bucle con page_requested.
        self.side_panels.toc_panel.highlight_page(page)

    def _on_viewer_failed(self, error: object) -> None:
        folio_error = error if isinstance(error, FolioError) else UnexpectedError()
        self._show_message(self._catalog.message_for(folio_error))
        self.set_document_open(None)

    # -- vista previa del giro ------------------------------------------------------------

    @property
    def rotation_preview_state(self) -> tuple[str, int] | None:
        """Rango (vacío = todas) y ángulo efectivo de la vista previa activa, o ``None``."""
        return self._rotation_preview

    def preview_rotation(self, range_text: str, angle: int) -> bool:
        """"Girar páginas": gira en pantalla, sin tocar el archivo. Devuelve si quedó activa.

        Rango vacío = todas las páginas. Sobre las mismas páginas, el ángulo se acumula módulo
        360 (al volver a 0° se quita la vista previa); con otras páginas, se reemplaza.
        """
        viewer = self.viewer
        if viewer is None or not viewer.has_document():
            return False
        total = viewer.total_pages
        try:
            step = normalize_angle(angle)
            with range_errors_with_total(total):
                pages = parse_page_ranges(range_text, total) if range_text else list(range(total))
        except FolioError as error:
            self._show_message(self._catalog.message_for(error))
            return self._rotation_preview is not None
        current = viewer.rotation_preview
        same_pages = bool(current) and set(current) == set(pages)
        effective = (next(iter(current.values())) + step) % 360 if same_pages else step
        if effective == 0:
            self.discard_rotation_preview()
            return False
        self._rotation_preview = (range_text, effective)
        viewer.set_rotation_preview(pages, effective)
        return True

    def discard_rotation_preview(self) -> None:
        """Vuelve a mostrar el documento tal como está en disco."""
        self._rotation_preview = None
        self._saving_rotation = False
        if self.viewer is not None:
            self.viewer.clear_rotation_preview()
        self.organize_tab.set_preview_active(False)

    def _on_viewer_preview_changed(self, active: bool) -> None:
        if not active:
            self._rotation_preview = None
        self.organize_tab.set_preview_active(active)

    def _on_tab_changed(self, _index: int) -> None:
        if self.ribbon.currentWidget() is not self.organize_tab and self._rotation_preview:
            self.discard_rotation_preview()

    def _pdf_is_encrypted(self, path: Path) -> bool:
        """Si el PDF está cifrado de cualquier forma (contraseña de apertura o solo permisos)."""
        engine = self._merge_engine
        if engine is None:
            return False
        try:
            info = engine.inspect(path)
        except PasswordProtectedError:
            return True
        return bool(info.is_encrypted or info.uses_encryption or info.needs_password)

    def _on_merge_encrypted_rejected(self, names: list[str]) -> None:
        """Aviso inmediato: Unir no acepta PDFs protegidos (hay que quitar la contraseña antes)."""
        if len(names) == 1:
            text = self._catalog.message_for(EncryptedMergeNotAllowedError(names[0]))
        else:
            listed = "\n".join(f"• {name}" for name in names)
            text = strings_es.MergeEncrypted.MANY.format(names=listed)
        self._show_message(text)

    def _save_rotation(self) -> None:
        """"Guardar giro": guarda el rango y el ángulo efectivo de la vista previa."""
        state = self._rotation_preview
        if state is None or self._actions is None:
            return
        range_text, angle = state
        self._saving_rotation = True
        self._actions.rotate(range_text, angle)
        if not self._operation_running:  # se canceló al elegir el destino o no se lanzó
            self._saving_rotation = False
    def bind_operations(self, actions: OperationActions) -> None:
        """Conecta los botones del Ribbon con las acciones y el cierre con ``shutdown``."""
        self._actions = actions
        self.merge_tab.add_requested.connect(actions.add_merge_files)
        self.merge_tab.merge_requested.connect(actions.merge)
        # Se resuelve al pulsar (no al conectar), como en las demás acciones opcionales.
        self.merge_tab.pages_requested.connect(lambda row: actions.choose_merge_pages(row))
        organize = self.organize_tab
        organize.split_requested.connect(actions.split)
        organize.extract_requested.connect(actions.extract)
        organize.delete_requested.connect(actions.delete)
        # Se resuelve al pulsar (no al conectar), como número de página y marca de agua.
        organize.insert_requested.connect(lambda: actions.insert_pages())
        convert = self.convert_tab
        convert.to_word_requested.connect(actions.to_word)
        convert.to_markdown_requested.connect(actions.to_markdown)
        # Se resuelve al pulsar (no al conectar), como «Imágenes a PDF».
        convert.from_markdown_requested.connect(lambda: actions.from_markdown())
        convert.to_epub_requested.connect(lambda: actions.to_epub())
        convert.from_epub_requested.connect(lambda: actions.from_epub())
        convert.make_searchable_requested.connect(actions.make_searchable)
        convert.to_images_requested.connect(actions.to_images)
        convert.from_images_requested.connect(lambda: actions.from_images())
        self.tools_tab.compress_requested.connect(actions.compress)
        self.tools_tab.protect_requested.connect(actions.protect)
        self.tools_tab.unlock_requested.connect(actions.unlock)
        # Se resuelven al pulsar (no al conectar): así sirven acciones que aún no las definen.
        self.tools_tab.number_pages_requested.connect(lambda: actions.number_pages())
        self.tools_tab.watermark_requested.connect(lambda: actions.watermark())
        self.word_options_requested.connect(lambda _path: actions.to_word())
        self.images_dropped.connect(actions.from_images)
        self.ribbon.feedback_requested.connect(actions.feedback)

    # -- aviso al cerrar con trabajo pendiente ----------------------------------------------

    def set_close_confirmer(self, confirmer: Callable[[str, str], bool] | None) -> None:
        """``confirmer(título, mensaje)`` decide si se cierra pese al trabajo pendiente. Sin él
        (pruebas) la ventana se cierra sin preguntar."""
        self._confirm_close = confirmer

    def _on_merge_queue_changed(self) -> None:
        self._merge_dirty = bool(self.merge_tab.files())

    def mark_merge_saved(self) -> None:
        """La cola de «Unir» ya se unió: cerrar no debe avisar hasta que vuelva a cambiar."""
        self._merge_dirty = False

    def pending_work_reasons(self) -> list[str]:
        """Motivos, en orden, por los que cerrar ahora perdería trabajo."""
        text = strings_es.CloseWarning
        reasons: list[str] = []
        if self._operation_running:
            reasons.append(text.REASON_OPERATION)
        if self._rotation_preview is not None:
            reasons.append(text.REASON_ROTATION)
        if self._merge_dirty and self.merge_tab.files():
            reasons.append(text.REASON_MERGE)
        return reasons

    @staticmethod
    def close_warning_message(reasons: Sequence[str]) -> str:
        text = strings_es.CloseWarning
        if len(reasons) == 1:
            return text.BODY_SINGLE.format(reason=reasons[0])
        bullets = "\n".join(text.BULLET.format(reason=reason) for reason in reasons)
        return text.BODY_MULTIPLE.format(reasons=bullets)

    def closeEvent(self, event: QCloseEvent) -> None:
        # Antes de soltar nada: con trabajo pendiente se pregunta y se puede seguir trabajando
        # (la operación en curso no se toca).
        reasons = self.pending_work_reasons()
        if reasons and self._confirm_close is not None:
            if not self._confirm_close(
                strings_es.CloseWarning.TITLE, self.close_warning_message(reasons)
            ):
                event.ignore()
                return
        # Con una operación activa: se cancela y se espera el plazo configurado; los
        # temporales los elimina el propio caso de uso al cancelarse.
        self.print_controller.shutdown()
        if self._actions is not None:
            self._actions.shutdown()
        self._forget_document_password(None)  # ninguna contraseña sobrevive a la aplicación
        if self.text_service is not None:
            self.text_service.shutdown()
        if self.viewer is not None:
            self.viewer.shutdown()
        if self.thumbnails is not None:
            self.thumbnails.shutdown()
        if self._recent_thumbnails is not None:
            self._recent_thumbnails.shutdown()
        super().closeEvent(event)

    def event(self, event: QEvent) -> bool:
        handled = super().event(event)
        if event.type() in (QEvent.Type.Polish, QEvent.Type.StyleChange, QEvent.Type.FontChange):
            # Con el QSS ya aplicado las etiquetas miden lo real: se recalcula el mínimo.
            self.setMinimumWidth(self._minimum_width())
        return handled

    def _minimum_width(self) -> int:
        tabs = (self.home_tab, self.merge_tab, self.organize_tab, self.convert_tab, self.tools_tab)
        for tab in tabs:
            tab.ensurePolished()  # también los hijos ocultos (p. ej. el aviso de vista previa)
            layout = tab.layout()
            if layout is not None:
                layout.invalidate()
        natural = max(tab.minimumSizeHint().width() for tab in tabs) + _RIBBON_SIDE_MARGIN
        wanted = max(MIN_WINDOW_WIDTH, natural, self.ribbon.minimumSizeHint().width())
        return min(MAX_MIN_WINDOW_WIDTH, wanted)

    # -- abrir documentos -----------------------------------------------------------------

    def open_pdf(self, path: Path) -> bool:
        """Valida y abre ``path``. Si falla muestra un Mensaje_Humano y no cambia de vista."""
        result = self._try_open(path)
        if result.message is not None:
            self._show_message(result.message)
        return result.opened

    def prompt_open_pdf(self) -> bool:
        """Abre el selector filtrado a PDF. Cancelar no hace nada ni muestra mensajes."""
        path = self._pick_pdf()
        if path is None:
            return False
        return self.open_pdf(path)

    def _validate_for_open(self, path: Path) -> PdfInfo | _OpenResult:
        """Valida ``path``. Si está protegido pide la contraseña, las veces que haga falta,
        hasta que sirva o la persona cancele; mientras tanto el documento actual no cambia."""
        failed = False
        remembered = False  # ya se aceptó una contraseña para este archivo
        while True:
            try:
                if self._validate_pdf is None:
                    raise UnexpectedError()
                return self._validate_pdf(path)
            except FolioError as error:
                if error.code is not ErrorCode.PASSWORD_PROTECTED or self._authenticate_pdf is None:
                    return self._failed_open(path, self._catalog.message_for(error), remembered)
            except Exception:
                return self._failed_open(
                    path, self._catalog.message_for(UnexpectedError()), remembered
                )
            hint = self._catalog.message(ErrorCode.PASSWORD_WRONG) if failed else ""
            password = self._ask_password(path, hint)
            if password is None:
                return self._failed_open(path, None, remembered)  # canceló: sin mensaje
            try:
                failed = not self._authenticate_pdf(path, password)
            except FolioError as error:
                return self._failed_open(path, self._catalog.message_for(error), remembered)
            except Exception:
                return self._failed_open(
                    path, self._catalog.message_for(UnexpectedError()), remembered
                )
            remembered = remembered or not failed

    def _failed_open(self, path: Path, message: str | None, remembered: bool) -> _OpenResult:
        """Un archivo que no llegó a abrirse no deja su contraseña recordada."""
        if remembered:
            self._forget_document_password(path)
        return _OpenResult(message=message)

    def _default_ask_password(self, path: Path, hint: str) -> Password | None:
        dialog = PdfPasswordDialog(path.name, self, hint)
        try:
            return dialog.password() if dialog.exec() else None
        finally:
            dialog.deleteLater()

    def _forget_document_password(self, path: Path | None) -> None:
        if self._forget_password is not None:
            self._forget_password(path)

    def _try_open(self, path: Path) -> _OpenResult:
        validated = self._validate_for_open(path)
        if isinstance(validated, _OpenResult):
            return validated
        info = validated
        self.set_document_open(path, info.page_count)
        self._document_protected = info.is_encrypted
        if self.viewer is not None:
            self.viewer.open_document(path)
        if self._recent_files is not None:
            self._recent_files.record_opened(path)
            self._refresh_recent()
        self.document_opened.emit(path)
        return _OpenResult(opened=True)

    # -- archivos recientes ---------------------------------------------------------------

    def recent_paths(self) -> tuple[Path, ...]:
        return self._recent_files.list_recent() if self._recent_files is not None else ()

    def open_recent(self, path: Path) -> bool:
        """Abre un archivo reciente. Si ya no existe avisa y lo quita del historial."""
        if self._operation_running or self._recent_files is None:
            return False
        if not self._recent_files.is_available(path):
            return self._recover_missing_recent(path)
        return self.open_pdf(path)

    def _recover_missing_recent(self, path: Path) -> bool:
        """Archivo reciente movido o borrado: la persona decide (buscar, ubicar o quitar)."""
        recent = self._recent_files
        if recent is None:
            return False
        outcome = self._missing_recent_prompt(path)
        if outcome.choice is MissingChoice.REMOVE:
            recent.remove(path)
            self._refresh_recent()
            return False
        if outcome.choice is MissingChoice.OPEN_FOUND and outcome.path is not None:
            return self._open_relocated(path, outcome.path)
        if outcome.choice is MissingChoice.LOCATE:
            chosen = outcome.path or self._pick_relocated(path)
            if chosen is not None:
                return self._open_relocated(path, chosen)
        return False  # Cancelar o cerrar la ventana: no cambia nada

    def _pick_relocated(self, missing: Path) -> Path | None:
        """Selector de PDF que parte de la carpeta contenedora más cercana que exista."""
        folder = (
            self._recent_files.nearest_existing_folder(missing)
            if self._recent_files is not None
            else None
        )
        title = strings_es.MissingRecent.LOCATE_DIALOG_TITLE.format(name=missing.name)
        return self._pick_pdf_from(folder, title)

    def _open_relocated(self, old: Path, new: Path) -> bool:
        """Abre ``new`` y, si abrió bien, reemplaza ``old`` por ``new`` en el historial."""
        if not self.open_pdf(new):
            return False
        if self._recent_files is not None:
            self._recent_files.replace(old, new)
            self._refresh_recent()
        return True

    def _default_missing_prompt(self, path: Path) -> MissingRecentOutcome:
        finder = self._find_moved_file

        def search(token: CancellationToken) -> Sequence[Path]:
            return finder.execute(path, token) if finder is not None else ()

        dialog = MissingRecentDialog(path, search, self, locate=lambda: self._pick_relocated(path))
        dialog.exec()
        outcome = dialog.outcome
        dialog.deleteLater()
        return outcome

    def _default_pick_pdf_from(self, folder: Path | None, title: str) -> Path | None:
        selected, _ = QFileDialog.getOpenFileName(
            self,
            title,
            str(folder) if folder is not None else "",
            strings_es.Viewer.OPEN_DIALOG_FILTER,
        )
        return Path(selected) if selected else None

    def clear_recent(self) -> None:
        if self._recent_files is not None:
            self._recent_files.clear()
        self._refresh_recent()

    def _refresh_recent(self) -> None:
        paths = self.recent_paths()
        self.welcome_view.set_recent_files(paths)
        self.home_tab.set_recent_files(paths)

    def _on_pdfs_dropped(self, paths: list[Path]) -> None:
        """Abre el primer PDF válido soltado; si ninguno lo es, explica el fallo del primero."""
        first_error: str | None = None
        for path in paths:
            result = self._try_open(path)
            if result.opened or result.cancelled:
                return
            first_error = first_error or result.message
        if first_error is not None:
            self._show_message(first_error)

    def _on_viewer_pdfs_dropped(self, paths: list[Path]) -> None:
        """PDF soltado sobre el visor abierto: lo reemplaza, salvo con una operación en curso."""
        if self._operation_running or not self.has_document:
            return
        self._on_pdfs_dropped(paths)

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

    @property
    def current_page(self) -> int:
        """Página visible en el visor (base 1); 1 si aún no hay visor."""
        return self.viewer.current_page if self.viewer is not None else 1

    def show_message(self, text: str) -> None:
        """Muestra un Mensaje_Humano con el mecanismo configurado (inyectable en pruebas)."""
        self._show_message(text)

    @property
    def has_document(self) -> bool:
        return self._document_path is not None

    @property
    def document_protected(self) -> bool:
        """El PDF abierto tenía contraseña (ya se abrió con ella en esta sesión)."""
        return self._document_path is not None and self._document_protected

    @property
    def operation_running(self) -> bool:
        return self._operation_running

    def set_document_open(
        self, path: Path | None, total_pages: int = 0, current_page: int = 1
    ) -> None:
        """Cambia entre bienvenida y visor y habilita las herramientas que requieren un PDF."""
        previous_path = self._document_path
        if path != self._document_path:
            # Otro documento: el rango (y con él la vista previa del giro) empieza vacío.
            self.organize_tab.range_edit.clear()
            self._document_protected = False
            if previous_path is not None:
                self._forget_document_password(previous_path)  # su contraseña no se conserva
        self._document_path = path
        self._total_pages = total_pages if path is not None else 0
        is_open = path is not None
        # Otro PDF (o ninguno): sin búsqueda ni resaltados y el panel vuelve a «Páginas».
        if self.search_controller is not None:
            self.search_controller.set_document(path)
        self.side_panels.toc_panel.clear()
        self.side_panels.show_pages_view()
        self.stack.setCurrentIndex(_VIEWER_PAGE if is_open else _WELCOME_PAGE)
        self.ribbon.set_document_open(is_open)
        self._refresh_print_shortcut()
        self.home_tab.set_document_open(is_open)
        self.organize_tab.set_document_open(is_open, total_pages)
        self.convert_tab.set_document_open(is_open)
        self.tools_tab.set_document_open(is_open)
        if path is None:
            self.document_closed.emit()
            if self.viewer is not None:
                self.viewer.close_document()
            if self.thumbnails is not None:
                self.thumbnails.clear_document()
            self.setWindowTitle(strings_es.MainWindow.TITLE)
        else:
            self.home_tab.set_page_state(current_page, total_pages)
            if path != previous_path:
                self.side_panels.reset()  # cada PDF abierto empieza con ambos paneles visibles
            self.setWindowTitle(strings_es.MainWindow.DOCUMENT_TITLE.format(name=path.name))

    def set_operation_running(self, running: bool) -> None:
        """Bloquea las herramientas durante una operación; "Sugerencias" sigue disponible."""
        self._operation_running = running
        self._refresh_print_shortcut()
        self.ribbon.set_tools_enabled(not running)
        if self.viewer_drop_area is not None:
            self.viewer_drop_area.set_drops_enabled(not running)
        if self.viewer is not None:
            self.viewer.set_zoom_locked(running)
        if not running and self._saving_rotation:
            # Si no llega el resultado (error, cancelación) la vista previa se conserva. Se
            # comprueba después, porque un reintento (por ejemplo "Reemplazar") relanza ya.
            QTimer.singleShot(0, self._end_rotation_save)

    def _end_rotation_save(self) -> None:
        if not self._operation_running:
            self._saving_rotation = False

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
        self,
        outputs: Sequence[Path],
        notices: Sequence[ResultNotice] = (),
        summary: str | None = None,
    ) -> None:
        """Muestra el panel de confirmación con la ruta del resultado y, si se da, un resumen."""
        if self._saving_rotation:
            # El giro ya está en un PDF nuevo: en pantalla vuelve el documento tal como está.
            self.discard_rotation_preview()
        if self.confirmation_panel is None:
            return
        self.confirmation_panel.show_result(outputs, notices, summary)
        self.confirmation_slot.show()

    def show_progress(self, visible: bool) -> None:
        self.progress_slot.setVisible(visible)

    def show_confirmation(self, visible: bool) -> None:
        self.confirmation_slot.setVisible(visible)
