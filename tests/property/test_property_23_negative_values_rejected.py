"""Property 23: Métricas o umbral negativos se rechazan sin clasificación.

**Validates: Requirements 5.8, 5.9**
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from domain.errors import InvalidMetricsError, InvalidThresholdError
from domain.scan_policy import PageMetrics, ScanDetectionPolicy

NEGATIVE = st.integers(max_value=-1)
NON_NEGATIVE = st.integers(min_value=0, max_value=10_000_000)


@given(
    chars=st.one_of(NEGATIVE, NON_NEGATIVE),
    images=st.one_of(NEGATIVE, NON_NEGATIVE),
)
def test_property_23_negative_metrics_are_rejected_and_identified(
    chars: int, images: int
) -> None:
    if chars >= 0 and images >= 0:
        PageMetrics(non_blank_chars=chars, raster_images=images)  # válidas: no lanzan
        return
    with pytest.raises(InvalidMetricsError) as info:
        PageMetrics(non_blank_chars=chars, raster_images=images)
    expected_metric, expected_value = (
        ("non_blank_chars", chars) if chars < 0 else ("raster_images", images)
    )
    assert (info.value.metric, info.value.value) == (expected_metric, expected_value)


@given(threshold=NEGATIVE)
def test_property_23_negative_threshold_is_rejected_and_identified(threshold: int) -> None:
    with pytest.raises(InvalidThresholdError) as info:
        ScanDetectionPolicy(threshold)
    assert info.value.threshold == threshold