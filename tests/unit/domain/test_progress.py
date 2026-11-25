from __future__ import annotations

import pytest
from pydantic import ValidationError

from domain.progress import (
    EtaEstimator,
    MonotonicProgress,
    ProgressUpdate,
    TimeEstimate,
    compute_percent,
)


@pytest.mark.parametrize(
    "done,total,expected",
    [
        (0, 1, 0),
        (1, 1, 100),
        (0, 10, 0),
        (1, 3, 33),
        (2, 3, 66),
        (3, 3, 100),
        (999, 1000, 99),
        (1, 1000, 0),
        (7, 8, 87),
        (12, 10, 100),  # la estimación cambió: se limita a 100
    ],
)
def test_compute_percent_is_floor_bounded_to_100(done: int, total: int, expected: int) -> None:
    assert compute_percent(done, total) == expected


@pytest.mark.parametrize("done,total", [(0, 0), (1, -1), (-1, 5)])
def test_compute_percent_rejects_invalid_units(done: int, total: int) -> None:
    with pytest.raises(ValueError):
        compute_percent(done, total)


def test_update_computes_percent_and_keeps_stage() -> None:
    update = ProgressUpdate.of(1, 3, "Analizando páginas")
    assert (update.done_units, update.total_units, update.percent) == (1, 3, 33)
    assert update.stage == "Analizando páginas"


@pytest.mark.parametrize("stage", ["", "x" * 81])
def test_stage_must_have_1_to_80_characters(stage: str) -> None:
    with pytest.raises(ValidationError):
        ProgressUpdate.of(1, 2, stage)


def test_stage_of_exactly_1_and_80_characters_is_valid() -> None:
    assert ProgressUpdate.of(1, 2, "x").stage == "x"
    assert len(ProgressUpdate.of(1, 2, "ñ" * 80).stage) == 80


def test_update_is_immutable_and_strict() -> None:
    update = ProgressUpdate.of(1, 2, "a")
    with pytest.raises(ValidationError):
        update.percent = 99
    with pytest.raises(ValidationError):
        ProgressUpdate(done_units=1, total_units=2, percent=50.0, stage="a")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        ProgressUpdate(done_units=1, total_units=2, percent=10, stage="a")  # menor al calculado


def test_monotonic_progress_never_goes_back_when_the_estimate_changes() -> None:
    progress = MonotonicProgress()
    first = progress.report(5, 10, "Convirtiendo")  # 50 %
    grown = progress.report(6, 20, "Convirtiendo")  # el total creció: 30 % bruto
    assert (first.percent, grown.percent) == (50, 50)
    assert grown.done_units == 6 and grown.total_units == 20
    assert progress.last_percent == 50


def test_monotonic_progress_advances_and_ends_at_100() -> None:
    progress = MonotonicProgress()
    percents = [progress.report(done, 4, "Procesando").percent for done in range(5)]
    assert percents == [0, 25, 50, 75, 100]

# --- Avance dentro de la etapa (step_done / step_total) -------------------------------------


def test_step_fields_are_optional_and_default_to_none() -> None:
    update = ProgressUpdate.of(1, 3, "Analizando páginas")
    assert (update.step_done, update.step_total) == (None, None)
    legacy = ProgressUpdate(done_units=1, total_units=3, percent=33, stage="x")
    assert (legacy.step_done, legacy.step_total) == (None, None)


def test_step_fields_are_carried_by_of_and_by_monotonic_progress() -> None:
    assert ProgressUpdate.of(2, 8, "Etapa", 2, 5).step_done == 2
    update = MonotonicProgress().report(2, 8, "Etapa", 2, 5)
    assert (update.step_done, update.step_total) == (2, 5)
    assert MonotonicProgress().report(2, 8, "Etapa").step_total is None


@pytest.mark.parametrize(
    ("step_done", "step_total"), [(1, None), (None, 3), (4, 3), (-1, 3), (0, 0)]
)
def test_inconsistent_step_values_are_rejected(step_done: int | None, step_total: int | None) -> None:
    with pytest.raises(ValidationError):
        ProgressUpdate.of(1, 3, "x", step_done, step_total)


