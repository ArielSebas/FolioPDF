"""Hilo único de renderizado del visor, dueño del manejador del documento.

El hilo de renderizado nunca emite señales de Qt: deja cada resultado en un ``UiDispatcher``
y las señales ``opened``, ``open_failed`` y ``rendered`` se emiten desde el hilo de la interfaz.

Los renders esperan en una cola priorizada que drena un único trabajo: ``replace_queue`` la
reemplaza entera (al desplazarse rápido se descartan las páginas intermedias que ya salieron de
pantalla) y entre una página y la siguiente se cede el GIL, que ``get_pixmap`` no suelta.
"""
from __future__ import annotations

import logging
import threading
import time
from collections import deque
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Final

from PySide6.QtCore import QObject, QThreadPool, Signal

from application.ports.pdf_engine import PdfDocumentHandle, PdfEnginePort, RenderedPage
from ui.workers.thread_priority import use_low_priority
from ui.workers.ui_dispatcher import DispatchedTask, UiDispatcher

_LOGGER = logging.getLogger("foliopdf.ui.render")

SHUTDOWN_WAIT_MS: Final = 5000
YIELD_INTERVAL_S: Final = 0.003  # pausa tras cada página mientras quedan más en cola


def should_store(*, failed: bool, result_generation: int, current_generation: int) -> bool:
    """Un render solo entra en la caché si no falló y su generación sigue vigente (req. 13.9)."""
    return not failed and result_generation == current_generation


class RenderScheduler(QObject):
    """Todas las llamadas al motor ocurren en un ``QThreadPool`` de un solo hilo.

    ``generation`` identifica el estado del visor (zoom y documento): los trabajos de una
    generación anterior se descartan sin renderizar y sus resultados no deben guardarse.
    Debe crearse y usarse desde el hilo de la interfaz.
    """

    opened = Signal(int, list)  # token de apertura, tamaños de página en puntos [(ancho, alto)]
    open_failed = Signal(int, object)  # token de apertura, excepción
    rendered = Signal(int, int, int, object)  # página, zoom_key, generación, RenderedPage | None

    def __init__(
        self,
        engine: PdfEnginePort,
        parent: QObject | None = None,
        *,
        yield_interval_s: float = YIELD_INTERVAL_S,
    ) -> None:
        super().__init__(parent)
        self._engine = engine
        self._yield_interval_s = yield_interval_s
        self._sleep: Callable[[float], None] = time.sleep  # inyectable en pruebas
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        use_low_priority(self._pool)  # la interfaz siempre tiene preferencia sobre el render
        self._dispatcher = UiDispatcher(parent=self)
        self._lock = threading.Lock()
        self._queue: deque[tuple[int, int, int]] = deque()  # (página, zoom_key, generación)
        self._inflight: tuple[int, int, int] | None = None  # el render en curso
        self._draining = False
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
            self._queue.clear()
            return self._generation

    def open(self, path: Path) -> int:
        """Abre ``path`` en el hilo de render y emite ``opened``. Devuelve el token de apertura."""
        with self._lock:
            self._generation += 1
            self._open_token += 1
            self._queue.clear()
            token = self._open_token
        self._start(lambda: self._do_open(path, token))
        return token

    def submit(self, page_index: int, zoom_key: int, generation: int) -> None:
        """Añade un render al final de la cola y arranca el drenado si no estaba corriendo."""
        with self._lock:
            self._queue.append((page_index, zoom_key, generation))
        self._ensure_draining()

    def replace_queue(self, jobs: Sequence[tuple[int, int, int]]) -> None:
        """Reemplaza los renders aún no iniciados por ``jobs`` ``(página, zoom_key, generación)``,
        en orden de prioridad. Lo que salió de la lista se descarta; el render en curso no se
        repite aunque aparezca en ``jobs``."""
        with self._lock:
            inflight = self._inflight
            self._queue = deque(job for job in jobs if job != inflight)
        self._ensure_draining()

    def pending_pages(self) -> list[int]:
        """Páginas en cola ahora, en orden de prioridad (pruebas y diagnóstico)."""
        with self._lock:
            return [page for page, _key, _generation in self._queue]

    def close(self) -> None:
        """Invalida todo y cierra el documento en el hilo de render."""
        with self._lock:
            self._generation += 1
            self._open_token += 1
            self._queue.clear()
        self._start(self._close_handle)

    def shutdown(self) -> bool:
        """Cierra el documento y espera a que el hilo termine. ``True`` si terminó a tiempo."""
        self.close()
        finished = self._pool.waitForDone(SHUTDOWN_WAIT_MS)
        self._dispatcher.flush()
        return finished

    def flush(self) -> None:
        """Entrega ya los resultados pendientes (útil en pruebas)."""
        self._dispatcher.flush()

    def _start(self, work: Callable[[], None]) -> None:
        self._dispatcher.begin()
        self._pool.start(DispatchedTask(work, self._dispatcher))

    def _ensure_draining(self) -> None:
        with self._lock:
            if self._draining or not self._queue:
                return
            self._draining = True
        self._start(self._drain_queue)

    # -- se ejecutan en el hilo de render ---------------------------------------------------

    def _close_handle(self) -> None:
        handle, self._handle = self._handle, None
        if handle is not None:
            handle.close()

    def _current_open_token(self) -> int:
        with self._lock:
            return self._open_token

    def _post_open_failed(self, token: int, error: Exception) -> None:
        self._dispatcher.post(lambda: self.open_failed.emit(token, error))

    def _do_open(self, path: Path, token: int) -> None:
        self._close_handle()
        if token != self._current_open_token():
            return
        try:
            handle = self._engine.open(path)
        except Exception as error:
            self._post_open_failed(token, error)
            return
        try:
            sizes = [
                self._engine.page_size_pt(handle, index) for index in range(handle.info.page_count)
            ]
        except Exception as error:
            handle.close()
            self._post_open_failed(token, error)
            return
        if token != self._current_open_token():
            handle.close()
            return
        self._handle = handle
        self._dispatcher.post(lambda: self.opened.emit(token, sizes))

    def _next_job(self) -> tuple[int, int, int] | None:
        with self._lock:
            while self._queue:
                job = self._queue.popleft()
                if job[2] == self._generation:
                    self._inflight = job
                    return job
                # generación vieja: ni se renderiza ni se avisa
            self._inflight = None
            self._draining = False
            return None

    def _drain_queue(self) -> None:
        while True:
            job = self._next_job()
            if job is None:
                return
            self._do_render(*job)
            with self._lock:
                self._inflight = None
                more = bool(self._queue)
            if more and self._yield_interval_s > 0:
                self._sleep(self._yield_interval_s)  # devuelve el GIL a la interfaz

    def _do_render(self, page_index: int, zoom_key: int, generation: int) -> None:
        if generation != self.generation:
            return  # trabajo obsoleto: ni se renderiza ni se avisa
        handle = self._handle
        result: RenderedPage | None = None
        if handle is not None:
            try:
                result = self._engine.render_page(handle, page_index, zoom_key)
            except Exception:
                _LOGGER.warning("No se pudo renderizar la página %d", page_index + 1)
        self._dispatcher.post(
            lambda: self.rendered.emit(page_index, zoom_key, generation, result)
        )
