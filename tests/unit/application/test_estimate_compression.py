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


# --- búsqueda del peso objetivo -----------------------------------------------------------------

from application.use_cases.estimate_compression import TargetRequest  # noqa: E402
from domain.compression import TargetSearchStatus  # noqa: E402
from domain.errors import InvalidTargetSizeError  # noqa: E402


def target_env() -> tuple[UseCaseEnv, int]:
    env = make_env(pages=200)
    env.engine.custom_factor = lambda strength: 0.9 - 0.008 * strength  # 0,892 ... 0,1
    return env, len(env.files.files[SRC])


def real_size(original: int, strength: int) -> int:
    return int(original * (0.9 - 0.008 * strength))


def evaluations(env: UseCaseEnv) -> int:
    return len(env.log.names("pdf.compress.strength"))


def test_the_search_finds_the_smallest_strength_that_fits_in_few_evaluations() -> None:
    env, original = target_env()
    for share in (0.15, 0.3, 0.5, 0.8):
        target = int(original * share)
        env2, _ = target_env()
        result = env2.find_target.execute(TargetRequest(SRC, target), env2.token)
        expected = min(s for s in range(1, 101) if real_size(original, s) <= target)
        assert result.status is TargetSearchStatus.FOUND and result.strength == expected
        assert result.estimate.estimated_bytes == real_size(original, expected) <= target
        if expected > 1:
            assert real_size(original, expected - 1) > target  # con menos intensidad no entra
        assert evaluations(env2) <= 8
        assert set(result.probes) >= {100, expected}  # alimenta la caché del diálogo
        assert scratch_files(env2) == []
    del env


def test_it_fails_fast_when_even_100_does_not_reach_the_target() -> None:
    env, original = target_env()
    result = env.find_target.execute(TargetRequest(SRC, 10), env.token)
    assert result.status is TargetSearchStatus.UNREACHABLE and result.strength is None
    assert evaluations(env) == 1 and env.log.names("pdf.compress.strength") == ["pdf.compress.strength:100"]
    assert result.estimate.estimated_bytes == real_size(original, 100)  # el mínimo real
    assert scratch_files(env) == []


def test_an_original_that_already_fits_is_answered_without_compressing() -> None:
    env, original = target_env()
    for target in (original, original + 1, original * 5):
        result = env.find_target.execute(TargetRequest(SRC, target), env.token)
        assert result.status is TargetSearchStatus.ALREADY_FITS
        assert result.estimate.estimated_bytes == original
    assert evaluations(env) == 0 and "store.make_scratch_temp" not in env.log.entries


def test_known_estimates_are_reused() -> None:
    env, original = target_env()
    target = int(original * 0.4)
    first = env.find_target.execute(TargetRequest(SRC, target), env.token)
    done = evaluations(env)
    again = env.find_target.execute(TargetRequest(SRC, target, first.probes), env.token)
    assert evaluations(env) == done  # ni una medición nueva
    assert again.strength == first.strength
    partial = {100: first.probes[100]}
    env.find_target.execute(TargetRequest(SRC, target, partial), env.token)
    assert evaluations(env) - done <= 7  # el 100 % ya estaba
    assert env.log.names("pdf.compress.strength")[done] != "pdf.compress.strength:100"


@pytest.mark.parametrize("k", [1, 2, 4, 9, 14])
def test_cancelling_the_search_leaves_nothing(k: int) -> None:
    env, original = target_env()
    before = env.snapshot()
    with pytest.raises(OperationCancelledError):
        env.find_target.execute(TargetRequest(SRC, int(original * 0.4)), CountdownToken(k))
    assert scratch_files(env) == []
    env.assert_nothing_left(before)


def test_an_engine_failure_during_the_search_leaves_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    env, original = target_env()
    before = env.snapshot()

    def boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError("fallo")

    monkeypatch.setattr(env.engine, "compress", boom)
    with pytest.raises(UnexpectedError):
        env.find_target.execute(TargetRequest(SRC, int(original * 0.4)), env.token)
    env.assert_nothing_left(before)


@pytest.mark.parametrize("target", [0, -1])
def test_an_invalid_target_is_rejected(target: int) -> None:
    env, _ = target_env()
    with pytest.raises(InvalidTargetSizeError):
        env.find_target.execute(TargetRequest(SRC, target), env.token)
