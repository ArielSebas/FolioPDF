"""Barra de progreso viva en «Comprimir» y cierre inmediato del diálogo durante un cálculo lento."""
from __future__ import annotations

import re
import threading
import time
from collections.abc import Iterator, Mapping
from typing import Any

import pytest
from PySide6.QtWidgets import QApplication, QProgressBar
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
from ui import strings_es
from ui.dialogs.compress_choice import CompressChoice
from ui.dialogs.compress_options_dialog import CompressOptionsDialog
from ui.styles.loader import STYLESHEET_PATH, apply_stylesheet
from ui.workers import estimate_runner
from ui.workers.estimate_runner import wait_for_detached_runners

MIB = 1024 * 1024
SIZE = int(10 * MIB)
TIMEOUT = 5000
MEDIUM = CompressChoice(CompressionLevel.MEDIUM)
TEXT = strings_es.CompressDialog


class Gated:
    """Estimador con avance. Se queda esperando en ``gate`` y, mientras tanto, informa lo que se le pida."""

    def __init__(self, *, cooperative: bool = True) -> None:
        self.gate = threading.Event()
        self.started = threading.Event()
        self.cleaned = threading.Event()
        self.cooperative = cooperative
        self.reports: list[ProgressUpdate] = []
        self.fail = False
        self.result = CompressionEstimate(SIZE, int(SIZE * 0.4))

    def __call__(
        self, choice: CompressChoice, token: CancellationToken, progress: ProgressCallback
    ) -> CompressionEstimate:
        self.started.set()
        try:
            for update in self.reports:
                progress(update)
            deadline = time.monotonic() + 10
            while not self.gate.is_set() and time.monotonic() < deadline:
                if self.cooperative and token.is_cancelled():
                    raise OperationCancelledError
                time.sleep(0.003)
            if self.fail:
                raise RuntimeError("fallo")
            return self.result
        finally:
            self.cleaned.set()


def make(qtbot: QtBot, estimator: Gated | None, size: int = SIZE, **kwargs: Any) -> CompressOptionsDialog:
    dialog = CompressOptionsDialog(
        "informe.pdf", 7, size, progress_estimator=estimator, **kwargs
    )
    qtbot.addWidget(dialog)
    return dialog


def bar(dialog: CompressOptionsDialog) -> QProgressBar:
    return dialog.estimate_progress


def visible(dialog: CompressOptionsDialog) -> bool:
    return bar(dialog).isVisibleTo(dialog)


@pytest.fixture(autouse=True)
def _cleanup() -> Iterator[None]:
    yield
    wait_for_detached_runners(5000)
    QApplication.processEvents()


@pytest.fixture
def styled() -> Iterator[None]:
    app = QApplication.instance()
    assert isinstance(app, QApplication) and apply_stylesheet(app)
    try:
        yield
    finally:
        app.setStyleSheet("")


# -- barra al calcular ------------------------------------------------------------------------------


def test_the_bar_is_thin_has_no_text_and_starts_hidden(qtbot: QtBot) -> None:
    dialog = make(qtbot, None)  # sin estimador la tarjeta ni existe como cálculo
    assert dialog.estimate_progress.objectName() == "estimateProgress"
    assert not dialog.estimate_progress.isTextVisible()
    assert 6 <= dialog.estimate_progress.height() <= 8 or dialog.estimate_progress.maximumHeight() <= 8
    assert not visible(dialog)


def test_the_bar_shows_at_once_in_indeterminate_mode_while_calculating(qtbot: QtBot) -> None:
    estimator = Gated()
    dialog = make(qtbot, estimator)
    dialog.show()
    qtbot.waitUntil(lambda: estimator.started.is_set(), timeout=TIMEOUT)
    assert visible(dialog)
    assert (bar(dialog).minimum(), bar(dialog).maximum()) == (0, 0)  # indeterminada: movimiento desde el inicio
    assert dialog.estimate_summary() == TEXT.ESTIMATE_CALCULATING
    estimator.gate.set()
    qtbot.waitUntil(lambda: dialog.estimate_stack.currentIndex() == 1, timeout=TIMEOUT)


def test_the_bar_is_visible_even_before_the_worker_starts(qtbot: QtBot) -> None:
    dialog = make(qtbot, Gated(), start_delay_ms=5000)  # el hilo aún no arranca
    dialog.show()
    assert visible(dialog) and bar(dialog).maximum() == 0
    assert dialog.estimate_summary() == TEXT.ESTIMATE_CALCULATING


