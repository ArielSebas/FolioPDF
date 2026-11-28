"""Búsqueda de texto e índice en segundo plano, con cancelación y resultados vigentes.

Cada tarea abre su propio manejador del PDF (los manejadores no se comparten entre hilos). Los
workers no emiten señales de Qt: dejan el resultado en un ``UiDispatcher`` y las señales salen
desde el hilo de la interfaz. Un resultado de una consulta anterior se descarta.
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from typing import Final

from PySide6.QtCore import QObject, QThreadPool, Signal

from application.cancellation import ThreadingCancellationToken
from application.use_cases.search_document import ReadDocumentToc, SearchDocument
from domain.errors import OperationCancelledError
from ui.workers.ui_dispatcher import DispatchedTask, UiDispatcher

_LOGGER = logging.getLogger("foliopdf.ui.text")

SHUTDOWN_WAIT_MS: Final = 5000


class DocumentTextService(QObject):
    """Debe crearse y usarse desde el hilo de la interfaz."""

    search_finished = Signal(int, object)  # token, SearchResult
    search_failed = Signal(int)  # token
    toc_loaded = Signal(int, object)  # token, tuple[TocEntry, ...]

    def __init__(
        self,
        searcher: SearchDocument,
        toc_reader: ReadDocumentToc,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._searcher = searcher
        self._toc_reader = toc_reader
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(2)  # una búsqueda y una lectura de índice a la vez
        self._dispatcher = UiDispatcher(parent=self)
        self._search_token = 0
        self._toc_token = 0
        self._cancel: ThreadingCancellationToken | None = None

    def search(self, path: Path, query: str) -> int:
        """Cancela la búsqueda anterior y lanza otra. Devuelve su token."""
        self.cancel_search()
        self._search_token += 1
        token = self._search_token
        cancel = ThreadingCancellationToken()
        self._cancel = cancel

        def work() -> None:
            try:
                result = self._searcher.execute(path, query, cancel)
            except OperationCancelledError:
                return
            except Exception:
                _LOGGER.warning("No se pudo buscar en el documento")
                self._dispatcher.post(lambda: self._deliver_failure(token))
                return
            self._dispatcher.post(lambda: self._deliver_search(token, result))

        self._start(work)
        return token

    def load_toc(self, path: Path) -> int:
        """Lee el índice del PDF. Un resultado anterior queda obsoleto. Devuelve su token."""
        self._toc_token += 1
        token = self._toc_token

        def work() -> None:
            try:
                entries = self._toc_reader.execute(path)
            except Exception:
                _LOGGER.warning("No se pudo leer el índice del documento")
                entries = ()
            self._dispatcher.post(lambda: self._deliver_toc(token, entries))

        self._start(work)
        return token

    def cancel_search(self) -> None:
        """Detiene la búsqueda en curso y descarta su resultado."""
        self._search_token += 1
        cancel, self._cancel = self._cancel, None
        if cancel is not None:
            cancel.cancel()

    def invalidate(self) -> None:
        """Descarta todo lo pendiente (búsqueda e índice), por ejemplo al cambiar de PDF."""
        self.cancel_search()
        self._toc_token += 1

    def shutdown(self) -> bool:
        """Cancela y espera a que terminen los hilos. ``True`` si terminaron a tiempo."""
        self.invalidate()
        finished = self._pool.waitForDone(SHUTDOWN_WAIT_MS)
        self._dispatcher.flush()
        return finished

    def flush(self) -> None:
        """Entrega ya los resultados pendientes (útil en pruebas)."""
        self._dispatcher.flush()

    def _start(self, work: Callable[[], None]) -> None:
        self._dispatcher.begin()
        self._pool.start(DispatchedTask(work, self._dispatcher))

    def _deliver_search(self, token: int, result: object) -> None:
        if token == self._search_token:
            self.search_finished.emit(token, result)

    def _deliver_failure(self, token: int) -> None:
        if token == self._search_token:
            self.search_failed.emit(token)

    def _deliver_toc(self, token: int, entries: object) -> None:
        if token == self._toc_token:
            self.toc_loaded.emit(token, entries)
