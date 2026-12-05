"""``EstimateRunner``: avance entregado en la interfaz, trabajos obsoletos y cierre sin bloqueo."""
from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from typing import Any

import pytest
import shiboken6
from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from application.cancellation import CancellationToken
from application.progress import ProgressCallback
from domain.compression import (
    CompressionEstimate,
    CompressionLevel,
    TargetSearchResult,
    TargetSearchStatus,
)
from domain.errors import OperationCancelledError
from domain.progress import ProgressUpdate
from ui.dialogs.compress_choice import CompressChoice
from ui.workers import estimate_runner
from ui.workers.estimate_runner import EstimateRunner, wait_for_detached_runners

CHOICE = CompressChoice(CompressionLevel.MEDIUM)
OTHER = CompressChoice(CompressionLevel.HIGH)
ESTIMATE = CompressionEstimate(1000, 400)
TIMEOUT = 5000


def update(percent: int, stage: str = "etapa") -> ProgressUpdate:
    return ProgressUpdate.of(percent, 100, stage)


@pytest.fixture(autouse=True)
def _no_detached_left() -> Iterator[None]:
    yield
    wait_for_detached_runners(5000)
    QApplication.processEvents()
    assert not estimate_runner._DETACHED


def collect(runner: EstimateRunner) -> tuple[list[Any], list[Any], list[Any]]:
    progress: list[Any] = []
    finished: list[Any] = []
    searched: list[Any] = []
    runner.progress_changed.connect(progress.append)
    runner.finished.connect(lambda choice, result: finished.append((choice, result)))
    runner.search_finished.connect(lambda target, result: searched.append((target, result)))
    return progress, finished, searched


# -- avance ---------------------------------------------------------------------------------------


def test_progress_reaches_the_ui_thread_and_the_result_follows(qtbot: QtBot) -> None:
    gate = threading.Event()

    def work(choice: CompressChoice, token: CancellationToken, progress: ProgressCallback) -> CompressionEstimate:
        progress(update(30))
        gate.wait(5)
        progress(update(90))
        return ESTIMATE

    runner = EstimateRunner(progress_estimator=work)
    progress, finished, _ = collect(runner)
    main = threading.main_thread()
    runner.progress_changed.connect(lambda _u: progress.append(threading.current_thread() is main))
    runner.start(CHOICE)
    qtbot.waitUntil(lambda: any(isinstance(item, ProgressUpdate) for item in progress), timeout=TIMEOUT)
    assert [u.percent for u in progress if isinstance(u, ProgressUpdate)][0] == 30
    assert runner.busy
    gate.set()
    qtbot.waitUntil(lambda: bool(finished), timeout=TIMEOUT)
    assert finished == [(CHOICE, ESTIMATE)] and not runner.busy
    assert True in progress  # el aviso se emitió en el hilo de la interfaz
    assert False not in progress
    runner.shutdown()


def test_only_the_latest_progress_is_kept_when_the_ui_is_slow(qtbot: QtBot) -> None:
    sent = threading.Event()

    def work(choice: CompressChoice, token: CancellationToken, progress: ProgressCallback) -> CompressionEstimate:
        for percent in range(1, 51):
            progress(update(percent))
        sent.set()
        time.sleep(0.15)
        return ESTIMATE

    runner = EstimateRunner(progress_estimator=work)
    progress, finished, _ = collect(runner)
    runner.start(CHOICE)
    qtbot.waitUntil(lambda: bool(finished), timeout=TIMEOUT)
    assert progress and len(progress) < 50  # los intermedios se agrupan
    assert progress[-1].percent == 50  # y el último nunca se pierde
    runner.shutdown()


