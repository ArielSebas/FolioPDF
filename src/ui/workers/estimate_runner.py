"""Ejecutor de estimaciones de peso: un solo trabajo a la vez, cancelable y sin objetos de Qt
en el hilo de trabajo.

El hilo deja su desenlace en un buzón de Python; un ``QTimer`` del hilo de la interfaz lo
vacía y emite ``finished``. Cada trabajo lleva un número de serie: al cancelar o lanzar otro,
el resultado del anterior se descarta aunque llegue tarde.
"""
from __future__ import annotations

import logging
import queue
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final

from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Signal

from application.cancellation import CancellationToken, ThreadingCancellationToken
from domain.compression import CompressionEstimate
from domain.errors import OperationCancelledError
from ui.dialogs.compress_choice import CompressChoice

_LOGGER = logging.getLogger("foliopdf.ui.estimate")

CompressionEstimator = Callable[[CompressChoice, CancellationToken], CompressionEstimate]
POLL_INTERVAL_MS: Final = 25
SHUTDOWN_WAIT_MS: Final = 15_000


@dataclass(frozen=True)
class _Outcome:
    serial: int
    choice: CompressChoice
    estimate: CompressionEstimate | None  # None: falló (la cancelación no se informa)
    cancelled: bool = False


class _Job(QRunnable):
    def __init__(
        self,
        serial: int,
        choice: CompressChoice,
        estimator: CompressionEstimator,
        token: ThreadingCancellationToken,
        outbox: queue.SimpleQueue[_Outcome],
    ) -> None:
        super().__init__()
        self.setAutoDelete(True)
        self._serial = serial
        self._choice = choice
        self._estimator = estimator
        self._token = token
        self._outbox = outbox

    def run(self) -> None:
        if self._token.is_cancelled():  # se canceló mientras esperaba su turno
            self._outbox.put(_Outcome(self._serial, self._choice, None, cancelled=True))
            return
        try:
            estimate = self._estimator(self._choice, self._token)
        except OperationCancelledError:
            self._outbox.put(_Outcome(self._serial, self._choice, None, cancelled=True))
        except Exception:  # noqa: BLE001 - el diálogo solo necesita saber que falló
            _LOGGER.warning("no se pudo estimar el peso", exc_info=False)
            self._outbox.put(_Outcome(self._serial, self._choice, None))
        else:
            self._outbox.put(_Outcome(self._serial, self._choice, estimate))


class EstimateRunner(QObject):
    """``finished(choice, estimate)``: ``estimate`` es ``None`` si el cálculo falló."""

    finished = Signal(object, object)

    def __init__(self, estimator: CompressionEstimator, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._estimator = estimator
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._outbox: queue.SimpleQueue[_Outcome] = queue.SimpleQueue()
        self._serial = 0
        self._token: ThreadingCancellationToken | None = None
        self._active = False
        self._closed = False
        self._timer = QTimer(self)
        self._timer.setInterval(POLL_INTERVAL_MS)
        self._timer.timeout.connect(self._drain)

    @property
    def busy(self) -> bool:
        return self._active

    def start(self, choice: CompressChoice) -> None:
        """Cancela el trabajo anterior (si lo hay) y lanza el de ``choice``."""
        if self._closed:
            return
        self.cancel()
        self._serial += 1
        self._token = ThreadingCancellationToken()
        self._active = True
        self._pool.start(_Job(self._serial, choice, self._estimator, self._token, self._outbox))
        self._timer.start()

    def cancel(self) -> None:
        """Pide detener el trabajo en curso e ignora su resultado."""
        self._serial += 1
        if self._token is not None:
            self._token.cancel()
        self._active = False

    def shutdown(self) -> None:
        """Cancela, descarta lo pendiente y espera a que el hilo termine (antes de cerrar)."""
        self._closed = True
        self.cancel()
        self._timer.stop()
        self._pool.clear()
        self._pool.waitForDone(SHUTDOWN_WAIT_MS)
        while not self._outbox.empty():
            self._outbox.get_nowait()

    def _drain(self) -> None:
        while True:
            try:
                outcome = self._outbox.get_nowait()
            except queue.Empty:
                break
            if outcome.serial != self._serial or outcome.cancelled:
                continue  # obsoleto: ya no corresponde a la selección activa
            self._active = False
            self.finished.emit(outcome.choice, outcome.estimate)
        if not self._active and self._outbox.empty():
            self._timer.stop()
