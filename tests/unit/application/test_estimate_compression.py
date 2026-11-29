from __future__ import annotations

from pathlib import Path

import pytest

from application.use_cases.estimate_compression import EstimateRequest
from domain.compression import CompressionEstimate, CompressionLevel
from domain.errors import (
    InvalidCompressionLevelError,
    InvalidCompressionStrengthError,
    NotAPdfError,
    OperationCancelledError,
    UnexpectedError,
)
from tests.support.fakes import CountdownToken
from tests.support.use_case_env import UseCaseEnv

SRC = Path("C:/docs/informe.pdf")


def make_env(pages: int = 6) -> UseCaseEnv:
    env = UseCaseEnv()
    env.add_pdf(SRC, pages)
    return env


def scratch_files(env: UseCaseEnv) -> list[Path]:
    return [p for p in env.files.files if p.name.startswith("estimate-")]


def test_estimate_returns_the_real_size_without_leaving_anything() -> None:
    env = make_env()
    before = env.snapshot()
    original = len(env.files.files[SRC])
    estimate = env.estimate.execute(EstimateRequest(SRC, CompressionLevel.MEDIUM), env.token)
    assert estimate.original_bytes == original
    assert estimate.estimated_bytes == int(original * 0.5)  # lo que escribió el motor
    assert estimate.saved_bytes == original - estimate.estimated_bytes
    assert estimate.reduced and estimate.reduction_percent == pytest.approx(50.0, abs=0.5)
    assert scratch_files(env) == []
    assert not env.began_write()  # no se escribe ningún destino
    env.assert_nothing_left(before)
    assert "store.make_scratch_temp" in env.log.entries


def test_each_level_and_the_custom_strength_reach_the_engine() -> None:
    env = make_env()
    sizes = {
        level: env.estimate.execute(EstimateRequest(SRC, level), env.token).estimated_bytes
        for level in CompressionLevel
    }
    assert sizes[CompressionLevel.HIGH] < sizes[CompressionLevel.MEDIUM] < sizes[CompressionLevel.LOW]
    env.estimate.execute(EstimateRequest(SRC, custom_strength=80), env.token)
    assert env.log.names("pdf.compress.strength") == ["pdf.compress.strength:80"]


def test_a_file_that_cannot_shrink_is_reported_as_not_reduced() -> None:
    env = make_env()
    env.engine.compress_keeps_original = True
    estimate = env.estimate.execute(EstimateRequest(SRC), env.token)
    assert not estimate.reduced and estimate.saved_bytes == 0 and estimate.reduction_percent == 0.0
    assert estimate.estimated_bytes == estimate.original_bytes
    assert scratch_files(env) == []


@pytest.mark.parametrize("k", [1, 2, 3])
def test_cancelling_leaves_no_scratch_file(k: int) -> None:
    env = make_env()
    before = env.snapshot()
    with pytest.raises(OperationCancelledError):
        env.estimate.execute(EstimateRequest(SRC), CountdownToken(k))
    assert scratch_files(env) == []
    env.assert_nothing_left(before)


def test_an_engine_failure_leaves_no_scratch_file(monkeypatch: pytest.MonkeyPatch) -> None:
    env = make_env()
    before = env.snapshot()

    def boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError("fallo del motor")

    monkeypatch.setattr(env.engine, "compress", boom)
    with pytest.raises(UnexpectedError):
        env.estimate.execute(EstimateRequest(SRC), env.token)
    assert scratch_files(env) == []
    env.assert_nothing_left(before)
    assert "store.ocr_temp_removed" in env.log.entries  # el temporal se borró al salir


def test_invalid_choices_or_inputs_fail_before_creating_any_temporary() -> None:
    env = make_env()
    with pytest.raises(InvalidCompressionLevelError):
        env.estimate.execute(EstimateRequest(SRC, "ULTRA"), env.token)
    with pytest.raises(InvalidCompressionStrengthError):
        env.estimate.execute(EstimateRequest(SRC, custom_strength=0), env.token)
    env.files.put(Path("C:/docs/roto.pdf"), b"no es pdf")
    with pytest.raises(NotAPdfError):
        env.estimate.execute(EstimateRequest(Path("C:/docs/roto.pdf")), env.token)
    assert "store.make_scratch_temp" not in env.log.entries


def test_the_estimate_value_object_validates_and_never_divides_by_zero() -> None:
    zero = CompressionEstimate(0, 0)
    assert not zero.reduced and zero.reduction_percent == 0.0 and zero.saved_bytes == 0
    assert not CompressionEstimate(100, 150).reduced
    with pytest.raises(ValueError):
        CompressionEstimate(-1, 0)
    with pytest.raises(ValueError):
        CompressionEstimate(1, -1)
