"""Ejecutor en segundo plano: ``QRunnable`` en ``QThreadPool`` con progreso y cancelación."""
from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Final

from PySide6.QtCore import QObject, QRunnable, QThreadPool

from application.cancellation import CancellationToken, ThreadingCancellationToken
from application.messages_es import MessageCatalog
from application.operation_registry import OperationRegistry
from application.operation_state import OperationState, OperationStateMachine
from application.progress import ProgressCallback
from domain.errors import FolioError, OperationCancelledError, UnexpectedError
from domain.progress import ProgressUpdate
from ui.workers.operation_signals import ErrorInfo, OperationSignals

_LOGGER = logging.getLogger(__name__)

DEFAULT_SHUTDOWN_WAIT_S: Final = 5.0

OperationJob = Callable[[ProgressCallback, CancellationToken], object]
"""Caso de uso ya parametrizado: recibe el callback de progreso y el token de cancelación."""


class OperationBusyError(RuntimeError):
    """Otra operación activa usa alguno de los mismos archivos (req. 12.10)."""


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
    """Ejecuta ``job`` fuera del hilo de UI y entrega el desenlace por señales."""

    def __init__(
        self,
        job: OperationJob,
        token: ThreadingCancellationToken,
        machine: OperationStateMachine,
        signals: OperationSignals,
        catalog: MessageCatalog,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)  # el ejecutor controla su vida; las señales viven en la UI
        self._job: OperationJob | None = job
        self._token = token
        self._machine = machine
        self._signals = signals
        self._catalog = catalog

    def run(self) -> None:
        job = self._job
        signals = self._signals
        try:
            if job is None:
                raise UnexpectedError()
            result = job(self._emit_progress, self._token)
        except OperationCancelledError:
            self._finish_cancelled()
            signals.cancelled.emit()
        except Exception as error:
            info = self._to_error_info(error)
            self._machine.finish_error()
            signals.failed.emit(info)
        else:
            self._machine.finish_ok()
            signals.succeeded.emit(result)
        finally:
            self._job = None  # suelta el caso de uso y sus referencias
            signals.finished.emit()

    def _emit_progress(self, update: ProgressUpdate) -> None:
        self._signals.progress.emit(update)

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


class QtOperationRunner(QObject):
    """Lanza operaciones en un ``QThreadPool`` aplicando la máquina de estados y el registro."""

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
        self._pool = pool if pool is not None else QThreadPool.globalInstance()
        self._shutdown_wait_s = shutdown_wait_s
        self._lock = threading.Lock()
        self._active: dict[int, tuple[OperationHandle, OperationRunnable]] = {}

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
        runnable = OperationRunnable(job, token, machine, signals, self._catalog)
        key = id(handle)
        with self._lock:
            self._active[key] = (handle, runnable)
        signals.finished.connect(lambda: self._forget(key, signals))
        self._pool.start(runnable)
        return handle

    @property
    def active_count(self) -> int:
        with self._lock:
            return len(self._active)

    def shutdown(self) -> bool:
        """Cancela todo y espera hasta ``shutdown_wait_s``. Devuelve ``True`` si todo terminó."""
        with self._lock:
            handles = [handle for handle, _ in self._active.values()]
        for handle in handles:
            handle.request_cancel()
        return self._pool.waitForDone(int(self._shutdown_wait_s * 1000))

    def _forget(self, key: int, signals: OperationSignals) -> None:
        with self._lock:
            self._active.pop(key, None)
        signals.deleteLater()

