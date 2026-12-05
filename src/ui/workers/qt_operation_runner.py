"""Ejecutor en segundo plano: ``QRunnable`` en ``QThreadPool`` con progreso y cancelación.

El hilo de trabajo nunca toca objetos de Qt: deja el progreso y el desenlace en un buzón
(Python puro, protegido con un ``threading.Lock``). Un ``QTimer`` del hilo de UI vacía los
buzones y emite las señales de ``OperationSignals`` desde el propio hilo de UI. Así no hay
emisiones de señales entre hilos ni objetos de Qt compartidos con el worker.
"""
from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer

from application.cancellation import CancellationToken, ThreadingCancellationToken
from application.messages_es import MessageCatalog
from application.operation_registry import OperationRegistry
from application.operation_state import OperationState, OperationStateMachine
from application.progress import ProgressCallback
from domain.errors import FolioError, OperationCancelledError, UnexpectedError
from domain.progress import ProgressUpdate
from ui.workers.operation_signals import ErrorInfo, OperationSignals
from ui.workers.thread_priority import use_low_priority

_LOGGER = logging.getLogger("foliopdf.ui.worker")

DEFAULT_SHUTDOWN_WAIT_S: Final = 5.0
POLL_INTERVAL_MS: Final = 50
"""Cada cuánto el hilo de UI recoge el progreso (muy por debajo de los 500 ms del req. 12.2)."""

OperationJob = Callable[[ProgressCallback, CancellationToken], object]
"""Caso de uso ya parametrizado: recibe el callback de progreso y el token de cancelación."""


class OperationBusyError(RuntimeError):
    """Otra operación activa usa alguno de los mismos archivos (req. 12.10)."""


@dataclass(frozen=True)
class _Outcome:
    kind: str  # "succeeded", "failed" o "cancelled"
    payload: object = None


