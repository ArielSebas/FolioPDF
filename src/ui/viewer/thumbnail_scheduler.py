"""Hilo único de miniaturas con un manejador del documento propio y una cola priorizada.

El manejador se abre una sola vez por documento, en el hilo de trabajo, y es exclusivo de este
hilo (nunca se comparte con el visor). Se cierra en el propio hilo al cerrar el documento, al
abrir otro y en ``shutdown``. Cada ``request`` reemplaza la cola completa: lo que salió de la
ventana visible sin renderizarse se descarta y puede volver a pedirse si la persona regresa.
El hilo nunca toca Qt: deja cada resultado en un ``UiDispatcher``.
"""
from __future__ import annotations

import logging
import threading
import time
from collections import deque
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Final, Protocol

from PySide6.QtCore import QObject, QThreadPool

from application.ports.pdf_engine import PdfDocumentHandle, PdfEnginePort, RenderedPage
from ui.workers.thread_priority import use_low_priority
from ui.workers.ui_dispatcher import DispatchedTask, UiDispatcher

_LOGGER = logging.getLogger("foliopdf.ui.thumbnails")

SHUTDOWN_WAIT_MS: Final = 5000
YIELD_INTERVAL_S: Final = 0.004
"""Pausa tras cada miniatura mientras quedan más en cola: ``get_pixmap`` retiene el GIL, y esta
espera se lo devuelve al hilo de la interfaz entre una miniatura y la siguiente."""

Deliver = Callable[[int, int, RenderedPage | None], None]
"""``(generación, página, resultado)``, siempre en el hilo de la interfaz."""


class GenerationSource(Protocol):
    @property
    def value(self) -> int: ...


class ThumbnailScheduler(QObject):
    """``generation`` es compartida con el panel: al cambiar (otro documento, cierre) los
    trabajos pendientes se descartan sin renderizar y sus resultados no se entregan."""

    def __init__(
        self,
        engine: PdfEnginePort,
        generation: GenerationSource,
        deliver: Deliver,
        parent: QObject | None = None,
        *,
        yield_interval_s: float = YIELD_INTERVAL_S,
        zoom_resolver: Callable[[float], int] | None = None,
    ) -> None:
        """Con ``zoom_resolver`` (ancho de página en puntos -> zoom_key), los trabajos con
        ``zoom_key <= 0`` calculan su zoom en el hilo con el tamaño real de cada página."""
        super().__init__(parent)
        self._zoom_resolver = zoom_resolver
        self._yield_interval_s = yield_interval_s
        self._sleep: Callable[[float], None] = time.sleep  # inyectable en pruebas
        self._engine = engine
        self._generation = generation
        self._deliver = deliver
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        use_low_priority(self._pool)  # la interfaz siempre tiene preferencia sobre el render
        self._dispatcher = UiDispatcher(parent=self)
        self._lock = threading.Lock()
        self._pending: deque[tuple[int, int, int]] = deque()  # (generación, página, zoom_key)
        self._rendered: set[int] = set()  # páginas ya renderizadas de la generación vigente
        self._running = False
        self._handle: PdfDocumentHandle | None = None  # solo se toca desde el hilo del pool
        self._handle_generation = -1
        self.open_count = 0  # veces que se abrió el documento (para pruebas)

    # -- interfaz (hilo de la interfaz) ------------------------------------------------------------

    def open(self, path: Path) -> None:
        """Abre ``path`` en el hilo de trabajo para la generación vigente."""
        generation = self._generation.value
        with self._lock:
            self._pending.clear()
            self._rendered.clear()
        self._start(lambda: self._do_open(path, generation))

    def request(self, jobs: Sequence[tuple[int, int]]) -> None:
        """Reemplaza la cola por ``jobs`` (página, zoom_key) en orden de prioridad."""
        generation = self._generation.value
        with self._lock:
            self._pending = deque((generation, page, key) for page, key in jobs)
            need_runner = bool(self._pending) and not self._running
            if need_runner:
                self._running = True
        if need_runner:
            self._start(self._run_queue)

    def pending_pages(self) -> list[int]:
        """Páginas en cola ahora, en orden de prioridad (pruebas y diagnóstico)."""
        with self._lock:
            return [page for _gen, page, _key in self._pending]

    def close(self) -> None:
        """Vacía la cola y cierra el documento en el hilo de trabajo."""
        with self._lock:
            self._pending.clear()
            self._rendered.clear()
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

    def wait_idle(self, timeout_ms: int = SHUTDOWN_WAIT_MS) -> bool:
        """Espera a que el hilo termine lo encolado y entrega los resultados (pruebas)."""
        finished = self._pool.waitForDone(timeout_ms)
        self._dispatcher.flush()
        return finished

    def _start(self, work: Callable[[], None]) -> None:
        self._dispatcher.begin()
        self._pool.start(DispatchedTask(work, self._dispatcher))

    # -- se ejecutan en el hilo de trabajo -------------------------------------------------------------

    def _close_handle(self) -> None:
        handle, self._handle = self._handle, None
        self._handle_generation = -1
        if handle is not None:
            try:
                handle.close()
            except Exception:  # noqa: BLE001 - cerrar nunca debe romper el hilo
                _LOGGER.warning("No se pudo cerrar el documento de las miniaturas")

    def _do_open(self, path: Path, generation: int) -> None:
        self._close_handle()
        if generation != self._generation.value:
            return
        try:
            handle = self._engine.open(path)
        except Exception:  # noqa: BLE001
            _LOGGER.warning("No se pudieron cargar las miniaturas")
            return  # sin manejador: cada página pedida se entrega como fallida
        if generation != self._generation.value:
            handle.close()
            return
        self._handle = handle
        self._handle_generation = generation
        self.open_count += 1

    def _next_job(self) -> tuple[int, int, int] | None:
        with self._lock:
            while self._pending:
                generation, page, key = self._pending.popleft()
                if generation != self._generation.value or page in self._rendered:
                    continue  # obsoleto o ya hecho: no se repite
                self._rendered.add(page)
                return generation, page, key
            self._running = False
            return None

    def _run_queue(self) -> None:
        while True:
            job = self._next_job()
            if job is None:
                return
            generation, page, zoom_key = job
            handle = self._handle if self._handle_generation == generation else None
            result: RenderedPage | None = None
            if handle is not None:
                try:
                    if zoom_key <= 0 and self._zoom_resolver is not None:
                        zoom_key = self._zoom_resolver(self._engine.page_size_pt(handle, page)[0])
                    result = self._engine.render_page(handle, page, zoom_key)
                except Exception:  # noqa: BLE001
                    result = None
            self._post(generation, page, result)
            if self._yield_interval_s > 0 and self.pending_pages():
                self._sleep(self._yield_interval_s)  # cede el GIL antes de la siguiente

    def _post(self, generation: int, page: int, result: RenderedPage | None) -> None:
        self._dispatcher.post(lambda: self._deliver(generation, page, result))
