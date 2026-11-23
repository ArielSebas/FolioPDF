"""Property 20: Clasificación total, exclusiva y conforme a las reglas.

**Validates: Requirements 5.1, 5.2, 5.3, 5.4**
"""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from domain.scan_policy import PageClass, PageMetrics, ScanDetectionPolicy

COUNTS = st.integers(min_value=0, max_value=10_000_000)


@given(chars=COUNTS, images=COUNTS, threshold=COUNTS)
def test_property_20_classification_follows_the_rules(
    chars: int, images: int, threshold: int
) -> None:
    result = ScanDetectionPolicy(threshold).classify(
        PageMetrics(non_blank_chars=chars, raster_images=images)
    )

    assert isinstance(result, PageClass)  # exactamente un valor de PageClass
    if chars >= threshold:
        assert result is PageClass.TEXT  # sin importar las imágenes
    elif images >= 1:
        assert result is PageClass.SCANNED
    else:
        assert result is PageClass.EMPTY


@given(chars=COUNTS, images=COUNTS, threshold=COUNTS)
def test_property_20_text_wins_regardless_of_images(
    chars: int, images: int, threshold: int
) -> None:
    policy = ScanDetectionPolicy(threshold)
    if chars >= threshold:
        with_images = policy.classify(PageMetrics(non_blank_chars=chars, raster_images=images))
        without_images = policy.classify(PageMetrics(non_blank_chars=chars, raster_images=0))
        assert with_images is without_images is PageClass.TEXT