class _Mailbox:
    """Lo que el worker deja para el hilo de UI. Solo contiene objetos de Python."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._progress: ProgressUpdate | None = None
        self._outcome: _Outcome | None = None

    def put_progress(self, update: ProgressUpdate) -> None:
        with self._lock:
            self._progress = update  # solo importa el más reciente

    def put_outcome(self, outcome: _Outcome) -> None:
        with self._lock:
            self._outcome = outcome

    def take(self) -> tuple[ProgressUpdate | None, _Outcome | None]:
        with self._lock:
            progress, self._progress = self._progress, None
            outcome, self._outcome = self._outcome, None
            return progress, outcome


class OperationHandle:
    """Lo que la UI conserva de una operación en curso."""

    def __init__(self, signals: OperationSignals, token: ThreadingCancellationToken,
                 machine: OperationStateMachine) -> None:  # fmt: skip
        self.signals = signals
        self._token = token
        self._machine = machine

    @property
    def state(self) -> OperationState:
        return self._machine.state

    def request_cancel(self) -> bool:
        """Activa el token y deshabilita "Cancelar". Devuelve ``False`` si ya no procede."""
        if not self._machine.request_cancel():
            return False
        self._token.cancel()
        self.signals.cancel_enabled_changed.emit(False)
        return True


class OperationRunnable(QRunnable):
    """Ejecuta ``job`` fuera del hilo de UI y deja el desenlace en el buzón.

    No guarda ni usa ningún ``QObject``: Qt lo destruye al terminar ``run`` (autoDelete).
    """

    def __init__(
        self,
        job: OperationJob,
        token: ThreadingCancellationToken,
        machine: OperationStateMachine,
        mailbox: _Mailbox,
        catalog: MessageCatalog,
    ) -> None:
        super().__init__()
        self.setAutoDelete(True)
        self._job: OperationJob | None = job
        self._token = token
        self._machine = machine
        self._mailbox = mailbox
        self._catalog = catalog

    def run(self) -> None:
        job = self._job
        mailbox = self._mailbox
        try:
            if job is None:
                raise UnexpectedError()
            result = job(mailbox.put_progress, self._token)
        except OperationCancelledError:
            self._finish_cancelled()
            mailbox.put_outcome(_Outcome("cancelled"))
        except Exception as error:
            info = self._to_error_info(error)
            self._machine.finish_error()
            mailbox.put_outcome(_Outcome("failed", info))
        else:
            self._machine.finish_ok()
            mailbox.put_outcome(_Outcome("succeeded", result))
        finally:
            self._job = None  # suelta el caso de uso y sus referencias

    def _finish_cancelled(self) -> None:
        # Si el caso de uso se cancela solo, la máquina aún puede estar en ``running``.
        self._machine.request_cancel()
        self._machine.finish_cancelled()

    def _to_error_info(self, error: Exception) -> ErrorInfo:
        folio_error = error if isinstance(error, FolioError) else UnexpectedError()
        if not isinstance(error, FolioError):
            _LOGGER.error("Error inesperado en una operación", exc_info=error)
        return ErrorInfo(
            message=self._catalog.message_for(folio_error), code=folio_error.code
        )


@dataclass
class _Active:
    handle: OperationHandle
    mailbox: _Mailbox


class QtOperationRunner(QObject):
    """Lanza operaciones en un ``QThreadPool`` aplicando la máquina de estados y el registro.

    Debe crearse y usarse desde el hilo de UI.
    """

    def __init__(
        self,
        registry: OperationRegistry,
        catalog: MessageCatalog,
        pool: QThreadPool | None = None,
        shutdown_wait_s: float = DEFAULT_SHUTDOWN_WAIT_S,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._registry = registry
        self._catalog = catalog
        # Pool propio (hijo de este objeto): sus hilos terminan antes que la QApplication.
        self._pool = pool if pool is not None else QThreadPool(self)
        if pool is None:
            use_low_priority(self._pool)  # la ventana y los clics pesan más que la operación
        self._shutdown_wait_s = shutdown_wait_s
        self._active: dict[int, _Active] = {}
        self._timer = QTimer(self)
        self._timer.setInterval(POLL_INTERVAL_MS)
        self._timer.timeout.connect(self.poll)

    def start(self, job: OperationJob, paths: Iterable[Path | str]) -> OperationHandle:
        """Lanza ``job``. La UI debe mostrar el panel de progreso antes de llamar a este método.

        Lanza ``OperationBusyError`` si alguna de ``paths`` ya la usa otra operación.
        """
        machine = OperationStateMachine()
        if not self._registry.try_acquire(machine, (str(path) for path in paths)):
            raise OperationBusyError
        machine.start()
        token = ThreadingCancellationToken()
        signals = OperationSignals(self)
        handle = OperationHandle(signals, token, machine)
        mailbox = _Mailbox()
        self._active[id(handle)] = _Active(handle, mailbox)
        self._pool.start(OperationRunnable(job, token, machine, mailbox, self._catalog))
        if not self._timer.isActive():
            self._timer.start()
        return handle

    @property
    def active_count(self) -> int:
        return len(self._active)

    def poll(self) -> None:
        """Entrega en el hilo de UI el progreso y los desenlaces pendientes.

        Orden por operación: ``progress`` y, si terminó, el desenlace y ``finished``.
        """
        for key, active in list(self._active.items()):
            progress, outcome = active.mailbox.take()
            signals = active.handle.signals
            if progress is not None:
                signals.progress.emit(progress)
            if outcome is None:
                continue
            del self._active[key]
            if outcome.kind == "succeeded":
                signals.succeeded.emit(outcome.payload)
            elif outcome.kind == "failed":
                signals.failed.emit(outcome.payload)
            else:
                signals.cancelled.emit()
            signals.finished.emit()
            signals.deleteLater()
        if not self._active:
            self._timer.stop()

    def shutdown(self) -> bool:
        """Cancela todo y espera hasta ``shutdown_wait_s``. Devuelve ``True`` si todo terminó."""
        for active in list(self._active.values()):
            active.handle.request_cancel()
        finished = self._pool.waitForDone(int(self._shutdown_wait_s * 1000))
        self.poll()
        return finished
