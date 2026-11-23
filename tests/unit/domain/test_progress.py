from __future__ import annotations

import pytest
from pydantic import ValidationError

from domain.progress import MonotonicProgress, ProgressUpdate, compute_percent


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