def test_real_progress_switches_to_determinate_mode_and_updates_the_text(qtbot: QtBot) -> None:
    estimator = Gated()
    estimator.reports = [ProgressUpdate.of(45, 100, "Optimizando imágenes")]
    dialog = make(qtbot, estimator)
    dialog.show()
    qtbot.waitUntil(lambda: bar(dialog).maximum() == 100, timeout=TIMEOUT)
    assert (bar(dialog).minimum(), bar(dialog).maximum(), bar(dialog).value()) == (0, 100, 45)
    assert dialog.estimate_summary() == "Calculando peso estimado… 45 %"
    assert visible(dialog)
    estimator.gate.set()
    qtbot.waitUntil(lambda: dialog.estimate_stack.currentIndex() == 1, timeout=TIMEOUT)


def test_the_bar_follows_later_updates_and_never_shows_paths(qtbot: QtBot) -> None:
    estimator = Gated()
    estimator.reports = [ProgressUpdate.of(10, 100, "Analizando imágenes"), ProgressUpdate.of(66, 100, "Guardando")]
    dialog = make(qtbot, estimator)
    dialog.show()
    qtbot.waitUntil(lambda: bar(dialog).value() == 66, timeout=TIMEOUT)
    assert dialog.estimate_summary() == "Calculando peso estimado… 66 %"
    assert "informe" not in dialog.estimate_summary() and "\\" not in dialog.estimate_summary()
    estimator.gate.set()


def test_the_bar_hides_when_the_result_arrives(qtbot: QtBot) -> None:
    estimator = Gated()
    dialog = make(qtbot, estimator)
    dialog.show()
    qtbot.waitUntil(lambda: visible(dialog), timeout=TIMEOUT)
    estimator.gate.set()
    qtbot.waitUntil(lambda: dialog.estimate_stack.currentIndex() == 1, timeout=TIMEOUT)
    assert not visible(dialog)
    assert dialog.cached_estimate() == estimator.result


def test_the_bar_hides_when_the_calculation_fails(qtbot: QtBot) -> None:
    estimator = Gated()
    estimator.fail = True
    dialog = make(qtbot, estimator)
    dialog.show()
    qtbot.waitUntil(lambda: visible(dialog), timeout=TIMEOUT)
    estimator.gate.set()
    qtbot.waitUntil(lambda: dialog.estimate_summary() == TEXT.ESTIMATE_FAILED, timeout=TIMEOUT)
    assert not visible(dialog)


def test_a_late_progress_after_the_result_does_not_bring_the_bar_back(qtbot: QtBot) -> None:
    estimator = Gated()
    dialog = make(qtbot, estimator)
    dialog.show()
    qtbot.waitUntil(lambda: visible(dialog), timeout=TIMEOUT)
    estimator.gate.set()
    qtbot.waitUntil(lambda: dialog.estimate_stack.currentIndex() == 1, timeout=TIMEOUT)
    dialog._on_progress(ProgressUpdate.of(50, 100, "tarde"))
    assert not visible(dialog) and dialog.estimate_stack.currentIndex() == 1
    dialog._on_progress("no es un avance")
    assert not visible(dialog)


def test_manual_hint_release_hint_and_cached_results_have_no_bar(qtbot: QtBot) -> None:
    big = make(qtbot, Gated(), size=500 * MIB)  # PDF grande: solo calcula a petición
    big.show()
    assert big.estimate_summary() == TEXT.ESTIMATE_MANUAL_HINT and not visible(big)
    small = Gated()
    dialog = make(qtbot, small)
    dialog.show()
    qtbot.waitUntil(lambda: visible(dialog), timeout=TIMEOUT)
    small.gate.set()
    qtbot.waitUntil(lambda: dialog.estimate_stack.currentIndex() == 1, timeout=TIMEOUT)
    dialog.custom_radio.setChecked(True)  # otra opción: calcula; volver a la ya calculada
    dialog.radios[CompressionLevel.MEDIUM].setChecked(True)
    assert dialog.estimate_stack.currentIndex() == 1 and not visible(dialog)


def test_pressing_the_slider_down_shows_the_release_hint_without_a_bar(qtbot: QtBot) -> None:
    estimator = Gated()
    dialog = make(qtbot, estimator)
    dialog.show()
    qtbot.waitUntil(lambda: visible(dialog), timeout=TIMEOUT)
    estimator.gate.set()
    qtbot.waitUntil(lambda: dialog.estimate_stack.currentIndex() == 1, timeout=TIMEOUT)
    dialog.custom_radio.setChecked(True)
    dialog.slider.setSliderDown(True)
    dialog._request_estimate()
    assert dialog.estimate_summary() == TEXT.ESTIMATE_RELEASE and not visible(dialog)
    dialog.slider.setSliderDown(False)


