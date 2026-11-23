from __future__ import annotations

import pytest
from pydantic import ValidationError

from domain.config import DEFAULT_TEXT_THRESHOLD
from domain.errors import ErrorCode, InvalidMetricsError, InvalidThresholdError
from domain.scan_policy import PageClass, PageMetrics, ScanDetectionPolicy, count_non_blank


def test_default_threshold_is_20() -> None:
    assert DEFAULT_TEXT_THRESHOLD == 20
    assert ScanDetectionPolicy().text_threshold == 20


@pytest.mark.parametrize(
    "chars,images,expected",
    [
        (19, 1, PageClass.SCANNED),
        (20, 1, PageClass.TEXT),
        (21, 1, PageClass.TEXT),
        (19, 0, PageClass.EMPTY),
        (20, 0, PageClass.TEXT),
        (21, 0, PageClass.TEXT),
        (0, 0, PageClass.EMPTY),
        (0, 3, PageClass.SCANNED),
        (500, 10, PageClass.TEXT),
    ],
)
def test_classification_at_the_threshold_edge(chars: int, images: int, expected: PageClass) -> None:
    policy = ScanDetectionPolicy()
    assert policy.classify(PageMetrics(non_blank_chars=chars, raster_images=images)) is expected


def test_threshold_zero_classifies_everything_as_text() -> None:
    policy = ScanDetectionPolicy(0)
    assert policy.classify(PageMetrics(non_blank_chars=0, raster_images=0)) is PageClass.TEXT


def test_custom_threshold_replaces_the_default() -> None:
    metrics = PageMetrics(non_blank_chars=30, raster_images=1)
    assert ScanDetectionPolicy(31).classify(metrics) is PageClass.SCANNED
    assert ScanDetectionPolicy(30).classify(metrics) is PageClass.TEXT


@pytest.mark.parametrize(
    "text,expected",
    [
        ("", 0),
        ("abc", 3),
        ("a b\tc\nd", 4),
        ("a\u00a0b", 2),  # espacio de no separación (Zs)
        ("a\u2003b\u3000c", 3),  # em space, espacio ideográfico
        ("a\u2028b\u2029c", 3),  # separadores de línea y párrafo (Zl, Zp)
        ("a\x00b\x07c\x1fd\x7fe\x85f", 6),  # controles (Cc) no cuentan; \x85 también es Cc
        ("ñ á ü 漢 😀", 5),
        ("a\u200bb", 3),  # espacio de ancho cero (Cf): sí cuenta
        ("   \t\r\n  ", 0),
    ],
)
def test_count_non_blank(text: str, expected: int) -> None:
    assert count_non_blank(text) == expected


@pytest.mark.parametrize(
    "kwargs,metric,value",
    [
        ({"non_blank_chars": -1, "raster_images": 0}, "non_blank_chars", -1),
        ({"non_blank_chars": 0, "raster_images": -5}, "raster_images", -5),
        ({"non_blank_chars": -2, "raster_images": -3}, "non_blank_chars", -2),
    ],
)
def test_negative_metrics_are_rejected_and_identified(
    kwargs: dict[str, int], metric: str, value: int
) -> None:
    with pytest.raises(InvalidMetricsError) as info:
        PageMetrics(**kwargs)
    assert info.value.code is ErrorCode.INVALID_METRICS
    assert (info.value.metric, info.value.value) == (metric, value)


@pytest.mark.parametrize("threshold", [-1, -20, -1000])
def test_negative_threshold_is_rejected_and_identified(threshold: int) -> None:
    with pytest.raises(InvalidThresholdError) as info:
        ScanDetectionPolicy(threshold)
    assert info.value.threshold == threshold


def test_metrics_are_immutable_strict_and_closed() -> None:
    metrics = PageMetrics(non_blank_chars=1, raster_images=0)
    with pytest.raises(ValidationError):
        metrics.raster_images = 3
    with pytest.raises(ValidationError):
        PageMetrics(non_blank_chars=1.5, raster_images=0)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        PageMetrics(non_blank_chars=1, raster_images=0, extra=1)  # type: ignore[call-arg]