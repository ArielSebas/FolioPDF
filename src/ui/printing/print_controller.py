"""Orquesta «Imprimir»: diálogo propio con vista previa, progreso y cancelación."""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Protocol

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QWidget

from application.messages_es import MessageCatalog
from application.ports.pdf_engine import PdfEnginePort
from domain.errors import UnexpectedError
from domain.progress import ProgressUpdate
from ui import strings_es
from ui.printing.print_dialog import (
    PrintContext,
    PrintDialogRunner,
    PrinterCatalog,
    PrintRequest,
    SystemPrinterCatalog,
    run_print_dialog,
)
from ui.printing.print_job import PrintJob
from ui.viewer.viewer_widget import ViewerWidget
from ui.widgets.progress_panel import ProgressPanel

_LOGGER = logging.getLogger("foliopdf.ui.print")


class PrintHost(Protocol):
    """Lo que el controlador necesita de la ventana principal."""

    viewer: ViewerWidget | None
    progress_panel: ProgressPanel

    @property
    def document_path(self) -> Path | None: ...

    @property
    def total_pages(self) -> int: ...

    def show_message(self, text: str) -> None: ...

    def begin_progress(self, stage: str | None = None) -> None: ...

    def end_progress(self) -> None: ...

    def set_operation_running(self, running: bool) -> None: ...


class PrintController(QObject):
    """Un solo trabajo de impresión a la vez; bloquea las herramientas mientras dura."""

    def __init__(
        self,
        host: PrintHost,
        engine: PdfEnginePort | None,
        catalog: MessageCatalog,
        *,
        parent_widget: QWidget | None = None,
        run_dialog: PrintDialogRunner | None = None,
        printer_catalog: PrinterCatalog | None = None,
    ) -> None:
        super().__init__(parent_widget)
        self._host = host
        self._engine = engine
        self._catalog = catalog
        self._parent_widget = parent_widget
        self._printers = printer_catalog if printer_catalog is not None else SystemPrinterCatalog()
        self._run_dialog: PrintDialogRunner = (
            run_dialog if run_dialog is not None else self._default_run_dialog
        )
        self._job: PrintJob | None = None

    @property
    def is_printing(self) -> bool:
        return self._job is not None

    def _default_run_dialog(self, context: PrintContext) -> PrintRequest | None:
        return run_print_dialog(context, self._printers)

    def start(self) -> bool:
        """Abre el diálogo y, si se confirma, empieza a imprimir. Cancelar no hace nada."""
        host = self._host
        path = host.document_path
        if self._job is not None or path is None:
            return False
        engine = self._engine
        if engine is None:
            host.show_message(self._catalog.message_for(UnexpectedError()))
            return False
        viewer = host.viewer
        rotations = viewer.rotation_preview if viewer is not None else {}
        context = PrintContext(
            engine=engine,
            path=path,
            total_pages=host.total_pages,
            current_page=viewer.current_page if viewer is not None else 1,
            rotations=rotations,
            catalog=self._catalog,
            parent=self._parent_widget,
        )
        try:
            request = self._run_dialog(context)
        except Exception as error:
            _LOGGER.warning("Falló el diálogo de impresión (%s)", type(error).__name__)
            host.show_message(strings_es.Print.PRINTER_UNAVAILABLE)
            return False
        if request is None:
            return False
        printer = request.printer
        printer.setDocName(path.name)  # solo el nombre del archivo, nunca la ruta completa
        printer.setCreator(strings_es.APP_NAME)
        self._launch(PrintJob(engine, path, printer, request.settings, rotations, self._catalog, self))
        return True

    def _launch(self, job: PrintJob) -> None:
        host = self._host
        self._job = job
        job.progress.connect(self._on_progress)
        job.completed.connect(self._on_done)
        job.cancelled.connect(self._on_done)
        job.failed.connect(self._on_failed)
        host.set_operation_running(True)
        host.begin_progress(strings_es.Print.STAGE)
        host.progress_panel.cancel_requested.connect(job.cancel)
        job.start()

    def shutdown(self) -> None:
        """Cierre de la ventana: cancela el trabajo en curso sin mostrar nada."""
        job = self._job
        if job is not None:
            job.shutdown()
            self._release(job)

    # -- eventos del trabajo --------------------------------------------------------------

    def _on_progress(self, done: int, total: int) -> None:
        stage = strings_es.Print.STAGE
        self._host.progress_panel.update_progress(ProgressUpdate.of(done, total, stage, done, total))

    def _on_done(self) -> None:
        job = self._job
        if job is not None:
            self._release(job)

    def _on_failed(self, message: str) -> None:
        job = self._job
        if job is not None:
            self._release(job)
        self._host.show_message(message)

    def _release(self, job: PrintJob) -> None:
        panel = self._host.progress_panel
        try:
            panel.cancel_requested.disconnect(job.cancel)
        except (RuntimeError, TypeError):
            pass  # ya desconectado
        self._job = None
        self._host.end_progress()
        self._host.set_operation_running(False)
        job.deleteLater()

