"""Property 21: La clasificación es determinista.

**Validates: Requirements 5.5**
"""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from domain.scan_policy import PageMetrics, ScanDetectionPolicy

COUNTS = st.integers(min_value=0, max_value=10_000_000)


@given(chars=COUNTS, images=COUNTS, threshold=COUNTS)
def test_property_21_classification_is_deterministic(
    chars: int, images: int, threshold: int
) -> None:
    metrics = PageMetrics(non_blank_chars=chars, raster_images=images)
    policy = ScanDetectionPolicy(threshold)

    results = {
        policy.classify(metrics),
        policy.classify(metrics),
        ScanDetectionPolicy(threshold).classify(metrics),  # instancia distinta
        ScanDetectionPolicy(threshold).classify(
            PageMetrics(non_blank_chars=chars, raster_images=images)  # métricas equivalentes
        ),
    }
    assert len(results) == 1