def test_progress_of_an_obsolete_job_is_filtered_by_serial(qtbot: QtBot) -> None:
    gate = threading.Event()
    started = threading.Event()

    def work(choice: CompressChoice, token: CancellationToken, progress: ProgressCallback) -> CompressionEstimate:
        if choice == CHOICE:
            started.set()
            gate.wait(5)  # ignora la cancelación: avisa tarde, cuando ya es obsoleto
            progress(update(77, "viejo"))
            return CompressionEstimate(1000, 900)
        progress(update(11, "nuevo"))
        return ESTIMATE

    runner = EstimateRunner(progress_estimator=work)
    progress, finished, _ = collect(runner)
    runner.start(CHOICE)
    assert started.wait(5)
    runner.start(OTHER)  # cancela el anterior y lanza otro
    gate.set()
    qtbot.waitUntil(lambda: bool(finished), timeout=TIMEOUT)
    assert finished == [(OTHER, ESTIMATE)]  # el resultado viejo tampoco llega
    assert {u.stage for u in progress} == {"nuevo"}
    runner.shutdown()


def test_cancel_discards_progress_that_arrives_afterwards(qtbot: QtBot) -> None:
    gate = threading.Event()
    started = threading.Event()

    def work(choice: CompressChoice, token: CancellationToken, progress: ProgressCallback) -> CompressionEstimate:
        started.set()
        gate.wait(5)
        progress(update(50))
        return ESTIMATE

    runner = EstimateRunner(progress_estimator=work)
    progress, finished, _ = collect(runner)
    runner.start(CHOICE)
    assert started.wait(5)
    runner.cancel()
    gate.set()
    qtbot.wait(150)
    assert progress == [] and finished == [] and not runner.busy
    runner.shutdown()


def test_search_progress_and_result(qtbot: QtBot) -> None:
    result = TargetSearchResult(TargetSearchStatus.FOUND, 500, CompressionEstimate(1000, 480), 40, {})

    def search(
        target: int, known: Any, token: CancellationToken, progress: ProgressCallback
    ) -> TargetSearchResult:
        progress(ProgressUpdate.of(50, 800, "buscando", 1, 8))
        return result

    runner = EstimateRunner(progress_searcher=search)
    progress, _finished, searched = collect(runner)
    assert runner.can_search and not runner.can_estimate
    runner.start_search(500, {})
    qtbot.waitUntil(lambda: bool(searched), timeout=TIMEOUT)
    assert searched == [(500, result)]
    assert progress and progress[0].step_done == 1 and progress[0].step_total == 8
    runner.shutdown()


def test_old_two_and_three_argument_callbacks_still_work(qtbot: QtBot) -> None:
    result = TargetSearchResult(TargetSearchStatus.FOUND, 500, CompressionEstimate(1000, 480), 40, {})
    runner = EstimateRunner(lambda choice, token: ESTIMATE, None, lambda target, known, token: result)
    progress, finished, searched = collect(runner)
    assert runner.can_estimate and runner.can_search
    runner.start(CHOICE)
    qtbot.waitUntil(lambda: bool(finished), timeout=TIMEOUT)
    runner.start_search(500, {})
    qtbot.waitUntil(lambda: bool(searched), timeout=TIMEOUT)
    assert finished == [(CHOICE, ESTIMATE)] and searched == [(500, result)] and progress == []
    runner.shutdown()


def test_a_runner_without_callbacks_does_nothing(qtbot: QtBot) -> None:
    runner = EstimateRunner()
    assert not runner.can_estimate and not runner.can_search
    runner.start(CHOICE)
    runner.start_search(5, {})
    assert not runner.busy
    runner.shutdown()


def test_a_failure_is_reported_as_none_and_progress_stays_quiet(qtbot: QtBot) -> None:
    def work(choice: CompressChoice, token: CancellationToken, progress: ProgressCallback) -> CompressionEstimate:
        raise RuntimeError("no se escribe en ningún registro con datos del usuario")

    runner = EstimateRunner(progress_estimator=work)
    _progress, finished, _ = collect(runner)
    runner.start(CHOICE)
    qtbot.waitUntil(lambda: bool(finished), timeout=TIMEOUT)
    assert finished == [(CHOICE, None)]
    runner.shutdown()


# -- cierre sin bloqueo ----------------------------------------------------------------------------------


class SlowWorker:
    """Ignora la cancelación hasta que se abre ``gate`` (como una imagen pesada) y limpia al acabar."""

    def __init__(self) -> None:
        self.gate = threading.Event()
        self.started = threading.Event()
        self.cleaned = threading.Event()

    def __call__(self, choice: CompressChoice, token: CancellationToken, progress: ProgressCallback) -> CompressionEstimate:
        self.started.set()
        try:
            self.gate.wait(10)
            if token.is_cancelled():
                raise OperationCancelledError
            return ESTIMATE
        finally:
            self.cleaned.set()  # el temporal real se borra en un ``with`` igual a este ``finally``


