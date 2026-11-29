"""Trabajo de impresión: una página por turno del bucle de eventos, con cancelación inmediata.

Qt exige pintar en un ``QPrinter`` desde el hilo de la interfaz. Para no congelar la ventana el
trabajo renderiza e imprime una página por cada vuelta de un ``QTimer`` de 0 ms y, además,
atiende los eventos pendientes antes de renderizar y antes de pintar cada página, de modo que
el clic en «Cancelar» responde enseguida aunque una página tarde.

Cancelar (o fallar) a media impresión no deja salida parcial:
1. se llama a ``printer.abort()`` (efectivo en los motores de PDF y de CUPS);
2. en Windows ese método no hace nada, y ``painter.end()`` cerraría el documento con
   ``EndDoc`` enviando lo ya pintado. Por eso se elimina antes el trabajo propio de la cola de
   impresión (``spooler``), y recién después se termina el pintor;
3. si la salida era un archivo que no existía al empezar, se borra.

Decisión sobre giros pendientes: se imprime con el giro que se ve en pantalla (vista previa
sin guardar), para que el papel coincida con lo que la persona está viendo.

Los registros no incluyen rutas, nombres de archivo ni de impresora.
"""
from __future__ import annotations

import logging
from collections.abc import Mapping
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QEventLoop, QObject, QRectF, QTimer, Signal
from PySide6.QtGui import QPageLayout, QPainter
from PySide6.QtPrintSupport import QPrinter

from application.messages_es import MessageCatalog
from application.ports.pdf_engine import PdfDocumentHandle, PdfEnginePort
from domain.errors import FolioError
from domain.printing import (
    PrintColor,
    PrintSettings,
    displayed_size_pt,
    expand_copies,
    fit_centered,
    safe_print_dpi,
    sheet_is_landscape,
    zoom_key_for_dpi,
)
from ui import strings_es
from ui.printing import spooler
from ui.printing.page_image import page_image

_LOGGER = logging.getLogger("foliopdf.ui.print")
_EVENTS_BUDGET_MS = 15


class _PrinterError(Exception):
    """La impresora no acepta el trabajo (no se pudo abrir, pasar de hoja, etc.)."""


