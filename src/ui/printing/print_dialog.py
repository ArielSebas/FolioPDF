"""Diálogo «Imprimir» de FolioPDF: opciones a la izquierda y vista previa real a la derecha.

El diálogo nativo de Windows (``QPrintDialog``) no ofrece vista previa para aplicaciones Qt,
así que FolioPDF muestra el suyo y deja el nativo como «Más opciones de impresora…» para lo que
solo conoce el controlador (bandeja, doble cara, calidad).

La vista previa renderiza a ~120 DPI solo la hoja visible y guarda la última imagen: cambiar
impresora, orientación o color no vuelve a renderizar.
"""
from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QCloseEvent, QImage, QPageLayout
from PySide6.QtPrintSupport import QPrintDialog, QPrinter, QPrinterInfo
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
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
    PrintColor,
    PrintOrientation,
    PrintScope,
    PrintSettings,
    displayed_size_pt,
    resolve_print_pages,
    safe_print_dpi,
    sheet_is_landscape,
    zoom_key_for_dpi,
)
from ui import strings_es
from ui.app_icon import load_app_icon
from ui.printing.page_image import page_image
from ui.printing.print_preview import PrintPreview, SheetGeometry

_LOGGER = logging.getLogger("foliopdf.ui.print")
_OPTIONS_WIDTH = 300
_CUSTOM_DEBOUNCE_MS = 250


class PrinterCatalog(Protocol):
    """Impresoras que se ofrecen (inyectable: las pruebas no dependen de la máquina)."""

    def names(self) -> list[str]: ...

    def default_name(self) -> str | None: ...

    def create(self, name: str) -> QPrinter: ...