def test_a_step_total_of_one_with_zero_done_is_a_valid_phase_start() -> None:
    assert ProgressUpdate.of(0, 3, "Guardando", 0, 1).step_done == 0


# --- EtaEstimator --------------------------------------------------------------------------


class _Clock:
    def __init__(self) -> None:
        self.now = 1_000.0

    def __call__(self) -> float:
        return self.now


def _update(stage: str, done: int | None, total: int | None) -> ProgressUpdate:
    return ProgressUpdate.of(1, 100, stage, done, total)


def test_elapsed_counts_from_creation_even_without_updates() -> None:
    clock = _Clock()
    estimator = EtaEstimator(clock)
    clock.now += 42.5
    assert estimator.snapshot() == TimeEstimate(42.5)


def test_one_step_phase_shows_only_elapsed_time() -> None:
    clock = _Clock()
    estimator = EtaEstimator(clock)
    estimator.update(_update("Guardando", 0, 1))
    clock.now += 7
    assert estimator.snapshot() == TimeEstimate(7.0)


def test_updates_without_steps_show_only_elapsed_time() -> None:
    clock = _Clock()
    estimator = EtaEstimator(clock)
    estimator.update(_update("Fusionando", None, None))
    clock.now += 3
    assert estimator.snapshot() == TimeEstimate(3.0)


def test_phase_with_few_pages_never_says_calculating() -> None:
    clock = _Clock()
    estimator = EtaEstimator(clock)
    for done in range(0, 4):
        estimator.update(_update("Convirtiendo", done, 3))
        clock.now += 2
        assert estimator.snapshot().calculating is False
        assert estimator.snapshot().remaining_s is None


def test_long_phase_says_calculating_until_three_pages_are_done() -> None:
    clock = _Clock()
    estimator = EtaEstimator(clock)
    estimator.update(_update("Reconociendo texto", 0, 25))
    for done in (0, 1, 2):
        estimator.update(_update("Reconociendo texto", done, 25))
        clock.now += 10
        snapshot = estimator.snapshot()
        assert snapshot.calculating is True and snapshot.remaining_s is None


def test_remaining_time_uses_the_pace_of_the_current_phase() -> None:
    clock = _Clock()
    estimator = EtaEstimator(clock)
    estimator.update(_update("Reconociendo texto", 0, 25))  # la etapa empieza ahora
    clock.now += 30  # 3 páginas en 30 s: 10 s por página
    estimator.update(_update("Reconociendo texto", 3, 25))
    snapshot = estimator.snapshot()
    assert snapshot.calculating is False
    assert snapshot.remaining_s == pytest.approx(220.0)  # 22 páginas restantes


def test_a_new_phase_restarts_its_own_pace() -> None:
    clock = _Clock()
    estimator = EtaEstimator(clock)
    estimator.update(_update("Reconociendo texto", 0, 10))
    clock.now += 100
    estimator.update(_update("Reconociendo texto", 10, 10))
    estimator.update(_update("Creando el documento Word", 0, 10))
    clock.now += 3  # 3 páginas en 3 s
    estimator.update(_update("Creando el documento Word", 3, 10))
    snapshot = estimator.snapshot()
    assert snapshot.elapsed_s == pytest.approx(103.0)
    assert snapshot.remaining_s == pytest.approx(7.0)


def test_phase_without_start_notice_measures_from_its_first_update() -> None:
    clock = _Clock()
    estimator = EtaEstimator(clock)
    clock.now += 5
    estimator.update(_update("Analizando páginas", 1, 10))  # primera página ya hecha
    clock.now += 4
    estimator.update(_update("Analizando páginas", 3, 10))  # 2 páginas más en 4 s
    assert estimator.snapshot().remaining_s == pytest.approx(14.0)  # 7 páginas a 2 s


def test_finished_phase_has_nothing_left() -> None:
    clock = _Clock()
    estimator = EtaEstimator(clock)
    estimator.update(_update("Convirtiendo", 0, 8))
    clock.now += 8
    estimator.update(_update("Convirtiendo", 8, 8))
    assert estimator.snapshot().remaining_s == 0.0


def test_min_steps_must_be_positive() -> None:
    with pytest.raises(ValueError):
        EtaEstimator(_Clock(), min_steps=0)
