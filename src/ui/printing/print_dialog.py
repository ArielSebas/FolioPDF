"""Diálogo «Imprimir» de FolioPDF: opciones a la izquierda y vista previa real a la derecha.

El diálogo nativo de Windows (``QPrintDialog``) no ofrece vista previa para aplicaciones Qt,
así que FolioPDF muestra el suyo y deja el nativo como «Más opciones de impresora…» para lo que
solo conoce el controlador (bandeja, doble cara, calidad).

La vista previa renderiza a ~120 DPI solo las páginas de la hoja visible y guarda las últimas en
una caché acotada: cambiar impresora, orientación, color o escala no vuelve a renderizar.
"""
from __future__ import annotations

import itertools
import logging
import math
import threading
from collections import OrderedDict
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from PySide6.QtCore import QEvent, QLocale, QObject, QRectF, QRunnable, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QCloseEvent, QImage, QPageLayout, QPageSize
from PySide6.QtPrintSupport import QPrintDialog, QPrinter, QPrinterInfo
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from application.messages_es import MessageCatalog
from application.ports.pdf_engine import PdfDocumentHandle, PdfEnginePort
from domain.errors import FolioError
from domain.printing import (
    MAX_COPIES,
    MIN_COPIES,
    PREVIEW_DPI,
    PagesPerSheet,
    PrintColor,
    PrintDuplex,
    PrintOrientation,
    PrintPageSubset,
    PrintScale,
    PrintScope,
    PrintSettings,
    displayed_size_pt,
    group_pages_into_sheets,
    resolve_print_pages,
    safe_print_dpi,
    sheet_is_landscape_for_nup,
    zoom_key_for_dpi,
)
from ui import strings_es
from ui.app_icon import load_app_icon
from ui.printing.page_image import page_image
from ui.printing import win_printers
from ui.printing.win_printers import PrinterNotice
from ui.printing.print_preview import PreviewPage, PrintPreview, SheetGeometry

_LOGGER = logging.getLogger("foliopdf.ui.print")
_OPTIONS_WIDTH = 300
_OPTIONS_SCROLL_WIDTH = 320  # el contenido más una barra de desplazamiento si aparece
_PREVIEW_CACHE_PAGES = 18
_ALL_DUPLEX = (PrintDuplex.NONE, PrintDuplex.LONG_EDGE, PrintDuplex.SHORT_EDGE)
_DUPLEX_FROM_QT = {
    QPrinter.DuplexMode.DuplexNone: PrintDuplex.NONE,
    QPrinter.DuplexMode.DuplexLongSide: PrintDuplex.LONG_EDGE,
    QPrinter.DuplexMode.DuplexShortSide: PrintDuplex.SHORT_EDGE,
}
_DUPLEX_TO_QT = {value: key for key, value in _DUPLEX_FROM_QT.items()}
_CUSTOM_DEBOUNCE_MS = 250
_STATUS_REFRESH_MS = 2500  # cada cuánto se relee el estado de las impresoras (consulta ligera)


def _portrait_size(width: float, height: float) -> tuple[float, float] | None:
    """Tamaño de hoja en vertical ``(ancho, alto)`` o ``None`` si el controlador no lo informa."""
    if not (math.isfinite(width) and math.isfinite(height)) or min(width, height) <= 0:
        return None
    return (min(width, height), max(width, height))


class PrinterCatalog(Protocol):
    """Impresoras que se ofrecen (inyectable: las pruebas no dependen de la máquina).

    Un catálogo puede ofrecer además, y el diálogo lo busca por nombre, lo siguiente:

    - ``supported_duplex(name)``: modos de doble cara que declara la impresora.
    - ``default_sheet(name)``: hoja predeterminada ``(ancho, alto)`` en puntos y en vertical,
      para la vista previa sin crear el ``QPrinter``.
    - ``async_queries = True``: consultar impresoras puede tardar (una de red apagada); el
      diálogo las hace en segundo plano en lugar de bloquear la interfaz.

    ``create`` instancia un ``QPrinter``: solo debe llamarse desde el hilo principal.
    """

    def names(self) -> list[str]: ...

    def default_name(self) -> str | None: ...

    def create(self, name: str) -> QPrinter: ...


