from __future__ import annotations

from pathlib import Path

import pytest

from application.use_cases.compress_pdf import CompressRequest
from domain.compression import CompressionLevel
from domain.errors import (
    DestinationExistsError,
    DestinationIsSourceError,
    InvalidCompressionLevelError,
    NotAPdfError,
    OperationCancelledError,
)
from domain.progress import ProgressUpdate
from tests.support.fakes import CountdownToken
from tests.support.use_case_env import UseCaseEnv, noop_progress

SRC = Path("C:/docs/informe.pdf")
OUT = Path("C:/docs/informe_comprimido.pdf")


def make_env(pages: int = 4) -> UseCaseEnv:
    env = UseCaseEnv()
    env.add_pdf(SRC, pages)
    return env


def test_compress_writes_the_destination_and_reports_the_sizes() -> None:
    env = make_env()
    original = len(env.files.files[SRC])
    result = env.compress.execute(CompressRequest(SRC, OUT, CompressionLevel.MEDIUM), noop_progress, env.token)
    assert result.output_path == OUT
    assert result.original_bytes == original
    assert result.final_bytes == len(env.files.files[OUT]) < original
    assert result.was_reduced and result.pages_processed == 4
    assert result.bytes_saved == original - result.final_bytes
    assert env.files.files[SRC] is not None and env.files.leftover_temps() == []


def test_each_level_reaches_the_engine_and_stronger_levels_weigh_less() -> None:
    sizes: dict[CompressionLevel, int] = {}
    for level in CompressionLevel:
        env = make_env(pages=8)
        sizes[level] = env.compress.execute(CompressRequest(SRC, OUT, level), noop_progress, env.token).final_bytes
        assert env.log.names("pdf.compress") == [f"pdf.compress:{level.value}"]
    assert sizes[CompressionLevel.HIGH] < sizes[CompressionLevel.MEDIUM] < sizes[CompressionLevel.LOW]


def test_the_default_level_is_balanced() -> None:
    env = make_env()
    env.compress.execute(CompressRequest(SRC, OUT), noop_progress, env.token)
    assert env.log.names("pdf.compress") == ["pdf.compress:MEDIUM"]


def test_a_level_given_by_name_is_accepted() -> None:
    env = make_env()
    env.compress.execute(CompressRequest(SRC, OUT, "HIGH"), noop_progress, env.token)
    assert env.log.names("pdf.compress") == ["pdf.compress:HIGH"]


def test_an_invalid_level_fails_before_touching_any_file() -> None:
    env = make_env()
    before = env.snapshot()
    with pytest.raises(InvalidCompressionLevelError):
        env.compress.execute(CompressRequest(SRC, OUT, "ULTRA"), noop_progress, env.token)
    assert not env.began_write()
    env.assert_nothing_left(before)


def test_when_the_engine_cannot_shrink_the_file_the_result_says_so() -> None:
    env = make_env()
    env.engine.compress_keeps_original = True
    result = env.compress.execute(CompressRequest(SRC, OUT), noop_progress, env.token)
    assert not result.was_reduced
    assert result.final_bytes == result.original_bytes
    assert result.bytes_saved == 0 and result.reduction_percent == 0.0
    assert env.files.files[OUT] == env.files.files[SRC]


def test_the_original_is_never_the_destination_nor_silently_replaced() -> None:
    env = make_env()
    with pytest.raises(DestinationIsSourceError):
        env.compress.execute(CompressRequest(SRC, SRC), noop_progress, env.token)
    env.files.put(OUT, b"previo")
    with pytest.raises(DestinationExistsError):
        env.compress.execute(CompressRequest(SRC, OUT), noop_progress, env.token)
    assert env.files.files[OUT] == b"previo" and not env.began_write()
    result = env.compress.execute(CompressRequest(SRC, OUT, overwrite=True), noop_progress, env.token)
    assert env.files.files[OUT] != b"previo" and result.output_path == OUT


def test_an_invalid_input_fails_before_writing() -> None:
    env = UseCaseEnv()
    env.files.put(SRC, b"no es un pdf")
    before = env.snapshot()
    with pytest.raises(NotAPdfError):
        env.compress.execute(CompressRequest(SRC, OUT), noop_progress, env.token)
    assert not env.began_write()
    env.assert_nothing_left(before)


@pytest.mark.parametrize("k", [1, 2, 3])
def test_cancelling_at_any_checkpoint_leaves_nothing_behind(k: int) -> None:
    env = make_env()
    before = env.snapshot()
    with pytest.raises(OperationCancelledError):
        env.compress.execute(CompressRequest(SRC, OUT), noop_progress, CountdownToken(k))
    env.assert_nothing_left(before)


def test_progress_is_reported_from_the_engine() -> None:
    env = make_env()
    updates: list[ProgressUpdate] = []
    env.compress.execute(CompressRequest(SRC, OUT), updates.append, env.token)
    assert [u.stage for u in updates] == ["Analizando imágenes", "Optimizando imágenes", "Guardando"]
    assert updates[-1].percent == 100


def test_the_custom_strength_reaches_the_engine_and_ignores_the_level() -> None:
    env = make_env()
    result = env.compress.execute(
        CompressRequest(SRC, OUT, "ni-siquiera-valido", custom_strength=90), noop_progress, env.token
    )
    assert env.log.names("pdf.compress") == ["pdf.compress:CUSTOM", "pdf.compress.strength:90"]
    assert result.was_reduced


@pytest.mark.parametrize("value", [0, 101, "50", True])
def test_an_invalid_custom_strength_fails_before_touching_any_file(value: object) -> None:
    from domain.errors import InvalidCompressionStrengthError

    env = make_env()
    before = env.snapshot()
    with pytest.raises(InvalidCompressionStrengthError):
        env.compress.execute(CompressRequest(SRC, OUT, custom_strength=value), noop_progress, env.token)
    assert not env.began_write()
    env.assert_nothing_left(before)