# -- búsqueda de peso objetivo ------------------------------------------------------------------------------


def make_search_dialog(qtbot: QtBot, gate: threading.Event, progress_steps: list[ProgressUpdate]) -> CompressOptionsDialog:
    found = CompressionEstimate(SIZE, int(SIZE * 0.4))
    result = TargetSearchResult(TargetSearchStatus.FOUND, int(SIZE * 0.45), found, 60, {60: found})

    def searcher(
        target: int, known: Mapping[int, CompressionEstimate], token: CancellationToken, progress: ProgressCallback
    ) -> TargetSearchResult:
        for update in progress_steps:
            progress(update)
        gate.wait(10)
        return result

    estimator = Gated()
    estimator.gate.set()
    dialog = make(qtbot, estimator, progress_searcher=searcher)
    dialog.show()
    qtbot.waitUntil(lambda: dialog.estimate_stack.currentIndex() == 1, timeout=TIMEOUT)
    dialog.custom_radio.setChecked(True)
    qtbot.waitUntil(lambda: dialog.estimate_stack.currentIndex() == 1 and not visible(dialog), timeout=TIMEOUT)
    return dialog


def test_target_search_shows_the_bar_progress_and_hides_it_at_the_end(qtbot: QtBot) -> None:
    gate = threading.Event()
    dialog = make_search_dialog(qtbot, gate, [ProgressUpdate.of(150, 800, "Guardando", 2, 8)])
    dialog.target_edit.setText("4,5 MB")
    dialog.target_button.click()
    assert visible(dialog) and bar(dialog).maximum() == 0  # de inmediato, indeterminada
    assert dialog.estimate_summary().startswith("Buscando")
    qtbot.waitUntil(lambda: bar(dialog).maximum() == 100, timeout=TIMEOUT)
    assert bar(dialog).value() == 18  # 150 / 800
    assert "prueba 2 de 8" in dialog.estimate_summary() and "18 %" in dialog.estimate_summary()
    assert "4,5 MB" in dialog.estimate_summary()
    gate.set()
    qtbot.waitUntil(lambda: not visible(dialog) and dialog.estimate_stack.currentIndex() == 1, timeout=TIMEOUT)
    assert dialog.slider.value() == 60


def test_a_failed_search_hides_the_bar(qtbot: QtBot) -> None:
    gate = threading.Event()
    gate.set()

    def searcher(target: int, known: Mapping[int, CompressionEstimate], token: CancellationToken, progress: ProgressCallback) -> TargetSearchResult:
        raise RuntimeError("fallo")

    estimator = Gated()
    estimator.gate.set()
    dialog = make(qtbot, estimator, progress_searcher=searcher)
    dialog.show()
    qtbot.waitUntil(lambda: dialog.estimate_stack.currentIndex() == 1, timeout=TIMEOUT)
    dialog.custom_radio.setChecked(True)
    dialog.target_edit.setText("4 MB")
    dialog.target_button.click()
    qtbot.waitUntil(lambda: dialog.estimate_summary() == TEXT.ESTIMATE_FAILED, timeout=TIMEOUT)
    assert not visible(dialog)


# -- tamaño estable ---------------------------------------------------------------------------------------------


def test_the_card_never_changes_height_between_calculating_and_result(qtbot: QtBot, styled: None) -> None:
    estimator = Gated()
    estimator.reports = [ProgressUpdate.of(30, 100, "x")]
    dialog = make(qtbot, estimator)
    dialog.show()
    qtbot.waitUntil(lambda: bar(dialog).maximum() == 100, timeout=TIMEOUT)
    busy_box, busy_dialog = dialog.estimate_box.height(), dialog.height()
    status = dialog.status_label.fontMetrics().lineSpacing()
    assert dialog.estimate_stack.height() >= 2 * status + bar(dialog).height()  # texto + barra caben
    estimator.gate.set()
    qtbot.waitUntil(lambda: dialog.estimate_stack.currentIndex() == 1, timeout=TIMEOUT)
    assert (dialog.estimate_box.height(), dialog.height()) == (busy_box, busy_dialog)
    for text in (TEXT.ESTIMATE_PROGRESS.format(percent=100), TEXT.TARGET_PROGRESS.format(target="999,9 MB", step=8, total=8, percent=100)):
        dialog._show_status(text, busy=True)
        assert dialog.status_label.sizeHint().height() <= dialog.estimate_stack.height()
    assert (dialog.estimate_box.height(), dialog.height()) == (busy_box, busy_dialog)


