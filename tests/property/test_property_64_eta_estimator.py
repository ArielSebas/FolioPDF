"""Property 64: tiempos del progreso (transcurrido y restante de la etapa).

Para cualquier secuencia de avances y de esperas, el transcurrido es la suma de las esperas, el
restante nunca es negativo, y no se estima ni se dice "calculando" en etapas cortas.
"""
from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from domain.progress import MIN_STEPS_FOR_ESTIMATE, EtaEstimator, ProgressUpdate

STAGES = st.sampled_from(["Analizando páginas", "Reconociendo texto", "Convirtiendo a Word"])
WAITS = st.floats(min_value=0.0, max_value=600.0, allow_nan=False, allow_infinity=False)


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


@given(
    total=st.integers(min_value=1, max_value=60),
    steps=st.lists(st.tuples(st.integers(min_value=0, max_value=60), WAITS), max_size=40),
    stage=STAGES,
)
def test_property_64_estimates_are_consistent(
    total: int, steps: list[tuple[int, float]], stage: str
) -> None:
    clock = _Clock()
    estimator = EtaEstimator(clock)
    waited = 0.0
    for done, wait in steps:
        clock.now += wait
        waited += wait
        estimator.update(ProgressUpdate.of(1, 100, stage, min(done, total), total))
        snapshot = estimator.snapshot()
        assert snapshot.elapsed_s == pytest.approx(waited)
        assert snapshot.remaining_s is None or snapshot.remaining_s >= 0
        assert not (snapshot.calculating and snapshot.remaining_s is not None)
        if total <= MIN_STEPS_FOR_ESTIMATE:
            assert snapshot.remaining_s is None and not snapshot.calculating


@given(
    done=st.one_of(st.none(), st.integers(min_value=-2, max_value=10)),
    total=st.one_of(st.none(), st.integers(min_value=-2, max_value=10)),
)
def test_property_64_step_fields_are_valid_only_together_and_in_range(
    done: int | None, total: int | None
) -> None:
    valid = (done is None and total is None) or (
        done is not None and total is not None and 0 <= done <= total and total >= 1
    )
    if valid:
        update = ProgressUpdate.of(1, 2, "x", done, total)
        assert (update.step_done, update.step_total) == (done, total)
    else:
        with pytest.raises(ValidationError):
            ProgressUpdate.of(1, 2, "x", done, total)