def test_detach_returns_quickly_even_if_the_worker_is_slow_and_cleans_up_later(qtbot: QtBot) -> None:
    worker = SlowWorker()
    parent = QObject()
    runner = EstimateRunner(progress_estimator=worker, parent=parent)
    progress, finished, _ = collect(runner)
    runner.start(CHOICE)
    assert worker.started.wait(5)
    began = time.monotonic()
    runner.detach_and_cancel(80)
    elapsed = time.monotonic() - began
    assert elapsed < 0.5  # la interfaz no espera al hilo
    assert runner.parent() is None and runner in estimate_runner._DETACHED  # vive por su cuenta
    assert not worker.cleaned.is_set()
    del parent  # destruir al padre ya no arrastra al ejecutor ni espera a su hilo
    assert shiboken6.isValid(runner)
    worker.gate.set()
    qtbot.waitUntil(lambda: runner not in estimate_runner._DETACHED, timeout=TIMEOUT)
    assert worker.cleaned.is_set()  # el trabajo terminó (y con él, su limpieza)
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
    assert not shiboken6.isValid(runner)  # y el ejecutor se liberó solo
    assert progress == [] and finished == []  # nada llegó al diálogo cerrado


def test_detach_with_a_cooperative_worker_finishes_inside_the_grace_period(qtbot: QtBot) -> None:
    started = threading.Event()

    def work(choice: CompressChoice, token: CancellationToken, progress: ProgressCallback) -> CompressionEstimate:
        started.set()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            token.raise_if_cancelled()
            time.sleep(0.002)
        return ESTIMATE

    parent = QObject()
    runner = EstimateRunner(progress_estimator=work, parent=parent)
    runner.start(CHOICE)
    assert started.wait(5)
    began = time.monotonic()
    runner.detach_and_cancel(500)
    assert time.monotonic() - began < 0.5
    assert runner.parent() is parent and runner not in estimate_runner._DETACHED  # no hizo falta soltarlo
    assert runner._pool.activeThreadCount() == 0 and not runner.busy
    assert runner._token is not None and runner._token.is_cancelled()


def test_detach_blocks_signals_and_ignores_new_work(qtbot: QtBot) -> None:
    runner = EstimateRunner(progress_estimator=lambda c, t, p: ESTIMATE)
    progress, finished, searched = collect(runner)
    runner.detach_and_cancel()
    runner.start(CHOICE)  # un ejecutor cerrado no vuelve a lanzar nada
    qtbot.wait(100)
    assert not runner.busy and progress == [] and finished == [] and searched == []


def test_detach_without_a_running_job_is_immediate(qtbot: QtBot) -> None:
    runner = EstimateRunner(progress_estimator=lambda c, t, p: ESTIMATE)
    began = time.monotonic()
    runner.detach_and_cancel()
    assert time.monotonic() - began < 0.3 and runner not in estimate_runner._DETACHED


def test_shutdown_still_waits_for_the_thread(qtbot: QtBot) -> None:
    worker = SlowWorker()
    runner = EstimateRunner(progress_estimator=worker)
    runner.start(CHOICE)
    assert worker.started.wait(5)
    threading.Timer(0.2, worker.gate.set).start()
    runner.shutdown()
    assert worker.cleaned.is_set() and runner._pool.activeThreadCount() == 0


def test_wait_for_detached_runners_waits_and_frees_them(qtbot: QtBot) -> None:
    worker = SlowWorker()
    runner = EstimateRunner(progress_estimator=worker)
    runner.start(CHOICE)
    assert worker.started.wait(5)
    runner.detach_and_cancel(20)
    assert runner in estimate_runner._DETACHED
    threading.Timer(0.2, worker.gate.set).start()
    wait_for_detached_runners(5000)
    assert worker.cleaned.is_set() and runner not in estimate_runner._DETACHED
