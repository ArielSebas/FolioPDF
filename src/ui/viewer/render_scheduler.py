"""Hilo único de renderizado del visor, dueño del manejador del documento."""
from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Final

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from application.ports.pdf_engine import PdfDocumentHandle, PdfEnginePort

_LOGGER = logging.getLogger(__name__)

SHUTDOWN_WAIT_MS: Final = 5000


def should_store(*, failed: bool, result_generation: int, current_generation: int) -> bool:
    """Un render solo entra en la caché si no falló y su generación sigue vigente (req. 13.9)."""
    return not failed and result_generation == current_generation


class _Task(QRunnable):
    def __init__(self, action: Callable[[], None]) -> None:
        super().__init__()
        self._action = action

    def run(self) -> None:
        try:
            self._action()
        except Exception:  # un fallo de una tarea nunca debe tumbar el hilo de renderizado
            _LOGGER.exception("Fallo inesperado en el hilo de renderizado")


class RenderScheduler(QObject):
    """Todas las llamadas al motor ocurren en un ``QThreadPool`` de un solo hilo.

    ``generation`` identifica el estado del visor (zoom y documento): los trabajos de una
    generación anterior se descartan sin renderizar y sus resultados no deben guardarse.
    """

    opened = Signal(int, list)  # token de apertura, tamaños de página en puntos [(ancho, alto)]
    open_failed = Signal(int, object)  # token de apertura, excepción
    rendered = Signal(int, int, int, object)  # página, zoom_key, generación, RenderedPage | None

    def __init__(self, engine: PdfEnginePort, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._engine = engine
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._lock = threading.Lock()
        self._generation = 0
        self._open_token = 0
        self._handle: PdfDocumentHandle | None = None  # solo se toca desde el hilo del pool

    @property
    def generation(self) -> int:
        with self._lock:
            return self._generation

    def bump_generation(self) -> int:
        """Invalida los trabajos pendientes (por ejemplo, al cambiar el zoom)."""
        with self._lock:
            self._generation += 1
            return self._generation

    def open(self, path: Path) -> int:
        """Abre ``path`` en el hilo de render y emite ``opened``. Devuelve el token de apertura."""
        with self._lock:
            self._generation += 1
            self._open_token += 1
            token = self._open_token
        self._pool.start(_Task(lambda: self._do_open(path, token)))
        return token

    def submit(self, page_index: int, zoom_key: int, generation: int) -> None:
        self._pool.start(_Task(lambda: self._do_render(page_index, zoom_key, generation)))

    def close(self) -> None:
        """Invalida todo y cierra el documento en el hilo de render."""
        with self._lock:
            self._generation += 1
            self._open_token += 1
        self._pool.start(_Task(self._close_handle))

    def shutdown(self) -> bool:
        """Cierra el documento y espera a que el hilo termine. ``True`` si terminó a tiempo."""
        self.close()
        return self._pool.waitForDone(SHUTDOWN_WAIT_MS)

    # -- se ejecutan en el hilo de render ---------------------------------------------------

    def _close_handle(self) -> None:
        handle, self._handle = self._handle, None
        if handle is not None:
            handle.close()

    def _current_open_token(self) -> int:
        with self._lock:
            return self._open_token

    def _do_open(self, path: Path, token: int) -> None:
        self._close_handle()
        if token != self._current_open_token():
            return
        try:
            handle = self._engine.open(path)
        except Exception as error:
            self.open_failed.emit(token, error)
            return
        try:
            sizes = [
                self._engine.page_size_pt(handle, index) for index in range(handle.info.page_count)
            ]
        except Exception as error:
            handle.close()
            self.open_failed.emit(token, error)
            return
        if token != self._current_open_token():
            handle.close()
            return
        self._handle = handle
        self.opened.emit(token, sizes)

    def _do_render(self, page_index: int, zoom_key: int, generation: int) -> None:
        if generation != self.generation:
            return  # trabajo obsoleto: ni se renderiza ni se avisa
        handle = self._handle
        result = None
        if handle is not None:
            try:
                result = self._engine.render_page(handle, page_index, zoom_key)
            except Exception:
                _LOGGER.warning("No se pudo renderizar la página %d", page_index + 1)
        self.rendered.emit(page_index, zoom_key, generation, result)