def test_the_progress_bar_style_uses_theme_tokens_only() -> None:
    raw = STYLESHEET_PATH.read_text(encoding="utf-8")
    block = raw.split("QProgressBar#estimateProgress", 1)[1].split("QFrame", 1)[0]
    assert "@ACCENT@" in block and "@INFO_BORDER@" in block
    assert not re.search(r"#[0-9A-Fa-f]{3,8}\b", block)


def test_summary_and_status_label_stay_compatible(qtbot: QtBot) -> None:
    estimator = Gated()
    dialog = make(qtbot, estimator)
    dialog.show()
    qtbot.waitUntil(lambda: visible(dialog), timeout=TIMEOUT)
    assert dialog.status_label.text() == dialog.estimate_summary()
    estimator.gate.set()
    qtbot.waitUntil(lambda: dialog.estimate_stack.currentIndex() == 1, timeout=TIMEOUT)
    assert " · " in dialog.estimate_summary()


# -- cerrar sin bloquear --------------------------------------------------------------------------------------------


@pytest.mark.parametrize("how", ["accept", "reject", "close"])
def test_closing_during_a_slow_calculation_does_not_block_the_ui(qtbot: QtBot, how: str) -> None:
    estimator = Gated(cooperative=False)  # no atiende la cancelación: tarda hasta que se le deje
    dialog = make(qtbot, estimator)
    dialog.show()
    qtbot.waitUntil(lambda: estimator.started.is_set(), timeout=TIMEOUT)
    runner = dialog._runner
    assert runner is not None
    began = time.monotonic()
    {"accept": dialog.accept, "reject": dialog.reject, "close": dialog.close}[how]()
    dialog.deleteLater()
    QApplication.processEvents()
    assert time.monotonic() - began < 0.6  # antes esperaba hasta que el hilo terminara
    assert not dialog.isVisible()
    assert not estimator.cleaned.is_set()  # el hilo sigue, la interfaz ya no depende de él
    assert runner in estimate_runner._DETACHED
    estimator.gate.set()
    qtbot.waitUntil(lambda: runner not in estimate_runner._DETACHED, timeout=TIMEOUT)
    assert estimator.cleaned.is_set()  # al terminar se hizo la limpieza (el temporal se borra siempre)


def test_closing_a_cooperative_calculation_leaves_nothing_behind(qtbot: QtBot) -> None:
    estimator = Gated()
    dialog = make(qtbot, estimator)
    dialog.show()
    qtbot.waitUntil(lambda: estimator.started.is_set(), timeout=TIMEOUT)
    runner = dialog._runner
    assert runner is not None
    dialog.reject()
    assert runner._pool.activeThreadCount() == 0 and not runner.busy
    assert estimator.cleaned.is_set() and runner not in estimate_runner._DETACHED
    qtbot.wait(100)  # ninguna señal tardía toca el diálogo cerrado
    assert dialog.choice() == MEDIUM


def test_closing_during_a_search_does_not_block_either(qtbot: QtBot) -> None:
    gate = threading.Event()
    started = threading.Event()
    found = CompressionEstimate(SIZE, SIZE // 2)
    result = TargetSearchResult(TargetSearchStatus.FOUND, SIZE // 2, found, 50, {})

    def searcher(target: int, known: Mapping[int, CompressionEstimate], token: CancellationToken, progress: ProgressCallback) -> TargetSearchResult:
        started.set()
        gate.wait(10)  # ignora la cancelación
        return result

    estimator = Gated()
    estimator.gate.set()
    dialog = make(qtbot, estimator, progress_searcher=searcher)
    dialog.show()
    qtbot.waitUntil(lambda: dialog.estimate_stack.currentIndex() == 1, timeout=TIMEOUT)
    dialog.custom_radio.setChecked(True)
    dialog.target_edit.setText("4 MB")
    dialog.target_button.click()
    assert started.wait(5)
    began = time.monotonic()
    dialog.reject()
    dialog.deleteLater()
    QApplication.processEvents()
    assert time.monotonic() - began < 0.6
    gate.set()
    wait_for_detached_runners(5000)
    assert not estimate_runner._DETACHED
