"""Progreso de la estimación de peso y de la búsqueda de peso objetivo."""
from __future__ import annotations

from pathlib import Path

import pytest

from application.use_cases.estimate_compression import MAX_PROBES, EstimateRequest, TargetRequest
from domain.compression import CompressionLevel, TargetSearchStatus
from domain.errors import OperationCancelledError, UnexpectedError
from domain.progress import ProgressUpdate
from tests.support.fakes import CountdownToken
from tests.support.use_case_env import UseCaseEnv

SRC = Path("C:/docs/informe.pdf")


def make_env(pages: int = 200) -> UseCaseEnv:
    env = UseCaseEnv()
    env.add_pdf(SRC, pages)
    env.engine.custom_factor = lambda strength: 0.9 - 0.008 * strength
    return env


def scratch_files(env: UseCaseEnv) -> list[Path]:
    return [p for p in env.files.files if p.name.startswith("estimate-")]


class Recorder:
    def __init__(self) -> None:
        self.updates: list[ProgressUpdate] = []

    def __call__(self, update: ProgressUpdate) -> None:
        self.updates.append(update)

    @property
    def percents(self) -> list[int]:
        return [update.percent for update in self.updates]


# -- estimación ------------------------------------------------------------------------------------


def test_the_estimate_reports_the_engine_progress_to_the_callback() -> None:
    env = make_env()
    recorder = Recorder()
    estimate = env.estimate.execute(EstimateRequest(SRC, CompressionLevel.MEDIUM), env.token, recorder)
    assert recorder.percents == [33, 66, 100]  # lo que informa el motor, sin tocar nada
    assert [u.stage for u in recorder.updates][-1] == "Guardando"
    assert estimate.estimated_bytes < estimate.original_bytes
    assert scratch_files(env) == []


def test_the_estimate_still_works_without_a_callback_or_with_none() -> None:
    env = make_env()
    without = env.estimate.execute(EstimateRequest(SRC), env.token)
    explicit = env.estimate.execute(EstimateRequest(SRC), env.token, None)
    assert without == explicit
    assert scratch_files(env) == []


def test_the_progress_callback_never_receives_paths() -> None:
    env = make_env()
    recorder = Recorder()
    env.estimate.execute(EstimateRequest(SRC), env.token, recorder)
    for update in recorder.updates:
        assert "informe" not in update.stage and "docs" not in update.stage and "estimate" not in update.stage


@pytest.mark.parametrize("k", [1, 2, 3])
def test_cancelling_a_progress_estimate_removes_the_scratch_file(k: int) -> None:
    env = make_env()
    before = env.snapshot()
    recorder = Recorder()
    with pytest.raises(OperationCancelledError):
        env.estimate.execute(EstimateRequest(SRC), CountdownToken(k), recorder)
    assert scratch_files(env) == []
    env.assert_nothing_left(before)


def test_an_engine_failure_after_some_progress_removes_the_scratch_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env = make_env()
    before = env.snapshot()
    recorder = Recorder()
    real = env.engine.compress

    def partial(source: Path, dest: Path, level: object, progress: object, *rest: object) -> None:
        real(source, dest, level, progress, *rest)  # type: ignore[arg-type]
        raise RuntimeError("fallo tras avanzar")

    monkeypatch.setattr(env.engine, "compress", partial)
    with pytest.raises(UnexpectedError):
        env.estimate.execute(EstimateRequest(SRC), env.token, recorder)
    assert recorder.percents  # llegó a avisar antes de fallar
    assert scratch_files(env) == []
    env.assert_nothing_left(before)


# -- búsqueda de peso objetivo ---------------------------------------------------------------------------


def test_the_search_reports_each_measurement_as_one_monotonic_progress() -> None:
    env = make_env()
    original = len(env.files.files[SRC])
    recorder = Recorder()
    result = env.find_target.execute(TargetRequest(SRC, int(original * 0.4)), env.token, recorder)
    assert result.status is TargetSearchStatus.FOUND
    measurements = len(env.log.names("pdf.compress.strength"))
    assert 2 <= measurements <= MAX_PROBES
    percents = recorder.percents
    assert percents == sorted(percents) and percents[-1] <= 100  # nunca retrocede
    assert all(u.total_units == MAX_PROBES * 100 for u in recorder.updates)
    steps = [u.step_done for u in recorder.updates]
    assert steps == sorted(steps) and set(steps) == set(range(1, measurements + 1))  # prueba 1..N
    assert all(u.step_total == MAX_PROBES for u in recorder.updates)
    assert len(recorder.updates) == 3 * measurements  # tres avances por medición (motor simulado)
    assert scratch_files(env) == []


def test_the_search_combines_the_probe_number_with_the_inner_progress() -> None:
    env = make_env()
    original = len(env.files.files[SRC])
    recorder = Recorder()
    env.find_target.execute(TargetRequest(SRC, int(original * 0.4)), env.token, recorder)
    first, second = recorder.updates[:3], recorder.updates[3:6]
    assert [u.step_done for u in first] == [1, 1, 1] and [u.step_done for u in second] == [2, 2, 2]
    assert first[-1].percent <= second[0].percent  # la segunda medición continúa donde acabó la primera
    assert first[0].done_units == 33 and second[0].done_units == 133  # (prueba - 1) * 100 + avance interno


def test_the_search_without_a_callback_and_a_target_that_already_fits_emit_nothing() -> None:
    env = make_env()
    original = len(env.files.files[SRC])
    without = env.find_target.execute(TargetRequest(SRC, int(original * 0.4)), env.token)
    assert without.status is TargetSearchStatus.FOUND
    recorder = Recorder()
    fits = env.find_target.execute(TargetRequest(SRC, original * 2), env.token, recorder)
    assert fits.status is TargetSearchStatus.ALREADY_FITS and recorder.updates == []


def test_known_estimates_are_not_measured_again_and_report_no_progress() -> None:
    env = make_env()
    original = len(env.files.files[SRC])
    target = int(original * 0.4)
    first = env.find_target.execute(TargetRequest(SRC, target), env.token)
    recorder = Recorder()
    env.find_target.execute(TargetRequest(SRC, target, first.probes), env.token, recorder)
    assert recorder.updates == []  # todo estaba medido: nada que avisar


@pytest.mark.parametrize("k", [1, 2, 4, 9, 14])
def test_cancelling_a_progress_search_leaves_nothing(k: int) -> None:
    env = make_env()
    before = env.snapshot()
    original = len(env.files.files[SRC])
    with pytest.raises(OperationCancelledError):
        env.find_target.execute(TargetRequest(SRC, int(original * 0.4)), CountdownToken(k), Recorder())
    assert scratch_files(env) == []
    env.assert_nothing_left(before)


def test_an_unreachable_target_reports_a_single_measurement() -> None:
    env = make_env()
    recorder = Recorder()
    result = env.find_target.execute(TargetRequest(SRC, 10), env.token, recorder)
    assert result.status is TargetSearchStatus.UNREACHABLE
    assert {u.step_done for u in recorder.updates} == {1}
    assert scratch_files(env) == []