class SystemPrinterCatalog:
    """Impresoras instaladas en el sistema, con la predeterminada preseleccionada."""

    async_queries = True
    """Listar o consultar una impresora de red lenta puede tardar mucho: va fuera del hilo de la
    interfaz. Ninguna de estas consultas crea un ``QPrinter``."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        # Windows: nombre -> (puerto, hoja en puntos) de la última lectura de ``names()``.
        self._known: dict[
            str, tuple[str, tuple[float, float] | None, PrinterNotice | None]
        ] = {}
        # Solo respuestas definitivas: un fallo puntual no queda guardado.
        self._duplex_cache: dict[str, tuple[PrintDuplex, ...]] = {}

    def names(self) -> list[str]:
        if win_printers.is_supported():
            records = win_printers.list_printers()
            with self._lock:
                self._known = {
                    record.name: (record.port, record.sheet_pt, record.notice)
                    for record in records
                }
            return [record.name for record in records]
        return [info.printerName() for info in QPrinterInfo.availablePrinters()]

    def default_name(self) -> str | None:
        if win_printers.is_supported():
            return win_printers.default_printer_name()
        return QPrinterInfo.defaultPrinterName() or None

    def create(self, name: str) -> QPrinter:
        return QPrinter(QPrinterInfo.printerInfo(name), QPrinter.PrinterMode.HighResolution)

    def supported_duplex(self, name: str) -> tuple[PrintDuplex, ...]:
        """Modos de doble cara que declara la impresora; ``NONE`` siempre está. Nunca falla."""
        if win_printers.is_supported():
            return self._windows_duplex(name)
        found = {PrintDuplex.NONE}
        try:
            for mode in QPrinterInfo.printerInfo(name).supportedDuplexModes():
                mapped = _DUPLEX_FROM_QT.get(mode)
                if mapped is not None:
                    found.add(mapped)
        except Exception as error:
            _LOGGER.warning("No se pudo consultar la doble cara (%s)", type(error).__name__)
        return tuple(mode for mode in _ALL_DUPLEX if mode in found)

    def _windows_duplex(self, name: str) -> tuple[PrintDuplex, ...]:
        with self._lock:
            cached = self._duplex_cache.get(name)
            known = self._known.get(name)
        if cached is not None:
            return cached
        if known is None:
            return (PrintDuplex.NONE,)
        supported = win_printers.supports_duplex(name, known[0])  # sin el lock: puede tardar
        if supported is None:
            return (PrintDuplex.NONE,)
        modes = _ALL_DUPLEX if supported else (PrintDuplex.NONE,)
        with self._lock:
            self._duplex_cache[name] = modes
        return modes

    def refresh_statuses(self) -> None:
        """Releer los estados con ``EnumPrintersW`` (ligero; va en un hilo de trabajo). Solo
        actualiza el mapa de impresoras: no toca la caché de doble cara. Nunca falla."""
        if not win_printers.is_supported():
            return
        try:
            records = win_printers.list_printers()
            with self._lock:
                # Se actualiza (no se reemplaza): un fallo puntual no borra lo ya conocido.
                self._known.update(
                    {record.name: (record.port, record.sheet_pt, record.notice) for record in records}
                )
        except Exception as error:
            _LOGGER.warning("No se pudo actualizar el estado (%s)", type(error).__name__)

    def printer_status(self, name: str) -> PrinterNotice | None:
        """Aviso de estado que Windows declaró al listar (sin consultar al controlador)."""
        if not win_printers.is_supported():
            return None
        with self._lock:
            known = self._known.get(name)
        return known[2] if known is not None else None

    def default_sheet(self, name: str) -> tuple[float, float] | None:
        """Hoja predeterminada de la impresora en puntos (vertical), o ``None`` si no informa."""
        if win_printers.is_supported():
            with self._lock:
                known = self._known.get(name)
            return known[1] if known is not None else None
        try:
            size = QPrinterInfo.printerInfo(name).defaultPageSize().size(QPageSize.Unit.Point)
        except Exception as error:
            _LOGGER.warning("No se pudo consultar el tamaño de hoja (%s)", type(error).__name__)
            return None
        return _portrait_size(size.width(), size.height())


@dataclass(frozen=True)
class PrintContext:
    """Todo lo que el diálogo necesita saber del documento abierto."""

    engine: PdfEnginePort
    path: Path
    total_pages: int
    current_page: int  # base 1
    rotations: Mapping[int, int]  # giros sin guardar de la vista previa del visor
    catalog: MessageCatalog
    parent: QWidget | None = None


@dataclass(frozen=True)
class PrintRequest:
    """Resultado de aceptar el diálogo: la impresora elegida y lo que se imprime."""

    printer: QPrinter
    settings: PrintSettings


SystemOptionsRunner = Callable[[QPrinter, QWidget], bool]
"""Abre las opciones propias del controlador para ``printer``; ``True`` si se aceptaron."""
PrintDialogRunner = Callable[[PrintContext], PrintRequest | None]
"""Muestra el diálogo y devuelve lo elegido, o ``None`` si se cancela."""


def system_options_dialog(printer: QPrinter, parent: QWidget) -> bool:
    dialog = QPrintDialog(printer, parent)
    dialog.setWindowTitle(strings_es.Print.TITLE)
    accepted = dialog.exec() == QDialog.DialogCode.Accepted
    dialog.deleteLater()
    return accepted


def _section_title(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("printSectionTitle")
    return label


_PREVIEW_MARGIN_PT = 18.0
_LETTER_PT = (612.0, 792.0)
_A4_PT = (595.0, 842.0)
_LETTER_COUNTRIES = frozenset(
    {
        QLocale.Country.UnitedStates,
        QLocale.Country.Canada,
        QLocale.Country.Mexico,
        QLocale.Country.Colombia,
        QLocale.Country.Chile,
        QLocale.Country.Venezuela,
        QLocale.Country.Panama,
        QLocale.Country.CostaRica,
        QLocale.Country.Guatemala,
        QLocale.Country.DominicanRepublic,
        QLocale.Country.Philippines,
    }
)
_OWNER_IDS = itertools.count(1)
_KIND_NAMES = "names"
_KIND_METADATA = "metadata"
_KIND_STATUS = "status"


def _fallback_sheet_pt() -> tuple[float, float]:
    """Hoja con la que se dibuja la vista previa mientras no se conoce la de la impresora."""
    return _LETTER_PT if QLocale.system().territory() in _LETTER_COUNTRIES else _A4_PT


def _preview_sheet(size_pt: tuple[float, float], landscape: bool) -> SheetGeometry:
    """Hoja de vista previa con márgenes parejos, sin necesitar un ``QPrinter``."""
    width, height = (size_pt[1], size_pt[0]) if landscape else size_pt
    margin = min(_PREVIEW_MARGIN_PT, width / 4, height / 4)
    return SheetGeometry(
        width, height, QRectF(margin, margin, width - 2 * margin, height - 2 * margin)
    )


@dataclass(frozen=True)
class _PrinterList:
    names: tuple[str, ...]
    default: str | None


@dataclass(frozen=True)
class _PrinterMetadata:
    duplex: tuple[PrintDuplex, ...]
    sheet_pt: tuple[float, float] | None


def _list_printers(catalog: PrinterCatalog) -> _PrinterList:
    """Impresoras y predeterminada; si el sistema falla al listarlas, ninguna. Nunca falla."""
    try:
        return _PrinterList(tuple(catalog.names()), catalog.default_name())
    except Exception as error:
        _LOGGER.warning("No se pudo listar las impresoras (%s)", type(error).__name__)
        return _PrinterList((), None)


def _query_duplex(catalog: PrinterCatalog, name: str) -> tuple[PrintDuplex, ...]:
    """Modos de doble cara de la impresora; un catálogo sin ese método admite todos."""
    query = getattr(catalog, "supported_duplex", None)
    if not callable(query):
        return _ALL_DUPLEX
    try:
        modes = {mode for mode in query(name) if isinstance(mode, PrintDuplex)}
    except Exception as error:
        _LOGGER.warning("No se pudo consultar la doble cara (%s)", type(error).__name__)
        return _ALL_DUPLEX
    modes.add(PrintDuplex.NONE)
    return tuple(mode for mode in _ALL_DUPLEX if mode in modes)


def _has_sheet_query(catalog: PrinterCatalog) -> bool:
    return callable(getattr(catalog, "default_sheet", None))


def _query_sheet(catalog: PrinterCatalog, name: str) -> tuple[float, float] | None:
    query = getattr(catalog, "default_sheet", None)
    if not callable(query):
        return None
    try:
        size = query(name)
        return _portrait_size(float(size[0]), float(size[1])) if size is not None else None
    except Exception as error:
        _LOGGER.warning("No se pudo consultar el tamaño de hoja (%s)", type(error).__name__)
        return None


def _query_metadata(catalog: PrinterCatalog, name: str) -> _PrinterMetadata:
    return _PrinterMetadata(_query_duplex(catalog, name), _query_sheet(catalog, name))


class _QuerySignals(QObject):
    """Una sola instancia, creada en el hilo de la interfaz: lleva la respuesta de cada consulta
    desde el trabajador hasta el diálogo que la pidió (``dueño`` + ``generación`` la identifican)."""

    finished = Signal(int, str, int, object)  # dueño, tipo de consulta, generación, resultado


_SIGNALS: _QuerySignals | None = None


def _query_signals() -> _QuerySignals:
    global _SIGNALS
    if _SIGNALS is None:
        _SIGNALS = _QuerySignals()
    return _SIGNALS


class _QueryTask(QRunnable):
    """Ejecuta una consulta del catálogo fuera del hilo de la interfaz. No toca ningún widget ni
    crea ``QPrinter``: solo devuelve un valor puro (los widgets los actualiza el diálogo)."""

    def __init__(
        self,
        signals: _QuerySignals,
        owner: int,
        kind: str,
        generation: int,
        function: Callable[[], object],
    ) -> None:
        super().__init__()
        self._signals = signals
        self._owner = owner
        self._kind = kind
        self._generation = generation
        self._function = function

    def run(self) -> None:
        try:
            result: object = self._function()
        except Exception as error:
            _LOGGER.warning("Falló una consulta de impresoras (%s)", type(error).__name__)
            result = None
        try:
            self._signals.finished.emit(self._owner, self._kind, self._generation, result)
        except RuntimeError:  # la señal ya no existe (la aplicación se está cerrando)
            return


class PrintDialog(QDialog):
    """Dos columnas: opciones (ancho fijo) y vista previa (única zona que crece)."""

    def __init__(
        self,
        context: PrintContext,
        printers: PrinterCatalog,
        system_options: SystemOptionsRunner | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent if parent is not None else context.parent)
        self._context = context
        self._printers = printers
        self._system_options = system_options if system_options is not None else system_options_dialog
        # El ``QPrinter`` se crea bajo demanda (``_ensure_printer``) y solo en el hilo de la
        # interfaz: instanciar el de una impresora de red lenta o apagada congela la ventana.
        self._printer: QPrinter | None = None
        self._selected_printer_name: str | None = None
        self._printer_failed = False  # ``create`` falló para la impresora elegida
        self._light_sheet_pt: tuple[float, float] | None = None  # hoja sin crear el QPrinter
        self._loading_printers = False
        self._load_generation = 0  # descarta la lista de impresoras de una carga anterior
        self._printer_generation = 0  # descarta lo consultado de una impresora ya cambiada
        self._closed = False
        self._status_refresh_in_flight = False  # evita refrescos de estado superpuestos
        self._owner_id = next(_OWNER_IDS)
        self._signals = _query_signals()
        self._pages: tuple[int, ...] = ()
        self._sheets: tuple[tuple[int, ...], ...] = ()
        self._position = 0  # índice de la hoja que se ve
        self._handle: PdfDocumentHandle | None = None
        self._cache: OrderedDict[int, QImage] = OrderedDict()  # página -> imagen con su giro
        self._chosen_scale = PrintScale.FIT  # lo que eligió la persona (N-up lo fuerza a ajustar)
        self.setWindowTitle(strings_es.Print.TITLE)
        self.setWindowIcon(load_app_icon())
        self.setModal(True)
        self.setMinimumSize(760, 520)
        self.resize(880, 600)

        self._build_widgets()
        self._build_layout()
        self._connect_signals()
        self._fill_printers()
        self._on_scope_changed()
        if self._live_status_enabled():
            self._status_timer.start()

    # -- construcción ---------------------------------------------------------------------

    def _build_widgets(self) -> None:
        text = strings_es.Print
        context = self._context
        self.printer_combo = QComboBox()
        self.no_printers_label = QLabel(text.NO_PRINTERS)
        self.no_printers_label.setObjectName("errorText")
        self.no_printers_label.setWordWrap(True)
        self.no_printers_label.hide()
        self.loading_label = QLabel(text.LOADING_PRINTERS)
        self.loading_label.setObjectName("hintText")
        self.loading_label.hide()
        self.printer_status_label = QLabel()
        self.printer_status_label.setObjectName("hintText")
        self.printer_status_label.setWordWrap(True)
        self.printer_status_label.hide()
        self.more_button = QPushButton(text.MORE_OPTIONS.label)
        self.more_button.setObjectName("printMoreOptions")
        self.more_button.setToolTip(text.MORE_OPTIONS.tooltip)
        self.more_button.setCursor(Qt.CursorShape.PointingHandCursor)

        self.all_radio = QRadioButton(text.PAGES_ALL.format(total=context.total_pages))
        self.current_radio = QRadioButton(text.PAGES_CURRENT.format(page=context.current_page))
        self.custom_radio = QRadioButton(text.PAGES_CUSTOM)
        self.all_radio.setChecked(True)
        self.custom_edit = QLineEdit()
        self.custom_edit.setPlaceholderText(text.CUSTOM_PLACEHOLDER)
        self.custom_edit.setToolTip(text.CUSTOM_TOOLTIP)
        self.custom_edit.setClearButtonEnabled(True)
        self.pages_status = QLabel()
        self.pages_status.setObjectName("printStatus")
        self.pages_status.setWordWrap(True)
        self.subset_combo = QComboBox()
        for subset_label, subset in (
            (text.SUBSET_ALL, PrintPageSubset.ALL),
            (text.SUBSET_ODD, PrintPageSubset.ODD),
            (text.SUBSET_EVEN, PrintPageSubset.EVEN),
        ):
            self.subset_combo.addItem(subset_label, subset)
        self.subset_combo.setToolTip(text.SUBSET_TOOLTIP)

        self.copies_spin = QSpinBox()
        self.copies_spin.setRange(MIN_COPIES, MAX_COPIES)
        self.orientation_combo = QComboBox()
        for label, value in (
            (text.ORIENTATION_AUTO, PrintOrientation.AUTO),
            (text.ORIENTATION_PORTRAIT, PrintOrientation.PORTRAIT),
            (text.ORIENTATION_LANDSCAPE, PrintOrientation.LANDSCAPE),
        ):
            self.orientation_combo.addItem(label, value)
        self.color_combo = QComboBox()
        self.color_combo.addItem(text.COLOR_COLOR, PrintColor.COLOR)
        self.color_combo.addItem(text.COLOR_GRAYSCALE, PrintColor.GRAYSCALE)
        self.pages_per_sheet_combo = QComboBox()
        for sheet_label, per_sheet in (
            (text.PER_SHEET_ONE, PagesPerSheet.ONE),
            (text.PER_SHEET_TWO, PagesPerSheet.TWO),
            (text.PER_SHEET_FOUR, PagesPerSheet.FOUR),
            (text.PER_SHEET_SIX, PagesPerSheet.SIX),
        ):
            self.pages_per_sheet_combo.addItem(sheet_label, per_sheet)
        self.pages_per_sheet_combo.setToolTip(text.PER_SHEET_TOOLTIP)
        self.scale_combo = QComboBox()
        self.scale_combo.addItem(text.SCALE_FIT, PrintScale.FIT)
        self.scale_combo.addItem(text.SCALE_ACTUAL, PrintScale.ACTUAL_SIZE)
        self.scale_combo.setToolTip(text.SCALE_TOOLTIP)
        self.duplex_combo = QComboBox()
        self.duplex_combo.setToolTip(text.DUPLEX_TOOLTIP)
        self._fill_duplex_combo(_ALL_DUPLEX, PrintDuplex.NONE)
        self.duplex_hint = QLabel(text.DUPLEX_UNSUPPORTED)
        self.duplex_hint.setObjectName("hintText")
        self.duplex_hint.setWordWrap(True)
        self.duplex_hint.hide()

        self.preview = PrintPreview()
        self.previous_button = QPushButton(text.PREVIOUS.label)
        self.previous_button.setToolTip(text.PREVIOUS.tooltip)
        self.next_button = QPushButton(text.NEXT.label)
        self.next_button.setToolTip(text.NEXT.tooltip)
        self.position_label = QLabel()
        self.position_label.setObjectName("hintText")
        self.position_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.print_button = QPushButton(text.PRINT_BUTTON)
        self.print_button.setObjectName("primaryButton")
        self.print_button.setDefault(True)
        self.cancel_button = QPushButton(text.CANCEL_BUTTON)

        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(_CUSTOM_DEBOUNCE_MS)
        self._status_timer = QTimer(self)
        self._status_timer.setInterval(_STATUS_REFRESH_MS)

    def _build_layout(self) -> None:
        text = strings_es.Print
        options = QWidget()
        options.setObjectName("printOptionsContent")
        options.setFixedWidth(_OPTIONS_WIDTH)
        left = QVBoxLayout(options)
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(6)
        left.addWidget(_section_title(text.PRINTER_LABEL))
        left.addWidget(self.printer_combo)
        left.addWidget(self.loading_label)
        left.addWidget(self.printer_status_label)
        left.addWidget(self.no_printers_label)
        left.addWidget(self.more_button, 0, Qt.AlignmentFlag.AlignLeft)
        left.addSpacing(8)
        left.addWidget(_section_title(text.PAGES_LABEL))
        left.addWidget(self.all_radio)
        left.addWidget(self.current_radio)
        left.addWidget(self.custom_radio)
        left.addWidget(self.custom_edit)
        left.addWidget(self.pages_status)
        left.addWidget(_section_title(text.SUBSET_LABEL))
        left.addWidget(self.subset_combo)
        left.addSpacing(8)
        left.addWidget(_section_title(text.COPIES_LABEL))
        left.addWidget(self.copies_spin)
        left.addSpacing(8)
        left.addWidget(_section_title(text.ORIENTATION_LABEL))
        left.addWidget(self.orientation_combo)
        left.addSpacing(8)
        left.addWidget(_section_title(text.COLOR_LABEL))
        left.addWidget(self.color_combo)
        left.addSpacing(8)
        left.addWidget(_section_title(text.PER_SHEET_LABEL))
        left.addWidget(self.pages_per_sheet_combo)
        left.addSpacing(8)
        left.addWidget(_section_title(text.SCALE_LABEL))
        left.addWidget(self.scale_combo)
        left.addSpacing(8)
        left.addWidget(_section_title(text.DUPLEX_LABEL))
        left.addWidget(self.duplex_combo)
        left.addWidget(self.duplex_hint)
        left.addStretch(1)  # el espacio sobrante queda abajo, sin huecos entre opciones

        # Con pantallas bajas las opciones se desplazan; los botones Imprimir/Cancelar no se mueven.
        self.options_scroll = QScrollArea()
        self.options_scroll.setObjectName("printOptionsScroll")
        self.options_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.options_scroll.setWidgetResizable(True)
        self.options_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.options_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.options_scroll.setFixedWidth(_OPTIONS_SCROLL_WIDTH)
        self.options_scroll.setWidget(options)

        navigation = QHBoxLayout()
        navigation.addWidget(self.previous_button)
        navigation.addWidget(self.position_label, 1)
        navigation.addWidget(self.next_button)
        right = QVBoxLayout()
        right.setSpacing(8)
        right.addWidget(self.preview, 1)
        right.addLayout(navigation)

        columns = QHBoxLayout()
        columns.setSpacing(16)
        columns.addWidget(self.options_scroll)
        columns.addLayout(right, 1)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self.print_button)
        buttons.addWidget(self.cancel_button)
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)
        root.addLayout(columns, 1)
        root.addLayout(buttons)

    def _connect_signals(self) -> None:
        self.printer_combo.currentIndexChanged.connect(self._on_printer_changed)
        self.more_button.clicked.connect(self.open_system_options)
        for radio in (self.all_radio, self.current_radio, self.custom_radio):
            radio.toggled.connect(self._on_radio_toggled)
        self.custom_edit.textChanged.connect(self._on_custom_text_changed)
        self.orientation_combo.currentIndexChanged.connect(self.refresh_preview)
        self.color_combo.currentIndexChanged.connect(self.refresh_preview)
        self.subset_combo.currentIndexChanged.connect(self._on_subset_changed)
        self.pages_per_sheet_combo.currentIndexChanged.connect(self._on_pages_per_sheet_changed)
        self.scale_combo.currentIndexChanged.connect(self._on_scale_changed)
        self.previous_button.clicked.connect(lambda: self.go_to_preview(self._position - 1))
        self.next_button.clicked.connect(lambda: self.go_to_preview(self._position + 1))
        self._debounce.timeout.connect(self.refresh_preview)
        self._status_timer.timeout.connect(self._schedule_status_refresh)
        self.print_button.clicked.connect(self.accept)
        self.cancel_button.clicked.connect(self.reject)
        self._signals.finished.connect(self._on_query_finished)

    def _fill_printers(self) -> None:
        if self._is_async():
            self._begin_loading_printers()
            return
        self._apply_printers(_list_printers(self._printers))

    def _is_async(self) -> bool:
        return bool(getattr(self._printers, "async_queries", False))

    def _begin_loading_printers(self) -> None:
        """Lista las impresoras en segundo plano: el diálogo se abre al instante."""
        self._loading_printers = True
        self._load_generation += 1
        self._selected_printer_name = None
        self.loading_label.show()
        self.no_printers_label.hide()
        self.printer_status_label.hide()
        self._set_duplex_pending()
        self._update_printer_controls()
        catalog = self._printers
        self._start_query(_KIND_NAMES, self._load_generation, lambda: _list_printers(catalog))

    def _apply_printers(self, found: _PrinterList) -> None:
        names = list(found.names)
        self.printer_combo.blockSignals(True)
        self.printer_combo.clear()
        self.printer_combo.addItems(names)
        if found.default in names:
            self.printer_combo.setCurrentIndex(names.index(found.default))
        self.printer_combo.blockSignals(False)
        self.no_printers_label.setText(strings_es.Print.NO_PRINTERS)
        self.no_printers_label.setVisible(not names)
        self._select_printer(self.printer_combo.currentText() or None)
        self._update_printer_controls()

    def _start_query(self, kind: str, generation: int, function: Callable[[], object]) -> None:
        if self._closed:
            return
        task = _QueryTask(self._signals, self._owner_id, kind, generation, function)
        QThreadPool.globalInstance().start(task)

    def _on_query_finished(self, owner: int, kind: str, generation: int, result: object) -> None:
        """Respuesta de un trabajador. Se ignora si es de otro diálogo, ya se cerró este o la
        persona cambió de impresora mientras tanto (otra generación)."""
        if self._closed or owner != self._owner_id:
            return
        if kind == _KIND_STATUS:
            self._on_status_refreshed()
        elif kind == _KIND_NAMES and generation == self._load_generation:
            self._on_printers_loaded(result)
        elif kind == _KIND_METADATA and generation == self._printer_generation:
            self._on_metadata_loaded(result)

    def _live_status_enabled(self) -> bool:
        return self._is_async() and callable(getattr(self._printers, "refresh_statuses", None))

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 - firma de Qt
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowActivate:
            self._schedule_status_refresh()  # p. ej. al volver de la «Cola de impresión»

    def _schedule_status_refresh(self) -> None:
        """Relee en segundo plano el estado de las impresoras (``EnumPrintersW``, sin tocar
        controladores). No hace nada si ya hay una lectura en curso."""
        if (
            self._closed
            or self._loading_printers
            or self._selected_printer_name is None
            or self._status_refresh_in_flight
            or not self._live_status_enabled()
        ):
            return
        refresh = getattr(self._printers, "refresh_statuses")
        self._status_refresh_in_flight = True
        self._start_query(_KIND_STATUS, self._printer_generation, refresh)

    def _on_status_refreshed(self) -> None:
        """Solo actualiza el aviso: no toca la lista, la selección, la doble cara ni los botones."""
        self._status_refresh_in_flight = False
        if not self._closed and not self._loading_printers and not self._printer_failed:
            self._update_printer_notice()

    def _on_printers_loaded(self, result: object) -> None:
        self._loading_printers = False
        self.loading_label.hide()
        self._apply_printers(result if isinstance(result, _PrinterList) else _PrinterList((), None))
        self.refresh_preview()

    def _on_metadata_loaded(self, result: object) -> None:
        metadata = (
            result if isinstance(result, _PrinterMetadata) else _PrinterMetadata(_ALL_DUPLEX, None)
        )
        self._light_sheet_pt = metadata.sheet_pt
        self._apply_duplex_modes(metadata.duplex)
        self.refresh_preview()

    def _create_printer(self, name: str) -> QPrinter | None:
        try:
            return self._printers.create(name)
        except Exception as error:
            _LOGGER.warning("No se pudo preparar la impresora (%s)", type(error).__name__)
            return None

    def _ensure_printer(self) -> QPrinter | None:
        """El ``QPrinter`` de la impresora elegida, creándolo ahora si hace falta (hilo de la
        interfaz). ``None`` si no hay impresora elegida o no se pudo preparar."""
        if self._printer is not None:
            return self._printer
        name = self._selected_printer_name
        if name is None or self._printer_failed:
            return None
        printer = self._create_printer(name)
        if printer is None:
            self._printer_failed = True
            self._update_printer_notice()
            self.no_printers_label.setText(strings_es.Print.PRINTER_UNAVAILABLE)
            self.no_printers_label.show()
            self._update_printer_controls()
            return None
        self._printer = printer
        return printer

    # -- estado público (también lo usan las pruebas) -----------------------------------------

    @property
    def printer(self) -> QPrinter | None:
        """El ``QPrinter`` de la impresora elegida (se crea la primera vez que se pide)."""
        return self._ensure_printer()

    @property
    def selected_pages(self) -> tuple[int, ...]:
        """Páginas (base 0) de la selección activa; vacío mientras el rango sea inválido."""
        return self._pages

    @property
    def sheets(self) -> tuple[tuple[int, ...], ...]:
        """Hojas planificadas: grupos de páginas (base 0) según «Páginas por hoja»."""
        return self._sheets

    @property
    def preview_position(self) -> int:
        """Índice de la hoja que se ve (igual al de la página con 1 página por hoja)."""
        return self._position

    @property
    def preview_page(self) -> int | None:
        """Primera página (base 0) de la hoja que muestra la vista previa."""
        return self._sheets[self._position][0] if self._sheets else None

    def request(self) -> PrintRequest | None:
        """Lo elegido, o ``None`` si no se puede imprimir (sin impresora o sin páginas)."""
        printer = self._ensure_printer()
        if printer is None or not self._pages:
            return None
        settings = PrintSettings(
            pages=self._pages,
            copies=self.copies_spin.value(),
            orientation=self._orientation(),
            color=self._color(),
            pages_per_sheet=self._pages_per_sheet(),
            scale=self._scale(),
            duplex=self._duplex(),
            page_subset=self._page_subset(),
        )
        return PrintRequest(printer, settings)

    def _orientation(self) -> PrintOrientation:
        value = self.orientation_combo.currentData()
        return value if isinstance(value, PrintOrientation) else PrintOrientation.AUTO

    def _color(self) -> PrintColor:
        value = self.color_combo.currentData()
        return value if isinstance(value, PrintColor) else PrintColor.COLOR

    def _page_subset(self) -> PrintPageSubset:
        value = self.subset_combo.currentData()
        return value if isinstance(value, PrintPageSubset) else PrintPageSubset.ALL

    def _pages_per_sheet(self) -> PagesPerSheet:
        value = self.pages_per_sheet_combo.currentData()
        return value if isinstance(value, PagesPerSheet) else PagesPerSheet.ONE

    def _scale(self) -> PrintScale:
        """Escala efectiva: con varias páginas por hoja siempre se ajusta."""
        if self._pages_per_sheet() is not PagesPerSheet.ONE:
            return PrintScale.FIT
        return self._chosen_scale

    def _duplex(self) -> PrintDuplex:
        value = self.duplex_combo.currentData()
        return value if isinstance(value, PrintDuplex) else PrintDuplex.NONE

    # -- selección de páginas -------------------------------------------------------------

    def _scope(self) -> PrintScope:
        if self.current_radio.isChecked():
            return PrintScope.CURRENT
        if self.custom_radio.isChecked():
            return PrintScope.CUSTOM
        return PrintScope.ALL

    def _on_radio_toggled(self, checked: bool) -> None:
        if checked:  # cada cambio emite dos señales (la que se apaga y la que se enciende)
            self._on_scope_changed()

    def _on_scope_changed(self) -> None:
        self.custom_edit.setEnabled(self.custom_radio.isChecked())
        if self.custom_radio.isChecked() and self.isVisible():
            self.custom_edit.setFocus()
        self._update_selection(reset_position=True)
        self.refresh_preview()

    def _on_custom_text_changed(self, _text: str) -> None:
        self._update_selection(reset_position=True)
        if self._scope() is PrintScope.CUSTOM:
            self._debounce.start()  # la vista previa espera a que termine de escribir

    def _on_subset_changed(self, _index: int) -> None:
        self._update_selection(reset_position=False, anchor=self.preview_page)
        self.refresh_preview()

    def _on_pages_per_sheet_changed(self, _index: int) -> None:
        self._sync_scale_combo()
        self._update_selection(reset_position=False, anchor=self.preview_page)
        self.refresh_preview()

    def _on_scale_changed(self, _index: int) -> None:
        if self.scale_combo.isEnabled():
            value = self.scale_combo.currentData()
            self._chosen_scale = value if isinstance(value, PrintScale) else PrintScale.FIT
        self.refresh_preview()

    def _sync_scale_combo(self) -> None:
        """Con varias páginas por hoja la escala se ajusta sola; al volver a 1 se recupera la elegida."""
        text = strings_es.Print
        multi = self._pages_per_sheet() is not PagesPerSheet.ONE
        shown = PrintScale.FIT if multi else self._chosen_scale
        self.scale_combo.blockSignals(True)
        self.scale_combo.setCurrentIndex(self.scale_combo.findData(shown))
        self.scale_combo.blockSignals(False)
        self.scale_combo.setEnabled(not multi)
        self.scale_combo.setToolTip(text.SCALE_NUP_TOOLTIP if multi else text.SCALE_TOOLTIP)

    def _sheet_index_for(self, page: int | None) -> int:
        """Hoja que contiene ``page``; si no está, la primera que llega a esa página o después."""
        if page is None:
            return 0
        for index, sheet in enumerate(self._sheets):
            if page in sheet:
                return index
        for index, sheet in enumerate(self._sheets):
            if max(sheet) >= page:
                return index
        return max(len(self._sheets) - 1, 0)

    def _status_for_count(self) -> str:
        text = strings_es.Print
        count = len(self._pages)
        if self._pages_per_sheet() is PagesPerSheet.ONE:
            return text.COUNT_ONE if count == 1 else text.COUNT_MANY.format(count=count)
        sheets = len(self._sheets)
        return text.COUNT_NUP.format(
            verb=text.COUNT_NUP_VERB_ONE if count == 1 else text.COUNT_NUP_VERB_MANY,
            pages=text.COUNT_PAGES_ONE if count == 1 else text.COUNT_PAGES_MANY.format(count=count),
            sheets=text.COUNT_SHEETS_ONE if sheets == 1 else text.COUNT_SHEETS_MANY.format(count=sheets),
        )

    def _empty_subset_text(self) -> str:
        text = strings_es.Print
        subset = self._page_subset()
        if subset is PrintPageSubset.ODD:
            return text.SUBSET_EMPTY_ODD
        if subset is PrintPageSubset.EVEN:
            return text.SUBSET_EMPTY_EVEN
        return text.SUBSET_EMPTY

    def _update_selection(self, *, reset_position: bool, anchor: int | None = None) -> None:
        context = self._context
        status = ""
        state = "ok"
        tooltip = ""
        try:
            if self._scope() is PrintScope.CUSTOM and not self.custom_edit.text().strip():
                self._pages = ()
                status, state = strings_es.Print.RANGE_EMPTY, "hint"
            else:
                self._pages = resolve_print_pages(
                    self._scope(),
                    context.total_pages,
                    context.current_page,
                    self.custom_edit.text(),
                    subset=self._page_subset(),
                )
        except FolioError as error:
            self._pages = ()
            status, state = strings_es.Print.RANGE_INVALID.format(total=context.total_pages), "error"
            tooltip = context.catalog.message_for(error)
        self._sheets = (
            group_pages_into_sheets(self._pages, self._pages_per_sheet()) if self._pages else ()
        )
        if self._pages:
            status = self._status_for_count()
        elif not status:
            status, state = self._empty_subset_text(), "hint"
        self.pages_status.setText(status)
        self.pages_status.setToolTip(tooltip)
        self._set_status_state(state)
        if reset_position:
            current = context.current_page - 1
            self._position = next(
                (index for index, sheet in enumerate(self._sheets) if current in sheet), 0
            )
        elif anchor is not None:
            self._position = self._sheet_index_for(anchor)
        self._position = min(self._position, max(len(self._sheets) - 1, 0))
        self._update_print_enabled()

    def _set_status_state(self, state: str) -> None:
        if self.pages_status.property("state") != state:
            self.pages_status.setProperty("state", state)
            style = self.pages_status.style()
            style.unpolish(self.pages_status)
            style.polish(self.pages_status)

    def _update_print_enabled(self) -> None:
        ready = (
            self._selected_printer_name is not None
            and not self._loading_printers
            and not self._printer_failed
        )
        self.print_button.setEnabled(ready and bool(self._pages))

    def _update_printer_controls(self) -> None:
        """Combo, «Más opciones» e «Imprimir» según haya impresora elegida o se esté cargando."""
        self.printer_combo.setEnabled(self.printer_combo.count() > 0 and not self._loading_printers)
        self.more_button.setEnabled(
            self._selected_printer_name is not None and not self._loading_printers
        )
        self._update_print_enabled()

    # -- impresora ------------------------------------------------------------------------

    def _on_printer_changed(self, _index: int) -> None:
        self._select_printer(self.printer_combo.currentText() or None)
        self._update_printer_controls()
        self.refresh_preview()

    def _select_printer(self, name: str | None, *, keep_printer: bool = False) -> None:
        """Recuerda la impresora elegida sin crear su ``QPrinter`` y pide en segundo plano (o ya,
        si el catálogo es rápido) su doble cara y su hoja. ``keep_printer`` conserva el ``QPrinter``
        ya creado (el cuadro del controlador puede cambiar de impresora sobre el mismo objeto)."""
        self._selected_printer_name = name
        if not keep_printer:
            self._printer = None
        if self._printer_failed:
            self.no_printers_label.setText(strings_es.Print.NO_PRINTERS)
            self.no_printers_label.setVisible(self.printer_combo.count() == 0)
        self._printer_failed = False
        self._light_sheet_pt = None
        self._printer_generation += 1
        self._update_printer_notice()
        if name is None:
            self._apply_duplex_modes(None)
        elif self._is_async():
            self._set_duplex_pending()
            catalog, generation = self._printers, self._printer_generation
            self._start_query(
                _KIND_METADATA, generation, lambda: _query_metadata(catalog, name)
            )
        else:
            metadata = _query_metadata(self._printers, name)
            self._light_sheet_pt = metadata.sheet_pt
            self._apply_duplex_modes(metadata.duplex)

    def _update_printer_notice(self) -> None:
        """Aviso informativo si Windows declara un problema en la impresora elegida. Nunca
        deshabilita «Imprimir» ni «Más opciones»: la persona puede encenderla o dejarlo en cola."""
        notice: PrinterNotice | None = None
        name = self._selected_printer_name
        query = getattr(self._printers, "printer_status", None)
        if name is not None and not self._loading_printers and not self._printer_failed and callable(query):
            try:
                result = query(name)
                notice = result if isinstance(result, PrinterNotice) else None
            except Exception as error:
                _LOGGER.warning("No se pudo consultar el estado (%s)", type(error).__name__)
        text = strings_es.Print
        message = {
            PrinterNotice.OFFLINE: text.STATUS_OFFLINE,
            PrinterNotice.PAUSED: text.STATUS_PAUSED,
            PrinterNotice.ATTENTION: text.STATUS_ATTENTION,
        }.get(notice) if notice is not None else None
        self.printer_status_label.setText(message or "")
        self.printer_status_label.setVisible(message is not None)

    def _fill_duplex_combo(self, modes: tuple[PrintDuplex, ...], selected: PrintDuplex) -> None:
        text = strings_es.Print
        labels = {
            PrintDuplex.NONE: text.DUPLEX_NONE,
            PrintDuplex.LONG_EDGE: text.DUPLEX_LONG,
            PrintDuplex.SHORT_EDGE: text.DUPLEX_SHORT,
        }
        self.duplex_combo.blockSignals(True)
        self.duplex_combo.clear()
        for mode in modes:
            self.duplex_combo.addItem(labels[mode], mode)
        self.duplex_combo.setCurrentIndex(max(self.duplex_combo.findData(selected), 0))
        self.duplex_combo.blockSignals(False)

    def _set_duplex_pending(self) -> None:
        """Mientras se consulta la impresora, la doble cara espera (sin perder lo elegido)."""
        self.duplex_combo.setEnabled(False)
        self.duplex_hint.hide()

    def _apply_duplex_modes(self, modes: tuple[PrintDuplex, ...] | None) -> None:
        """Habilita la doble cara solo si la impresora la admite; si no, muestra la pista manual."""
        has_printer = self._selected_printer_name is not None
        supported = modes if has_printer and modes is not None else (PrintDuplex.NONE,)
        current = self._duplex()
        self._fill_duplex_combo(supported, current if current in supported else PrintDuplex.NONE)
        only_none = supported == (PrintDuplex.NONE,)
        self.duplex_combo.setEnabled(has_printer and not only_none)
        self.duplex_hint.setVisible(has_printer and only_none)

    def open_system_options(self) -> None:
        """Opciones del controlador (bandeja, doble cara, calidad) y sincroniza lo que cambie."""
        printer = self._ensure_printer()
        if printer is None:
            self.refresh_preview()
            return
        duplex_before = self._push_duplex(printer)
        if not self._system_options(printer, self):
            return
        name = printer.printerName()
        index = self.printer_combo.findText(name)
        if index >= 0 and index != self.printer_combo.currentIndex():
            self.printer_combo.blockSignals(True)
            self.printer_combo.setCurrentIndex(index)
            self.printer_combo.blockSignals(False)
            self._select_printer(name, keep_printer=True)
            self._update_printer_controls()
        self.copies_spin.setValue(max(MIN_COPIES, min(MAX_COPIES, printer.copyCount())))
        gray = printer.colorMode() == QPrinter.ColorMode.GrayScale
        self.color_combo.setCurrentIndex(self.color_combo.findData(PrintColor.GRAYSCALE if gray else PrintColor.COLOR))
        duplex_after = _DUPLEX_FROM_QT.get(printer.duplex())
        if duplex_after is not None and duplex_after != duplex_before:
            index = self.duplex_combo.findData(duplex_after)
            if index >= 0:
                self.duplex_combo.setCurrentIndex(index)
        self.refresh_preview()

    def _push_duplex(self, printer: QPrinter) -> PrintDuplex | None:
        """Entrega la doble cara elegida al cuadro del controlador y devuelve lo que quedó."""
        try:
            printer.setDuplex(_DUPLEX_TO_QT[self._duplex()])
        except Exception as error:
            _LOGGER.warning("No se pudo fijar la doble cara (%s)", type(error).__name__)
        return _DUPLEX_FROM_QT.get(printer.duplex())

    # -- vista previa ---------------------------------------------------------------------

    def go_to_preview(self, position: int) -> None:
        if 0 <= position < len(self._sheets):
            self._position = position
            self.refresh_preview()

    def flush_preview(self) -> None:
        """Aplica ya la actualización pendiente de la vista previa (sin esperar el debounce)."""
        if self._debounce.isActive():
            self._debounce.stop()
            self.refresh_preview()

    def refresh_preview(self, *_: object) -> None:
        self._debounce.stop()
        self._update_navigation()
        if self._selected_printer_name is None and not self._loading_printers:
            self.preview.show_message(strings_es.Print.PREVIEW_NO_PRINTER)
            return
        if not self._sheets:
            self.preview.show_message(strings_es.Print.PREVIEW_NO_PAGES)
            return
        per_sheet = self._pages_per_sheet()
        try:
            indexes = self._sheets[self._position]
            sizes = [self._displayed_size(index) for index in indexes]
            images = [self._preview_image(index) for index in indexes]
            landscape = sheet_is_landscape_for_nup(
                self._orientation(), sizes[0][0], sizes[0][1], per_sheet
            )
            sheet = self._resolve_sheet(landscape)
        except Exception as error:  # la vista previa nunca impide imprimir
            _LOGGER.warning("No se pudo mostrar la vista previa (%s)", type(error).__name__)
            self.preview.show_message(strings_es.Print.PREVIEW_FAILED)
            return
        if sheet is None:
            self.preview.show_message(strings_es.Print.PREVIEW_NO_PRINTER)
            return
        gray = self._color() is PrintColor.GRAYSCALE
        pages = [
            PreviewPage(
                image.convertToFormat(QImage.Format.Format_Grayscale8) if gray else image,
                width,
                height,
            )
            for image, (width, height) in zip(images, sizes, strict=True)
        ]
        self.preview.show_sheet(sheet, pages, pages_per_sheet=per_sheet, scale=self._scale())

    def _describe_pages(self, sheet: tuple[int, ...]) -> str:
        text = strings_es.Print
        numbers = [page + 1 for page in sheet]
        if len(numbers) == 1:
            return text.SHEET_PAGE_ONE.format(first=numbers[0])
        if all(b == a + 1 for a, b in zip(numbers, numbers[1:], strict=False)):
            return text.SHEET_PAGES_RANGE.format(first=numbers[0], last=numbers[-1])
        return text.SHEET_PAGES_LIST.format(list=", ".join(str(n) for n in numbers))

    def _update_navigation(self) -> None:
        count = len(self._sheets)
        self.previous_button.setEnabled(self._position > 0)
        self.next_button.setEnabled(self._position < count - 1)
        if not count:
            self.position_label.setText("")
        elif self._pages_per_sheet() is PagesPerSheet.ONE:
            self.position_label.setText(
                strings_es.Print.PREVIEW_POSITION.format(
                    position=self._position + 1, count=count, page=self._pages[self._position] + 1
                )
            )
        else:
            self.position_label.setText(
                strings_es.Print.PREVIEW_POSITION_SHEET.format(
                    position=self._position + 1,
                    count=count,
                    pages=self._describe_pages(self._sheets[self._position]),
                )
            )

    def _ensure_handle(self) -> PdfDocumentHandle:
        if self._handle is None:
            self._handle = self._context.engine.open(self._context.path)
        return self._handle

    def _displayed_size(self, index: int) -> tuple[float, float]:
        width, height = self._context.engine.page_size_pt(self._ensure_handle(), index)
        return displayed_size_pt(width, height, self._context.rotations.get(index, 0))

    def _preview_image(self, index: int) -> QImage:
        """Página a ~120 DPI con su giro sin guardar; la caché acotada evita renderizar de nuevo."""
        cached = self._cache.get(index)
        if cached is not None:
            self._cache.move_to_end(index)
            return cached
        width, height = self._displayed_size(index)
        dpi = safe_print_dpi(PREVIEW_DPI, width, height)
        rendered = self._context.engine.render_page(
            self._ensure_handle(), index, zoom_key_for_dpi(dpi)
        )
        image = page_image(rendered, self._context.rotations.get(index, 0))
        self._cache[index] = image
        while len(self._cache) > _PREVIEW_CACHE_PAGES:
            self._cache.popitem(last=False)
        return image

    def _resolve_sheet(self, landscape: bool) -> SheetGeometry | None:
        """Hoja de la vista previa, sin crear el ``QPrinter`` si el catálogo sabe informarla.

        Con el ``QPrinter`` ya creado manda su geometría. Mientras se cargan las impresoras, o si
        el controlador no informa tamaño, se usa una hoja estándar (Carta o A4). Un catálogo sin
        consulta ligera obliga a crear el ``QPrinter`` para conocer el papel.
        """
        if self._printer is not None:
            return self._sheet_for(self._printer, landscape)
        if self._loading_printers or self._selected_printer_name is None:
            return _preview_sheet(_fallback_sheet_pt(), landscape)
        if _has_sheet_query(self._printers):
            return _preview_sheet(self._light_sheet_pt or _fallback_sheet_pt(), landscape)
        printer = self._ensure_printer()
        return self._sheet_for(printer, landscape) if printer is not None else None

    def _sheet_for(self, printer: QPrinter, landscape: bool) -> SheetGeometry:
        """Hoja de la impresora con la orientación que tendrá al imprimirse."""
        layout = QPageLayout(printer.pageLayout())
        layout.setOrientation(
            QPageLayout.Orientation.Landscape if landscape else QPageLayout.Orientation.Portrait
        )
        full = layout.fullRect(QPageLayout.Unit.Point)
        return SheetGeometry(full.width(), full.height(), layout.paintRect(QPageLayout.Unit.Point))

    # -- cierre ---------------------------------------------------------------------------

    def accept(self) -> None:
        """Crea ahora el ``QPrinter`` de la impresora elegida (hilo de la interfaz). Si no se
        puede preparar, el diálogo sigue abierto explicando qué hacer."""
        if self._ensure_printer() is None:
            self.refresh_preview()
            return
        super().accept()

    def close_resources(self) -> None:
        # Tras cerrar, ninguna respuesta tardía de un trabajador debe tocar los widgets.
        if not self._closed:
            self._closed = True
            try:
                self._signals.finished.disconnect(self._on_query_finished)
            except (RuntimeError, TypeError):
                pass  # el receptor ya se destruyó
        self._debounce.stop()
        self._status_timer.stop()
        handle, self._handle = self._handle, None
        self._cache.clear()
        if handle is not None:
            try:
                handle.close()
            except Exception as error:
                _LOGGER.warning("No se pudo cerrar el documento (%s)", type(error).__name__)

    def done(self, result: int) -> None:  # noqa: N802 - firma de Qt
        self.close_resources()
        super().done(result)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - firma de Qt
        self.close_resources()
        super().closeEvent(event)


def run_print_dialog(
    context: PrintContext,
    printers: PrinterCatalog | None = None,
    system_options: SystemOptionsRunner | None = None,
) -> PrintRequest | None:
    """Abre el diálogo de forma modal. ``None`` si se cancela."""
    dialog = PrintDialog(
        context, printers if printers is not None else SystemPrinterCatalog(), system_options
    )
    accepted = dialog.exec() == QDialog.DialogCode.Accepted
    request = dialog.request() if accepted else None
    dialog.close_resources()
    dialog.deleteLater()
    return request
