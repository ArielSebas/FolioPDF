"""``ProgressPanel``: etapa con página actual, tiempos y ciclo de vida del reloj de 1 s."""
from __future__ import annotations

import pytest
from PySide6.QtWidgets import QWidget
from pytestqt.qtbot import QtBot
from shiboken6 import isValid

from domain.progress import MAX_STAGE_CHARS, ProgressUpdate, TimeEstimate
from ui import strings_es
from ui.widgets.progress_panel import (
    ProgressPanel,
    format_elapsed,
    format_remaining,
    stage_text,
    time_text,
)

TEXT = strings_es.Dialogs


class FakeClock:
    def __init__(self) -> None:
        self.now = 500.0

    def __call__(self) -> float:
        return self.now


def update(stage: str, step_done: int | None, step_total: int | None, percent_of: int = 10) -> ProgressUpdate:
    return ProgressUpdate.of(percent_of, 100, stage, step_done, step_total)


# --- Formatos ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [(0, "00:00"), (59.9, "00:59"), (61, "01:01"), (3_599, "59:59"), (3_600, "1:00:00"), (3_725, "1:02:05")],
)
def test_format_elapsed(seconds: float, expected: str) -> None:
    assert format_elapsed(seconds) == expected


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        (0.2, "5 s"),
        (12, "15 s"),
        (57, "1 min"),
        (90, "2 min"),
        (600, "10 min"),
        (3_600, "1 h 0 min"),
        (5_400, "1 h 30 min"),
    ],
)
def test_format_remaining(seconds: float, expected: str) -> None:
    assert format_remaining(seconds) == expected


def test_time_text_plain_elapsed_when_there_is_nothing_to_estimate() -> None:
    assert time_text(TimeEstimate(75.0)) == "Tiempo transcurrido: 01:15"


def test_time_text_says_calculating_only_when_asked() -> None:
    assert "Calculando" in time_text(TimeEstimate(10.0, calculating=True))
    assert "Calculando" not in time_text(TimeEstimate(10.0))


def test_time_text_with_estimate_and_when_finished() -> None:
    assert time_text(TimeEstimate(65.0, remaining_s=120.0)) == (
        "Tiempo transcurrido: 01:05 · Restante de esta etapa: ≈ 2 min"
    )
    assert "Restante" not in time_text(TimeEstimate(65.0, remaining_s=0.0))


def test_time_text_while_cancelling_warns_it_may_take_a_few_seconds() -> None:
    assert "unos segundos" in time_text(TimeEstimate(5.0, remaining_s=30.0), cancelling=True)


def test_stage_text_shows_current_page_of_total() -> None:
    assert stage_text(update("Convirtiendo a Word", 7, 25)) == "Convirtiendo a Word · Página 7 de 25"


@pytest.mark.parametrize(("done", "total"), [(None, None), (0, 25), (1, 1), (0, 1)])
def test_stage_text_omits_the_page_when_it_does_not_apply(done: int | None, total: int | None) -> None:
    assert stage_text(update("Guardando el archivo Word", done, total)) == "Guardando el archivo Word"


def test_stage_text_never_cuts_the_page_numbers_and_fits_the_limit() -> None:
    long_stage = "E" * MAX_STAGE_CHARS
    text = stage_text(update(long_stage, 123, 456))
    assert len(text) <= MAX_STAGE_CHARS
    assert text.endswith("Página 123 de 456")


# --- Panel y reloj -----------------------------------------------------------------------


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def panel(qtbot: QtBot, clock: FakeClock) -> ProgressPanel:
    widget = ProgressPanel(clock=clock)
    qtbot.addWidget(widget)
    return widget


def test_start_runs_the_clock_and_shows_elapsed_time(panel: ProgressPanel, clock: FakeClock) -> None:
    panel.start("Preparando…")
    assert panel.clock_is_running
    assert panel.time_label.text() == "Tiempo transcurrido: 00:00"
    clock.now += 83
    panel._on_tick()
    assert panel.time_label.text() == "Tiempo transcurrido: 01:23"


