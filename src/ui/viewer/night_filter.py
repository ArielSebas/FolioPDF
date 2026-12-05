"""Filtrado nocturno de páginas en segundo plano (un hilo), para no frenar el desplazamiento.

El worker recibe solo bytes y devuelve bytes (``filter_rgb_bytes``): no toca objetos de Qt. El
``QImage`` filtrado se crea en el hilo de la interfaz, entregado por ``UiDispatcher``. Cada
``bump`` invalida todo lo pendiente (cambio de zoom, modo apagado, documento cerrado): lo que ya
estaba en cola no se calcula y lo que ya se calculó no se entrega.
"""
from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Final

from PySide6.QtCore import QObject, QThreadPool
from PySide6.QtGui import QImage

from ui.viewer.night_reading import filter_rgb_bytes, image_from_rgb_bytes
from ui.workers.ui_dispatcher import DispatchedTask, UiDispatcher

SHUTDOWN_WAIT_MS: Final = 5000

ReadyCallback = Callable[[int, object, QImage], None]
"""``(página, token, imagen filtrada)``, siempre en el hilo de la interfaz."""


class _Generation:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._value = 0

    @property
    def value(self) -> int:
        with self._lock:
            return self._value

    def bump(self) -> int:
        with self._lock:
            self._value += 1
            return self._value


class NightFilterScheduler(QObject):
    """Cola de un hilo que filtra páginas. ``token`` identifica la imagen original de la página:
    el resultado se entrega con el mismo token para que quien lo recibe compruebe que sigue vigente."""

    def __init__(self, on_ready: ReadyCallback, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._on_ready = on_ready
        self._generation = _Generation()
        self._inflight: dict[int, object] = {}
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._dispatcher = UiDispatcher(parent=self)

    @property
    def pending(self) -> int:
        """Páginas enviadas cuyo resultado aún no se entregó."""
        return len(self._inflight)

    def is_pending(self, page: int, token: object) -> bool:
        return self._inflight.get(page) is token

    def submit(
        self,
        page: int,
        token: object,
        pixels: bytes,
        width_px: int,
        height_px: int,
        bytes_per_line: int,
        device_pixel_ratio: float,
    ) -> bool:
        """Encola la página; ``False`` si ya está en cola con el mismo ``token``."""
        if self._inflight.get(page) is token:
            return False
        self._inflight[page] = token
        generation = self._generation.value
        current, dispatcher = self._generation, self._dispatcher

        def work() -> None:
            if current.value != generation:
                return  # obsoleto: ni se calcula
            data = filter_rgb_bytes(pixels, width_px, height_px, bytes_per_line)
            dispatcher.post(
                lambda: self._deliver(generation, page, token, data, width_px, height_px, device_pixel_ratio)
            )

        dispatcher.begin()
        self._pool.start(DispatchedTask(work, dispatcher))
        return True

    def _deliver(
        self, generation: int, page: int, token: object, data: bytes, width_px: int, height_px: int, ratio: float
    ) -> None:
        if generation != self._generation.value:
            return
        if self._inflight.get(page) is token:
            del self._inflight[page]
        self._on_ready(page, token, image_from_rgb_bytes(data, width_px, height_px, ratio))

    def bump(self) -> None:
        """Descarta todo lo pendiente (en cola o ya calculado pero sin entregar)."""
        self._generation.bump()
        self._inflight.clear()

    def flush(self, wait: bool = False) -> None:
        """Entrega ya los resultados listos; con ``wait`` espera antes a que termine el hilo."""
        if wait:
            self._pool.waitForDone(SHUTDOWN_WAIT_MS)
        self._dispatcher.flush()

    def shutdown(self) -> bool:
        """Cancela lo pendiente y espera a que el hilo termine. ``False`` si no terminó a tiempo."""
        self.bump()
        finished = self._pool.waitForDone(SHUTDOWN_WAIT_MS)
        self._dispatcher.flush()
        return finished
