"""Cancelación cooperativa: el token se consulta en un punto de control por página."""
from __future__ import annotations

import threading
from typing import Protocol

from domain.errors import OperationCancelledError


class CancellationToken(Protocol):
    def is_cancelled(self) -> bool: ...

    def raise_if_cancelled(self) -> None:
        """Lanza ``OperationCancelledError`` si se pidió cancelar."""
        ...


class ThreadingCancellationToken:
    """Token seguro entre hilos, basado en ``threading.Event``."""

    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    def is_cancelled(self) -> bool:
        return self._event.is_set()

    def raise_if_cancelled(self) -> None:
        if self._event.is_set():
            raise OperationCancelledError