"""Entrega en el hilo de la interfaz el trabajo que terminan los hilos secundarios.

Los workers no emiten señales de Qt ni tocan objetos de Qt: solo llaman a ``post`` con una
función de Python, que queda en una cola protegida por un ``threading.Lock``. Un ``QTimer``
del hilo de la interfaz vacía la cola mientras haya trabajos pendientes.
"""
from __future__ import annotations

import logging
import threading
from collections import deque
from collections.abc import Callable
from typing import Final

from PySide6.QtCore import QObject, QRunnable, QTimer

_LOGGER = logging.getLogger("foliopdf.ui.dispatcher")

DEFAULT_INTERVAL_MS: Final = 15


class UiDispatcher(QObject):
    """``begin``, ``flush`` y la creación se hacen desde el hilo de la interfaz; ``post`` y
    ``end`` desde cualquier hilo."""

    def __init__(self, interval_ms: int = DEFAULT_INTERVAL_MS, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._lock = threading.Lock()
        self._queue: deque[Callable[[], None]] = deque()
        self._outstanding = 0
        self._timer = QTimer(self)
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self.flush)

    def begin(self) -> None:
        """Anuncia un trabajo en segundo plano (hilo de la interfaz)."""
        with self._lock:
            self._outstanding += 1
        if not self._timer.isActive():
            self._timer.start()

    def end(self) -> None:
        """El trabajo anunciado terminó (cualquier hilo)."""
        with self._lock:
            self._outstanding = max(0, self._outstanding - 1)

    def post(self, callback: Callable[[], None]) -> None:
        """Programa ``callback`` para el hilo de la interfaz (cualquier hilo)."""
        with self._lock:
            self._queue.append(callback)

    def flush(self) -> None:
        """Ejecuta lo pendiente en el hilo de la interfaz y para el temporizador si no queda nada."""
        with self._lock:
            pending = list(self._queue)
            self._queue.clear()
        for callback in pending:
            try:
                callback()
            except Exception:
                _LOGGER.exception("Fallo al entregar un resultado en la interfaz")
        with self._lock:
            idle = self._outstanding == 0 and not self._queue
        if idle:
            self._timer.stop()


class DispatchedTask(QRunnable):
    """Tarea de pool que avisa al despachador al terminar, pase lo que pase."""

    def __init__(self, work: Callable[[], None], dispatcher: UiDispatcher) -> None:
        super().__init__()
        self.setAutoDelete(True)
        self._work: Callable[[], None] | None = work
        self._end = dispatcher.end

    def run(self) -> None:
        work = self._work
        try:
            if work is not None:
                work()
        except Exception:  # un fallo de una tarea nunca debe tumbar el hilo
            _LOGGER.exception("Fallo inesperado en un hilo secundario")
        finally:
            self._work = None
            self._end()
