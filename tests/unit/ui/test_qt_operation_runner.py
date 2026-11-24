"""Regresión: progreso muy frecuente desde un hilo real hacia ``ProgressPanel``.

Antes, el worker emitía señales de Qt desde su hilo y el proceso podía abortar o quedarse
bloqueado tras unas decenas de operaciones. Ahora el worker solo escribe en un buzón de
Python y las señales se emiten desde el hilo de UI.
"""
from __future__ import annotations

import threading
from collections.abc import Iterator

import pytest
from PySide6.QtCore import Qt
from pytestqt.qtbot import QtBot

from application.cancellation import CancellationToken
from application.messages_es import MessageCatalog
from application.operation_registry import OperationRegistry
from application.progress import ProgressCallback
from domain.errors import ErrorCode
from domain.progress import ProgressUpdate
from ui.widgets.progress_panel import ProgressPanel
from ui.workers.operation_signals import ErrorInfo
from ui.workers.qt_operation_runner import OperationBusyError, QtOperationRunner

UPDATES_PER_JOB = 2_000
SEQUENTIAL_JOBS = 25
TIMEOUT_MS = 20_000


@pytest.fixture
def runner(qtbot: QtBot) -> Iterator[QtOperationRunner]:
    del qtbot  # garantiza la QApplication
    instance = QtOperationRunner(OperationRegistry(), MessageCatalog())
    yield instance
    instance.shutdown()
    instance.deleteLater()


def _flooding_job(worker_threads: list[str]) -> object:
    def job(progress: ProgressCallback, token: CancellationToken) -> object:
        worker_threads.append(threading.current_thread().name)
        for done in range(1, UPDATES_PER_JOB + 1):
            token.raise_if_cancelled()
            progress(ProgressUpdate.of(done, UPDATES_PER_JOB, "Procesando páginas"))
        return "listo"

    return job


def test_frequent_progress_from_a_worker_reaches_the_panel_in_the_ui_thread(
    qtbot: QtBot, runner: QtOperationRunner
) -> None:
    panel = ProgressPanel()
    qtbot.addWidget(panel)
    ui_thread = threading.current_thread()
    worker_threads: list[str] = []

    for number in range(SEQUENTIAL_JOBS):
        slot_threads: list[threading.Thread] = []
        results: list[object] = []
        panel.start("Preparando")
        handle = runner.start(_flooding_job(worker_threads), [f"documento_{number}.pdf"])
        panel.bind(handle)
        # Conexión directa: el slot corre en el hilo que emite. Si el worker emitiera señales
        # de Qt (la causa del aborto), aquí aparecería su hilo en lugar del de la UI.
        handle.signals.progress.connect(
            lambda _u: slot_threads.append(threading.current_thread()),
            Qt.ConnectionType.DirectConnection,
        )
        handle.signals.finished.connect(
            lambda: slot_threads.append(threading.current_thread()),
            Qt.ConnectionType.DirectConnection,
        )
        handle.signals.succeeded.connect(results.append)
        with qtbot.waitSignal(handle.signals.finished, timeout=TIMEOUT_MS):
            pass
        assert results == ["listo"]
        assert panel.bar.value() == 100
        assert slot_threads and all(thread is ui_thread for thread in slot_threads)

    assert len(worker_threads) == SEQUENTIAL_JOBS
    assert all(name != ui_thread.name for name in worker_threads)
    assert runner.active_count == 0


def test_outcome_order_and_failure_is_delivered_as_controlled_error(
    qtbot: QtBot, runner: QtOperationRunner
) -> None:
    events: list[str] = []

    def failing(progress: ProgressCallback, token: CancellationToken) -> object:
        progress(ProgressUpdate.of(1, 2, "Primera"))
        raise ValueError("fallo interno")

    handle = runner.start(failing, ["a.pdf"])
    errors: list[ErrorInfo] = []
    handle.signals.progress.connect(lambda _u: events.append("progress"))
    handle.signals.failed.connect(lambda info: (events.append("failed"), errors.append(info)))
    handle.signals.finished.connect(lambda: events.append("finished"))
    with qtbot.waitSignal(handle.signals.finished, timeout=TIMEOUT_MS):
        pass
    assert events == ["progress", "failed", "finished"]
    assert errors[0].code is ErrorCode.UNEXPECTED
    assert "fallo interno" not in errors[0].message


def test_cancel_disables_button_and_second_operation_on_same_file_is_rejected(
    qtbot: QtBot, runner: QtOperationRunner
) -> None:
    panel = ProgressPanel()
    qtbot.addWidget(panel)
    started = threading.Event()

    def waits_for_cancel(progress: ProgressCallback, token: CancellationToken) -> object:
        started.set()
        while True:
            token.raise_if_cancelled()
            progress(ProgressUpdate.of(1, 10, "Esperando"))

    panel.start()
    handle = runner.start(waits_for_cancel, ["mismo.pdf"])
    panel.bind(handle)
    assert started.wait(5)
    with pytest.raises(OperationBusyError):
        runner.start(waits_for_cancel, ["MISMO.PDF"])
    cancelled: list[bool] = []
    handle.signals.cancelled.connect(lambda: cancelled.append(True))
    with qtbot.waitSignal(handle.signals.finished, timeout=TIMEOUT_MS):
        panel.cancel_button.click()
        assert not panel.cancel_button.isEnabled()
    assert cancelled == [True]
