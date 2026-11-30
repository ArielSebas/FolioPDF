"""Miniaturas de la página 1 de los archivos recientes, generadas en segundo plano.

Un solo hilo de trabajo, con su propio manejador del PDF, y el resultado vuelve al hilo de la
interfaz por el ``UiDispatcher``. Cualquier fallo (archivo ausente, dañado, con contraseña o
demasiado grande) entrega ``None``: la tarjeta conserva su ícono PDF. Un PDF protegido nunca
muestra miniatura, ni siquiera abierto con su contraseña. No se registran rutas.
"""
from __future__ import annotations

import logging
import threading
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path
from typing import Final

from PySide6.QtCore import QObject, QThreadPool
from PySide6.QtGui import QImage

from application.ports.pdf_engine import PdfEnginePort, RenderedPage
from domain.viewport import CENTI_PERCENT_PER_UNIT
from ui.workers.ui_dispatcher import DispatchedTask, UiDispatcher

_LOGGER = logging.getLogger("foliopdf.ui.recent_thumbs")

RENDER_WIDTH_PX: Final = 200
MAX_THUMBNAIL_FILE_BYTES: Final = 200 * 1024 * 1024  # más grande: solo ícono (no se abre)
CACHE_SIZE: Final = 10
SHUTDOWN_WAIT_MS: Final = 5000

ThumbnailCallback = Callable[[QImage | None], None]


class RecentThumbnailLoader(QObject):
    """``request`` y ``shutdown`` se llaman desde el hilo de la interfaz."""

    def __init__(self, engine: PdfEnginePort, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._engine = engine
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._dispatcher = UiDispatcher(parent=self)
        self._lock = threading.Lock()
        self._generation = 0
        self._cache: OrderedDict[tuple[str, int, int], RenderedPage] = OrderedDict()

    def request(self, path: Path, deliver: ThumbnailCallback) -> None:
        """Pide la miniatura de ``path``; ``deliver`` se llama en el hilo de la interfaz."""
        generation = self._current_generation()
        self._dispatcher.begin()
        self._pool.start(
            DispatchedTask(lambda: self._work(path, generation, deliver), self._dispatcher)
        )

    def cancel_pending(self) -> None:
        """Descarta lo pendiente: los resultados que lleguen después se ignoran."""
        with self._lock:
            self._generation += 1

    def flush(self) -> None:
        """Entrega ya los resultados pendientes (útil en pruebas)."""
        self._dispatcher.flush()

    def wait(self, timeout_ms: int = SHUTDOWN_WAIT_MS) -> bool:
        done = self._pool.waitForDone(timeout_ms)
        self._dispatcher.flush()
        return done

    def shutdown(self) -> bool:
        self.cancel_pending()
        return self.wait()

    # -- hilo de trabajo ------------------------------------------------------------------

    def _current_generation(self) -> int:
        with self._lock:
            return self._generation

    def _work(self, path: Path, generation: int, deliver: ThumbnailCallback) -> None:
        if generation != self._current_generation():
            return
        rendered = self._render(path)
        self._dispatcher.post(lambda: self._deliver(generation, rendered, deliver))

    def _render(self, path: Path) -> RenderedPage | None:
        try:
            info = path.stat()
            if not path.is_file() or info.st_size > MAX_THUMBNAIL_FILE_BYTES:
                return None
            key = (str(path), info.st_mtime_ns, info.st_size)
        except OSError:
            return None
        with self._lock:
            cached = self._cache.get(key)
            if cached is not None:
                self._cache.move_to_end(key)
                return cached
        try:
            handle = self._engine.open(path)
        except Exception:  # noqa: BLE001 - dañado, protegido o ilegible: se usa el ícono
            _LOGGER.info("Miniatura no disponible para un archivo reciente")
            return None
        if handle.info.is_encrypted:
            # Un PDF protegido no deja su primera página a la vista en «Recientes», aunque
            # esté abierto en esta sesión: solo se muestra el ícono.
            handle.close()
            return None
        try:
            width_pt, _height_pt = self._engine.page_size_pt(handle, 0)
            zoom_key = max(1, round(RENDER_WIDTH_PX / max(width_pt, 1.0) * CENTI_PERCENT_PER_UNIT))
            result = self._engine.render_page(handle, 0, zoom_key)
        except Exception:  # noqa: BLE001
            _LOGGER.info("Miniatura no disponible para un archivo reciente")
            return None
        finally:
            handle.close()
        with self._lock:
            self._cache[key] = result
            while len(self._cache) > CACHE_SIZE:
                self._cache.popitem(last=False)
        return result

    # -- hilo de la interfaz --------------------------------------------------------------

    def _deliver(
        self, generation: int, rendered: RenderedPage | None, deliver: ThumbnailCallback
    ) -> None:
        if generation != self._current_generation():
            return
        image: QImage | None = None
        if rendered is not None:
            image = QImage(
                rendered.pixels,
                rendered.width_px,
                rendered.height_px,
                rendered.width_px * 3,
                QImage.Format.Format_RGB888,
            ).copy()
        try:
            deliver(image)
        except RuntimeError:
            pass  # la tarjeta ya se destruyó