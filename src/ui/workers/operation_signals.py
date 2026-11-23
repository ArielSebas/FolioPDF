"""Señales Qt de una operación en segundo plano y su error controlado."""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QObject, Signal

from domain.errors import ErrorCode


@dataclass(frozen=True)
class ErrorInfo:
    """Error entregado al hilo de UI: solo el Mensaje_Humano y, para lógica, el código."""

    message: str
    code: ErrorCode


class OperationSignals(QObject):
    """Se crea en el hilo de UI; el worker emite y Qt entrega en cola al hilo de UI.

    Orden garantizado: ``progress``* y luego exactamente uno de ``succeeded``, ``failed`` o
    ``cancelled``, y por último ``finished``.
    """

    progress = Signal(object)  # domain.progress.ProgressUpdate
    succeeded = Signal(object)  # resultado del caso de uso
    failed = Signal(object)  # ErrorInfo
    cancelled = Signal()
    cancel_enabled_changed = Signal(bool)
    finished = Signal()
