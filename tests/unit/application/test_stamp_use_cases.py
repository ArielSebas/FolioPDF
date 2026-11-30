"""Casos de uso de numerar y marca de agua con motor y archivos simulados."""
from __future__ import annotations

from pathlib import Path

import pytest

from application.cancellation import ThreadingCancellationToken
from application.use_cases.add_page_numbers import PageNumbersRequest
from application.use_cases.add_watermark import WatermarkRequest
from domain.errors import (
    DestinationExistsError,
    DestinationIsSourceError,
    OperationCancelledError,
    PageOutOfBounds,
)
from domain.page_numbers import PageNumberOptions, PageNumberScope
from domain.watermark import WatermarkOptions, WatermarkScope
from tests.support.use_case_env import UseCaseEnv, noop_progress

SRC = Path("C:/docs/informe.pdf")
DST = Path("C:/docs/informe_numerado.pdf")


def make_env() -> UseCaseEnv:
    env = UseCaseEnv()
    env.add_pdf(SRC, 5)
    return env


def test_numbering_writes_the_copy_and_reports_the_pages() -> None:
    env = make_env()
    options = PageNumberOptions(scope=PageNumberScope.SKIP_FIRST)
    result = env.add_page_numbers.execute(
        PageNumbersRequest(SRC, DST, options), noop_progress, env.token
    )
    assert (result.output_path, result.pages_numbered, result.total_pages) == (DST, 4, 5)
    assert DST in env.files.files and env.files.leftover_temps() == []
    assert [s.page_index for s in env.engine.page_number_plans[0].stamps] == [1, 2, 3, 4]


def test_watermark_writes_the_copy_and_reports_the_pages() -> None:
    env = make_env()
    options = WatermarkOptions("BORRADOR", scope=WatermarkScope.CUSTOM, range_text="2-3")
    result = env.add_watermark.execute(WatermarkRequest(SRC, DST, options), noop_progress, env.token)
    assert (result.pages_marked, result.total_pages) == (2, 5)
    assert env.engine.watermark_plans[0].pages == (1, 2)


def test_invalid_range_fails_before_writing_anything() -> None:
    env = make_env()
    before = env.snapshot()
    options = WatermarkOptions("X", scope=WatermarkScope.CUSTOM, range_text="9")
    with pytest.raises(PageOutOfBounds):
        env.add_watermark.execute(WatermarkRequest(SRC, DST, options), noop_progress, env.token)
    env.assert_nothing_left(before)


def test_destination_rules_are_enforced() -> None:
    env = make_env()
    env.files.put(DST, b"existente")
    with pytest.raises(DestinationExistsError):
        env.add_page_numbers.execute(
            PageNumbersRequest(SRC, DST, PageNumberOptions()), noop_progress, env.token
        )
    with pytest.raises(DestinationIsSourceError):
        env.add_watermark.execute(
            WatermarkRequest(SRC, SRC, WatermarkOptions("X"), overwrite=True), noop_progress, env.token
        )


def test_cancelling_leaves_nothing_behind() -> None:
    env = make_env()
    before = env.snapshot()
    token = ThreadingCancellationToken()
    token.cancel()
    with pytest.raises(OperationCancelledError):
        env.add_page_numbers.execute(
            PageNumbersRequest(SRC, DST, PageNumberOptions()), noop_progress, token
        )
    env.assert_nothing_left(before)