def test_progress_updates_show_stage_with_page_and_clean_elapsed_for_one_step(
    panel: ProgressPanel, clock: FakeClock
) -> None:
    panel.start()
    panel.update_progress(update("Convirtiendo a Word", 7, 25, 40))
    assert panel.stage_label.text() == "Convirtiendo a Word · Página 7 de 25"
    assert panel.bar.value() == 40
    panel.update_progress(update("Guardando el archivo Word", 0, 1, 98))
    assert panel.stage_label.text() == "Guardando el archivo Word"
    assert panel.time_label.text() == "Tiempo transcurrido: 00:00"  # sin "calculando…"


def test_remaining_time_appears_after_three_pages_of_a_long_phase(
    panel: ProgressPanel, clock: FakeClock
) -> None:
    panel.start()
    panel.update_progress(update("Reconociendo texto", 0, 25))
    assert "Calculando" in panel.time_label.text()
    clock.now += 30
    panel.update_progress(update("Reconociendo texto", 3, 25))
    assert panel.time_label.text() == (
        "Tiempo transcurrido: 00:30 · Restante de esta etapa: ≈ 4 min"  # 22 páginas a 10 s
    )


def test_finish_stops_the_clock_and_hides_the_panel(panel: ProgressPanel, clock: FakeClock) -> None:
    panel.start()
    panel.finish()
    assert not panel.clock_is_running
    assert panel.isHidden()
    shown = panel.time_label.text()
    clock.now += 99
    panel._on_tick()  # un tick tardío no hace nada
    panel.update_progress(update("Convirtiendo a Word", 5, 25))  # ni un avance tardío
    assert panel.time_label.text() == shown
    assert not panel.clock_is_running


def test_start_after_finish_restarts_the_clock_from_zero(panel: ProgressPanel, clock: FakeClock) -> None:
    panel.start()
    clock.now += 50
    panel.finish()
    clock.now += 1_000
    panel.start()
    assert panel.clock_is_running
    assert panel.time_label.text() == "Tiempo transcurrido: 00:00"


def test_cancelling_disables_the_button_and_explains_the_wait(panel: ProgressPanel, clock: FakeClock) -> None:
    panel.start()
    panel.cancel_button.click()
    assert not panel.cancel_button.isEnabled()
    assert panel.cancel_button.text() == TEXT.CANCELLING
    clock.now += 4
    panel._on_tick()
    assert panel.time_label.text() == (
        "Cancelando… puede tardar unos segundos. Tiempo transcurrido: 00:04"
    )
    assert panel.clock_is_running  # sigue contando hasta que termine la operación
    panel.finish()
    assert not panel.clock_is_running


def test_hiding_the_panel_stops_the_clock(panel: ProgressPanel) -> None:
    panel.start()
    panel.hide()
    assert not panel.clock_is_running


def test_closing_the_panel_stops_the_clock(panel: ProgressPanel) -> None:
    panel.start()
    panel.close()
    assert not panel.clock_is_running


def test_hiding_the_parent_window_does_not_kill_the_clock(qtbot: QtBot, clock: FakeClock) -> None:
    """Al minimizar la ventana Qt oculta a los hijos; la operación sigue y el reloj también."""
    window = QWidget()
    qtbot.addWidget(window)
    panel = ProgressPanel(window, clock=clock)
    window.show()
    panel.start()
    window.hide()
    assert panel.clock_is_running
    window.show()
    clock.now += 10
    panel._on_tick()
    assert panel.time_label.text() == "Tiempo transcurrido: 00:10"


def test_destroying_the_panel_leaves_no_active_timer(qtbot: QtBot, clock: FakeClock) -> None:
    panel = ProgressPanel(clock=clock)
    panel.start()
    timer = panel._timer
    panel.close()
    panel.deleteLater()
    qtbot.wait(1_500)  # supera un tick de 1 s: sin errores por callbacks sobre el widget borrado
    # El temporizador es hijo del panel: si sigue vivo no está activo y si no, ya no existe.
    assert not isValid(timer) or not timer.isActive()


def test_new_strings_live_in_the_catalog() -> None:
    for name in (
        "PROGRESS_PAGE_OF",
        "PROGRESS_ELAPSED",
        "PROGRESS_ELAPSED_REMAINING",
        "PROGRESS_ELAPSED_CALCULATING",
        "PROGRESS_CANCELLING_NOTE",
        "PROGRESS_REMAINING_SECONDS",
        "PROGRESS_REMAINING_MINUTES",
        "PROGRESS_REMAINING_HOURS",
    ):
        assert getattr(TEXT, name)
