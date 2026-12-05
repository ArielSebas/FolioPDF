"""Ejecutor de estimaciones de peso y búsquedas de peso objetivo: un solo trabajo a la vez,
cancelable y sin objetos de Qt en el hilo de trabajo.

El hilo deja su desenlace y su último avance en buzones de Python protegidos; un ``QTimer`` del
hilo de la interfaz los vacía y emite las señales. Cada trabajo lleva un número de serie: al
cancelar o lanzar otro, el resultado o el avance del anterior se descarta aunque llegue tarde.

Cerrar el diálogo no debe congelar la interfaz: ``detach_and_cancel`` cancela, espera solo un
margen corto y, si el hilo aún no termina (p. ej. decodifica una imagen pesada), suelta el
ejecutor de su diálogo y lo deja terminar en segundo plano; se libera solo al acabar, así que el
archivo temporal de la estimación se borra siempre.
"""
from __future__ import annotations

import logging
import queue
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Final

from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Signal

from application.cancellation import CancellationToken, ThreadingCancellationToken
from application.progress import ProgressCallback
from domain.compression import CompressionEstimate, TargetSearchResult
from domain.errors import OperationCancelledError
from domain.progress import ProgressUpdate
from ui.dialogs.compress_choice import CompressChoice
from ui.workers.thread_priority import use_low_priority

_LOGGER = logging.getLogger("foliopdf.ui.estimate")

CompressionEstimator = Callable[[CompressChoice, CancellationToken], CompressionEstimate]
TargetSearcher = Callable[
    [int, Mapping[int, CompressionEstimate], CancellationToken], TargetSearchResult
]
ProgressCompressionEstimator = Callable[
    [CompressChoice, CancellationToken, ProgressCallback], CompressionEstimate
]
ProgressTargetSearcher = Callable[
    [int, Mapping[int, CompressionEstimate], CancellationToken, ProgressCallback],
    TargetSearchResult,
]
_Work = Callable[[CancellationToken, ProgressCallback], object]

POLL_INTERVAL_MS: Final = 25
SHUTDOWN_WAIT_MS: Final = 15_000
DETACH_GRACE_MS: Final = 100
REAP_INTERVAL_MS: Final = 50
_ESTIMATE: Final = "estimate"
_SEARCH: Final = "search"

# Ejecutores soltados de su diálogo que aún tienen un hilo terminando (se mantienen vivos aquí).
_DETACHED: set[EstimateRunner] = set()


def wait_for_detached_runners(timeout_ms: int = SHUTDOWN_WAIT_MS) -> None:
    """Espera a los hilos que siguen terminando tras cerrar un diálogo (al cerrar la aplicación)."""
    for runner in list(_DETACHED):
        runner._pool.waitForDone(timeout_ms)
        runner._reap()


@dataclass(frozen=True)
class _Outcome:
    serial: int
    kind: str
    key: object  # la opción (estimación) o el peso objetivo (búsqueda)
    result: object | None  # None: falló o se canceló
    cancelled: bool = False