class PrintJob(QObject):
    """Imprime ``settings.pages`` (índices base 0) de ``source`` en ``printer``.

    Señales (exactamente una de las tres finales por trabajo):
    ``completed()``, ``cancelled()`` y ``failed(str)`` con un mensaje humano en español.
    """

    progress = Signal(int, int)  # hojas ya impresas, total (con copias)
    completed = Signal()
    cancelled = Signal()
    failed = Signal(str)

    def __init__(
        self,
        engine: PdfEnginePort,
        source: Path,
        printer: QPrinter,
        settings: PrintSettings,
        rotations: Mapping[int, int] | None = None,
        catalog: MessageCatalog | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._engine = engine
        self._source = source
        self._printer = printer
        self._settings = settings
        self._rotations = dict(rotations or {})
        self._catalog = catalog if catalog is not None else MessageCatalog()
        self._sequence: tuple[int, ...] = ()
        self._handle: PdfDocumentHandle | None = None
        self._painter = QPainter()
        self._position = 0
        self._finished = False
        self._in_step = False
        self._cancel_requested = False
        self._silent = False
        self._output: Path | None = None
        self._output_existed = False
        self._printer_name = ""
        self._doc_name = ""
        self._jobs_before: frozenset[int] = frozenset()
        self._timer = QTimer(self)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self.step)

    @property
    def is_finished(self) -> bool:
        return self._finished

    @property
    def total(self) -> int:
        return len(self._sequence)

    # -- ciclo de vida --------------------------------------------------------------------

    def start(self) -> None:
        """Abre el documento y la impresora; las páginas se imprimen con ``step``."""
        if self._finished:
            return
        self._sequence = self._plan_sequence()
        self._remember_output()
        try:
            self._handle = self._engine.open(self._source)
            width, height = self._displayed_size(self._sequence[0])
            self._apply_orientation(width, height)
            self._printer.setColorMode(
                QPrinter.ColorMode.GrayScale
                if self._settings.color is PrintColor.GRAYSCALE
                else QPrinter.ColorMode.Color
            )
            self._jobs_before = spooler.snapshot_job_ids(self._printer_name)
            if not self._painter.begin(self._printer):
                raise _PrinterError
        except _PrinterError:
            self._fail(strings_es.Print.PRINTER_UNAVAILABLE)
            return
        except FolioError as error:
            self._fail(self._catalog.message_for(error))
            return
        except Exception as error:
            _LOGGER.warning("No se pudo iniciar la impresión (%s)", type(error).__name__)
            self._fail(strings_es.Print.PRINTER_UNAVAILABLE)
            return
        self._timer.start()

    def step(self) -> None:
        """Imprime la siguiente página (lo llama el temporizador; público para las pruebas)."""
        if self._finished or self._in_step:
            return
        self._in_step = True
        try:
            self._print_next()
        finally:
            self._in_step = False
        if self._cancel_requested and not self._finished:
            self._abort(silent=self._silent)

    def cancel(self) -> None:
        """Detiene el trabajo y no deja salida parcial. Dentro de una página, se aplica al
        terminar de atender los eventos de esa página (no se corta a mitad de un dibujo)."""
        self._request_stop(silent=False)

    def shutdown(self) -> None:
        """Cierre de la ventana: cancela sin avisar a nadie."""
        self._request_stop(silent=True)

    # -- planificación --------------------------------------------------------------------

    def _plan_sequence(self) -> tuple[int, ...]:
        """Páginas por imprimir; si la impresora no hace copias, se repiten aquí."""
        copies = self._settings.copies
        if self._printer.supportsMultipleCopies():
            self._printer.setCopyCount(copies)
            return tuple(self._settings.pages)
        self._printer.setCopyCount(1)
        return expand_copies(self._settings.pages, copies)

    def _remember_output(self) -> None:
        name = self._printer.outputFileName()
        if name:
            self._output = Path(name)
            self._output_existed = self._output.exists()
        self._printer_name = self._printer.printerName()
        self._doc_name = self._printer.docName()

    # -- páginas --------------------------------------------------------------------------

    def _displayed_size(self, page_index: int) -> tuple[float, float]:
        assert self._handle is not None
        width, height = self._engine.page_size_pt(self._handle, page_index)
        return displayed_size_pt(width, height, self._rotations.get(page_index, 0))

    def _apply_orientation(self, width: float, height: float) -> None:
        """Hoja horizontal o vertical: la elegida, o la que pide cada página en automático."""
        wanted = (
            QPageLayout.Orientation.Landscape
            if sheet_is_landscape(self._settings.orientation, width, height)
            else QPageLayout.Orientation.Portrait
        )
        if self._printer.pageLayout().orientation() != wanted:
            self._printer.setPageOrientation(wanted)

    def _pump_events(self) -> bool:
        """Atiende clics (p. ej. «Cancelar»). Devuelve ``True`` si hay que detenerse."""
        QCoreApplication.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, _EVENTS_BUDGET_MS)
        return self._cancel_requested

    def _print_next(self) -> None:
        if self._cancel_requested:
            return
        try:
            if not self._print_page(self._position):
                return
        except _PrinterError:
            self._fail(strings_es.Print.PRINTER_UNAVAILABLE)
            return
        except FolioError as error:
            self._fail(self._catalog.message_for(error))
            return
        except Exception as error:
            _LOGGER.warning("Falló la impresión de una página (%s)", type(error).__name__)
            self._fail(strings_es.Print.PRINT_FAILED)
            return
        self._position += 1
        self.progress.emit(self._position, len(self._sequence))
        if self._position >= len(self._sequence):
            self._close_resources()
            self.completed.emit()

    def _print_page(self, position: int) -> bool:
        """Imprime una página. ``False`` si se pidió cancelar antes de pintarla."""
        assert self._handle is not None
        if self._pump_events():
            return False
        index = self._sequence[position]
        angle = self._rotations.get(index, 0)
        width_pt, height_pt = self._displayed_size(index)
        dpi = safe_print_dpi(self._printer.resolution(), width_pt, height_pt)
        rendered = self._engine.render_page(self._handle, index, zoom_key_for_dpi(dpi))
        image = page_image(
            rendered, angle, grayscale=self._settings.color is PrintColor.GRAYSCALE
        )
        if self._pump_events():
            return False  # cancelado mientras se renderizaba: nada se manda a la impresora
        if position > 0:
            self._apply_orientation(width_pt, height_pt)
            if not self._printer.newPage():
                raise _PrinterError
        area = self._printer.pageRect(QPrinter.Unit.DevicePixel)
        x, y, width, height = fit_centered(image.width(), image.height(), area.width(), area.height())
        self._painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self._painter.drawImage(QRectF(x, y, width, height), image)
        return True

    # -- cierre ---------------------------------------------------------------------------

    def _request_stop(self, *, silent: bool) -> None:
        if self._finished:
            return
        if self._in_step:
            self._cancel_requested = True
            self._silent = self._silent or silent
            return
        self._abort(silent=silent)

    def _abort(self, *, silent: bool) -> None:
        """Cancelación: sin salida parcial. Emite ``cancelled`` salvo en el cierre de la app."""
        if self._finished:
            return
        self._close_resources(abort=True)
        if not silent:
            self.cancelled.emit()

    def _fail(self, message: str) -> None:
        if self._finished:
            return
        self._close_resources(abort=True)
        self.failed.emit(message)

    def _close_resources(self, *, abort: bool = False) -> None:
        """Idempotente: detiene el temporizador, termina el pintor y cierra el documento."""
        self._finished = True
        self._timer.stop()
        if self._painter.isActive():
            if abort:
                self._abort_printer()
            self._painter.end()
        if abort:
            self._remove_partial_output()
        handle, self._handle = self._handle, None
        if handle is not None:
            try:
                handle.close()
            except Exception as error:
                _LOGGER.warning("No se pudo cerrar el documento (%s)", type(error).__name__)

    def _abort_printer(self) -> None:
        """``abort()`` y, en Windows, borrar el trabajo de la cola antes de ``painter.end()``."""
        self._printer.abort()
        removed = spooler.delete_own_jobs(self._printer_name, self._doc_name, self._jobs_before)
        if removed:
            _LOGGER.info("Trabajo de impresión cancelado en la cola (%d)", removed)

    def _remove_partial_output(self) -> None:
        """Borra el archivo de salida parcial, solo si lo creó este trabajo."""
        output = self._output
        if output is None or self._output_existed:
            return
        try:
            output.unlink(missing_ok=True)
        except OSError as error:
            _LOGGER.warning("No se pudo borrar la salida parcial (%s)", type(error).__name__)