class SystemPrinterCatalog:
    """Impresoras instaladas en el sistema, con la predeterminada preseleccionada."""

    def names(self) -> list[str]:
        return [info.printerName() for info in QPrinterInfo.availablePrinters()]

    def default_name(self) -> str | None:
        return QPrinterInfo.defaultPrinterName() or None

    def create(self, name: str) -> QPrinter:
        return QPrinter(QPrinterInfo.printerInfo(name), QPrinter.PrinterMode.HighResolution)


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
        self._printer: QPrinter | None = None
        self._pages: tuple[int, ...] = ()
        self._position = 0
        self._handle: PdfDocumentHandle | None = None
        self._cached: tuple[int, QImage] | None = None  # (página, imagen con su giro)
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

    # -- construcción ---------------------------------------------------------------------

    def _build_widgets(self) -> None:
        text = strings_es.Print
        context = self._context
        self.printer_combo = QComboBox()
        self.no_printers_label = QLabel(text.NO_PRINTERS)
        self.no_printers_label.setObjectName("errorText")
        self.no_printers_label.setWordWrap(True)
        self.no_printers_label.hide()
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

    def _build_layout(self) -> None:
        text = strings_es.Print
        options = QWidget()
        options.setFixedWidth(_OPTIONS_WIDTH)
        left = QVBoxLayout(options)
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(6)
        left.addWidget(_section_title(text.PRINTER_LABEL))
        left.addWidget(self.printer_combo)
        left.addWidget(self.no_printers_label)
        left.addWidget(self.more_button, 0, Qt.AlignmentFlag.AlignLeft)
        left.addSpacing(8)
        left.addWidget(_section_title(text.PAGES_LABEL))
        left.addWidget(self.all_radio)
        left.addWidget(self.current_radio)
        left.addWidget(self.custom_radio)
        left.addWidget(self.custom_edit)
        left.addWidget(self.pages_status)
        left.addSpacing(8)
        left.addWidget(_section_title(text.COPIES_LABEL))
        left.addWidget(self.copies_spin)
        left.addSpacing(8)
        left.addWidget(_section_title(text.ORIENTATION_LABEL))
        left.addWidget(self.orientation_combo)
        left.addSpacing(8)
        left.addWidget(_section_title(text.COLOR_LABEL))
        left.addWidget(self.color_combo)
        left.addStretch(1)  # el espacio sobrante queda abajo, sin huecos entre opciones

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
        columns.addWidget(options)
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
        self.previous_button.clicked.connect(lambda: self.go_to_preview(self._position - 1))
        self.next_button.clicked.connect(lambda: self.go_to_preview(self._position + 1))
        self._debounce.timeout.connect(self.refresh_preview)
        self.print_button.clicked.connect(self.accept)
        self.cancel_button.clicked.connect(self.reject)

    def _fill_printers(self) -> None:
        names = self._printers.names()
        self.printer_combo.blockSignals(True)
        self.printer_combo.clear()
        self.printer_combo.addItems(names)
        default = self._printers.default_name()
        if default in names:
            self.printer_combo.setCurrentIndex(names.index(default))
        self.printer_combo.blockSignals(False)
        has_printers = bool(names)
        self.printer_combo.setEnabled(has_printers)
        self.more_button.setEnabled(has_printers)
        self.no_printers_label.setVisible(not has_printers)
        self._printer = self._create_printer(self.printer_combo.currentText()) if has_printers else None

    def _create_printer(self, name: str) -> QPrinter | None:
        try:
            return self._printers.create(name)
        except Exception as error:
            _LOGGER.warning("No se pudo preparar la impresora (%s)", type(error).__name__)
            return None

    # -- estado público (también lo usan las pruebas) -----------------------------------------

    @property
    def printer(self) -> QPrinter | None:
        return self._printer

    @property
    def selected_pages(self) -> tuple[int, ...]:
        """Páginas (base 0) de la selección activa; vacío mientras el rango sea inválido."""
        return self._pages

    @property
    def preview_position(self) -> int:
        return self._position

    @property
    def preview_page(self) -> int | None:
        """Página (base 0) que muestra la vista previa."""
        return self._pages[self._position] if self._pages else None

    def request(self) -> PrintRequest | None:
        """Lo elegido, o ``None`` si no se puede imprimir (sin impresora o sin páginas)."""
        if self._printer is None or not self._pages:
            return None
        settings = PrintSettings(
            pages=self._pages,
            copies=self.copies_spin.value(),
            orientation=self._orientation(),
            color=self._color(),
        )
        return PrintRequest(self._printer, settings)

    def _orientation(self) -> PrintOrientation:
        value = self.orientation_combo.currentData()
        return value if isinstance(value, PrintOrientation) else PrintOrientation.AUTO

    def _color(self) -> PrintColor:
        value = self.color_combo.currentData()
        return value if isinstance(value, PrintColor) else PrintColor.COLOR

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

    def _update_selection(self, *, reset_position: bool) -> None:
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
                )
                count = len(self._pages)
                status = (
                    strings_es.Print.COUNT_ONE
                    if count == 1
                    else strings_es.Print.COUNT_MANY.format(count=count)
                )
        except FolioError as error:
            self._pages = ()
            status, state = strings_es.Print.RANGE_INVALID.format(total=context.total_pages), "error"
            tooltip = context.catalog.message_for(error)
        self.pages_status.setText(status)
        self.pages_status.setToolTip(tooltip)
        self._set_status_state(state)
        if reset_position:
            current = context.current_page - 1
            self._position = self._pages.index(current) if current in self._pages else 0
        self._position = min(self._position, max(len(self._pages) - 1, 0))
        self._update_print_enabled()

    def _set_status_state(self, state: str) -> None:
        if self.pages_status.property("state") != state:
            self.pages_status.setProperty("state", state)
            style = self.pages_status.style()
            style.unpolish(self.pages_status)
            style.polish(self.pages_status)

    def _update_print_enabled(self) -> None:
        self.print_button.setEnabled(self._printer is not None and bool(self._pages))

    # -- impresora ------------------------------------------------------------------------

    def _on_printer_changed(self, _index: int) -> None:
        self._printer = self._create_printer(self.printer_combo.currentText())
        self._update_print_enabled()
        self.refresh_preview()

    def open_system_options(self) -> None:
        """Opciones del controlador (bandeja, doble cara, calidad) y sincroniza lo que cambie."""
        printer = self._printer
        if printer is None or not self._system_options(printer, self):
            return
        name = printer.printerName()
        index = self.printer_combo.findText(name)
        if index >= 0 and index != self.printer_combo.currentIndex():
            self.printer_combo.blockSignals(True)
            self.printer_combo.setCurrentIndex(index)
            self.printer_combo.blockSignals(False)
        self.copies_spin.setValue(max(MIN_COPIES, min(MAX_COPIES, printer.copyCount())))
        gray = printer.colorMode() == QPrinter.ColorMode.GrayScale
        self.color_combo.setCurrentIndex(self.color_combo.findData(PrintColor.GRAYSCALE if gray else PrintColor.COLOR))
        self.refresh_preview()

    # -- vista previa ---------------------------------------------------------------------

    def go_to_preview(self, position: int) -> None:
        if 0 <= position < len(self._pages):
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
        printer = self._printer
        if printer is None:
            self.preview.show_message(strings_es.Print.PREVIEW_NO_PRINTER)
            return
        index = self.preview_page
        if index is None:
            self.preview.show_message(strings_es.Print.PREVIEW_NO_PAGES)
            return
        try:
            image = self._preview_image(index)
            width, height = self._displayed_size(index)
            sheet = self._sheet_for(printer, width, height)
        except Exception as error:  # la vista previa nunca impide imprimir
            _LOGGER.warning("No se pudo mostrar la vista previa (%s)", type(error).__name__)
            self.preview.show_message(strings_es.Print.PREVIEW_FAILED)
            return
        if self._color() is PrintColor.GRAYSCALE:
            image = image.convertToFormat(QImage.Format.Format_Grayscale8)
        self.preview.show_page(sheet, image)

    def _update_navigation(self) -> None:
        count = len(self._pages)
        self.previous_button.setEnabled(self._position > 0)
        self.next_button.setEnabled(self._position < count - 1)
        if count:
            self.position_label.setText(
                strings_es.Print.PREVIEW_POSITION.format(
                    position=self._position + 1, count=count, page=self._pages[self._position] + 1
                )
            )
        else:
            self.position_label.setText("")

    def _ensure_handle(self) -> PdfDocumentHandle:
        if self._handle is None:
            self._handle = self._context.engine.open(self._context.path)
        return self._handle

    def _displayed_size(self, index: int) -> tuple[float, float]:
        width, height = self._context.engine.page_size_pt(self._ensure_handle(), index)
        return displayed_size_pt(width, height, self._context.rotations.get(index, 0))

    def _preview_image(self, index: int) -> QImage:
        """Página a ~120 DPI con su giro sin guardar; solo se renderiza si cambió de página."""
        if self._cached is not None and self._cached[0] == index:
            return self._cached[1]
        width, height = self._displayed_size(index)
        dpi = safe_print_dpi(PREVIEW_DPI, width, height)
        rendered = self._context.engine.render_page(
            self._ensure_handle(), index, zoom_key_for_dpi(dpi)
        )
        image = page_image(rendered, self._context.rotations.get(index, 0))
        self._cached = (index, image)
        return image

    def _sheet_for(self, printer: QPrinter, width: float, height: float) -> SheetGeometry:
        """Hoja de la impresora con la orientación que tendrá esta página al imprimirse."""
        layout = QPageLayout(printer.pageLayout())
        landscape = sheet_is_landscape(self._orientation(), width, height)
        layout.setOrientation(
            QPageLayout.Orientation.Landscape if landscape else QPageLayout.Orientation.Portrait
        )
        full = layout.fullRect(QPageLayout.Unit.Point)
        return SheetGeometry(full.width(), full.height(), layout.paintRect(QPageLayout.Unit.Point))

    # -- cierre ---------------------------------------------------------------------------

    def close_resources(self) -> None:
        self._debounce.stop()
        handle, self._handle = self._handle, None
        self._cached = None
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
