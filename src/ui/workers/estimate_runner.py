"""Ejecutor de estimaciones de peso y búsquedas de peso objetivo: un solo trabajo a la vez,
cancelable y sin objetos de Qt en el hilo de trabajo.

El hilo deja su desenlace en un buzón de Python; un ``QTimer`` del hilo de la interfaz lo
vacía y emite las señales. Cada trabajo lleva un número de serie: al cancelar o lanzar otro,
el resultado del anterior se descarta aunque llegue tarde.
"""
from __future__ import annotations

import logging
import queue
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Final

from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Signal

from application.cancellation import CancellationToken, ThreadingCancellationToken
from domain.compression import CompressionEstimate, TargetSearchResult
from domain.errors import OperationCancelledError
from ui.dialogs.compress_choice import CompressChoice

_LOGGER = logging.getLogger("foliopdf.ui.estimate")

CompressionEstimator = Callable[[CompressChoice, CancellationToken], CompressionEstimate]
TargetSearcher = Callable[
    [int, Mapping[int, CompressionEstimate], CancellationToken], TargetSearchResult
]
POLL_INTERVAL_MS: Final = 25
SHUTDOWN_WAIT_MS: Final = 15_000
_ESTIMATE: Final = "estimate"
_SEARCH: Final = "search"


@dataclass(frozen=True)
class _Outcome:
    serial: int
    kind: str
    key: object  # la opción (estimación) o el peso objetivo (búsqueda)
    result: object | None  # None: falló o se canceló
    cancelled: bool = False


class _Job(QRunnable):
    def __init__(
        self,
        serial: int,
        kind: str,
        key: object,
        work: Callable[[CancellationToken], object],
        token: ThreadingCancellationToken,
        outbox: queue.SimpleQueue[_Outcome],
    ) -> None:
        super().__init__()
        self.setAutoDelete(True)
        self._serial = serial
        self._kind = kind
        self._key = key
        self._work = work
        self._token = token
        self._outbox = outbox

    def run(self) -> None:
        if self._token.is_cancelled():  # se canceló mientras esperaba su turno
            self._outbox.put(_Outcome(self._serial, self._kind, self._key, None, cancelled=True))
            return
        try:
            result = self._work(self._token)
        except OperationCancelledError:
            self._outbox.put(_Outcome(self._serial, self._kind, self._key, None, cancelled=True))
        except Exception:  # noqa: BLE001 - la interfaz solo necesita saber que falló
            _LOGGER.warning("no se pudo estimar el peso", exc_info=False)
            self._outbox.put(_Outcome(self._serial, self._kind, self._key, None))
        else:
            self._outbox.put(_Outcome(self._serial, self._kind, self._key, result))


class EstimateRunner(QObject):
    """``finished(choice, estimate)`` y ``search_finished(target_bytes, result)``: el segundo
    valor es ``None`` si el trabajo falló (las cancelaciones no se informan)."""

    finished = Signal(object, object)
    search_finished = Signal(object, object)

    def __init__(
        self,
        estimator: CompressionEstimator,
        parent: QObject | None = None,
        searcher: TargetSearcher | None = None,
    ) -> None:
        super().__init__(parent)
        self._estimator = estimator
        self._searcher = searcher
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

    @property
    def can_search(self) -> bool:
        return self._searcher is not None

    def start(self, choice: CompressChoice) -> None:
        """Cancela el trabajo anterior (si lo hay) y lanza el de ``choice``."""
        self._launch(_ESTIMATE, choice, lambda token: self._estimator(choice, token))

    def start_search(self, target_bytes: int, known: Mapping[int, CompressionEstimate]) -> None:
        """Cancela el trabajo anterior y busca la intensidad para ``target_bytes``."""
        searcher = self._searcher
        if searcher is None:
            return
        snapshot = dict(known)
        self._launch(
            _SEARCH, target_bytes, lambda token: searcher(target_bytes, snapshot, token)
        )

    def _launch(self, kind: str, key: object, work: Callable[[CancellationToken], object]) -> None:
        if self._closed:
            return
        self.cancel()
        self._serial += 1
        self._token = ThreadingCancellationToken()
        self._active = True
        self._pool.start(_Job(self._serial, kind, key, work, self._token, self._outbox))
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
            signal = self.search_finished if outcome.kind == _SEARCH else self.finished
            signal.emit(outcome.key, outcome.result)
        if not self._active and self._outbox.empty():
            self._timer.stop()