class _ProgressMailbox:
    """Último avance del hilo de trabajo (los intermedios se pisan: solo importa el más reciente)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._latest: tuple[int, ProgressUpdate] | None = None

    def put(self, serial: int, update: ProgressUpdate) -> None:
        with self._lock:
            self._latest = (serial, update)

    def take(self) -> tuple[int, ProgressUpdate] | None:
        with self._lock:
            latest, self._latest = self._latest, None
        return latest


class _Job(QRunnable):
    def __init__(
        self,
        serial: int,
        kind: str,
        key: object,
        work: _Work,
        token: ThreadingCancellationToken,
        outbox: queue.SimpleQueue[_Outcome],
        progress: ProgressCallback,
    ) -> None:
        super().__init__()
        self.setAutoDelete(True)
        self._serial = serial
        self._kind = kind
        self._key = key
        self._work = work
        self._token = token
        self._outbox = outbox
        self._progress = progress

    def run(self) -> None:
        if self._token.is_cancelled():  # se canceló mientras esperaba su turno
            self._outbox.put(_Outcome(self._serial, self._kind, self._key, None, cancelled=True))
            return
        try:
            result = self._work(self._token, self._progress)
        except OperationCancelledError:
            self._outbox.put(_Outcome(self._serial, self._kind, self._key, None, cancelled=True))
        except Exception:  # noqa: BLE001 - la interfaz solo necesita saber que falló
            _LOGGER.warning("no se pudo estimar el peso", exc_info=False)
            self._outbox.put(_Outcome(self._serial, self._kind, self._key, None))
        else:
            self._outbox.put(_Outcome(self._serial, self._kind, self._key, result))


class EstimateRunner(QObject):
    """``finished(choice, estimate)`` y ``search_finished(target_bytes, result)``: el segundo
    valor es ``None`` si el trabajo falló (las cancelaciones no se informan).
    ``progress_changed(ProgressUpdate)`` avisa del avance del trabajo vigente.

    ``estimator``/``searcher`` son las firmas sin avance (compatibles con lo anterior);
    ``progress_estimator``/``progress_searcher`` reciben además un ``ProgressCallback`` y tienen
    preferencia si se indican."""

    finished = Signal(object, object)
    search_finished = Signal(object, object)
    progress_changed = Signal(object)

    def __init__(
        self,
        estimator: CompressionEstimator | None = None,
        parent: QObject | None = None,
        searcher: TargetSearcher | None = None,
        *,
        progress_estimator: ProgressCompressionEstimator | None = None,
        progress_searcher: ProgressTargetSearcher | None = None,
    ) -> None:
        super().__init__(parent)
        self._estimator = estimator
        self._searcher = searcher
        self._progress_estimator = progress_estimator
        self._progress_searcher = progress_searcher
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        use_low_priority(self._pool)  # la interfaz siempre tiene preferencia sobre el cálculo
        self._outbox: queue.SimpleQueue[_Outcome] = queue.SimpleQueue()
        self._progress_box = _ProgressMailbox()
        self._serial = 0
        self._token: ThreadingCancellationToken | None = None
        self._active = False
        self._closed = False
        self._timer = QTimer(self)
        self._timer.setInterval(POLL_INTERVAL_MS)
        self._timer.timeout.connect(self._drain)
        self._reaper = QTimer(self)
        self._reaper.setInterval(REAP_INTERVAL_MS)
        self._reaper.timeout.connect(self._reap)

    @property
    def busy(self) -> bool:
        return self._active

    @property
    def can_estimate(self) -> bool:
        return self._progress_estimator is not None or self._estimator is not None

    @property
    def can_search(self) -> bool:
        return self._progress_searcher is not None or self._searcher is not None

    def start(self, choice: CompressChoice) -> None:
        """Cancela el trabajo anterior (si lo hay) y lanza el de ``choice``."""
        with_progress, plain = self._progress_estimator, self._estimator
        if with_progress is not None:
            work: _Work = lambda token, progress: with_progress(choice, token, progress)  # noqa: E731
        elif plain is not None:
            work = lambda token, progress: plain(choice, token)  # noqa: E731
        else:
            return
        self._launch(_ESTIMATE, choice, work)

    def start_search(self, target_bytes: int, known: Mapping[int, CompressionEstimate]) -> None:
        """Cancela el trabajo anterior y busca la intensidad para ``target_bytes``."""
        snapshot = dict(known)
        with_progress, plain = self._progress_searcher, self._searcher
        if with_progress is not None:
            work: _Work = lambda token, progress: with_progress(  # noqa: E731
                target_bytes, snapshot, token, progress
            )
        elif plain is not None:
            work = lambda token, progress: plain(target_bytes, snapshot, token)  # noqa: E731
        else:
            return
        self._launch(_SEARCH, target_bytes, work)

    def _launch(self, kind: str, key: object, work: _Work) -> None:
        if self._closed:
            return
        self.cancel()
        self._serial += 1
        serial, box = self._serial, self._progress_box
        self._token = ThreadingCancellationToken()
        self._active = True

        def report(update: ProgressUpdate) -> None:  # corre en el hilo de trabajo
            box.put(serial, update)

        self._pool.start(_Job(serial, kind, key, work, self._token, self._outbox, report))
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
        self._discard_pending()

    def detach_and_cancel(self, grace_ms: int = DETACH_GRACE_MS) -> None:
        """Cierre sin bloquear la interfaz: cancela ya, corta las señales hacia el diálogo y
        espera solo ``grace_ms``. Si el hilo no terminó, el ejecutor se suelta de su padre y se
        libera solo cuando acabe (el temporal de la estimación se borra igualmente)."""
        self._closed = True
        self.cancel()
        self.blockSignals(True)  # nada más llega al diálogo que se está cerrando
        self._timer.stop()
        self._pool.clear()
        if self._pool.waitForDone(max(1, grace_ms)):
            self._discard_pending()
            return
        self.setParent(None)  # el diálogo ya no lo destruye (~QThreadPool esperaría al hilo)
        _DETACHED.add(self)
        self._reaper.start()

    def _reap(self) -> None:
        """Libera un ejecutor soltado en cuanto su hilo termina."""
        if not self._pool.waitForDone(1):
            return
        self._reaper.stop()
        self._discard_pending()
        if self in _DETACHED:
            _DETACHED.discard(self)
            self.deleteLater()

    def _discard_pending(self) -> None:
        self._progress_box.take()
        while not self._outbox.empty():
            self._outbox.get_nowait()

    def _drain(self) -> None:
        latest = self._progress_box.take()
        if latest is not None and latest[0] == self._serial and self._active:
            self.progress_changed.emit(latest[1])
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
