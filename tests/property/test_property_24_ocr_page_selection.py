"""Property 24: Selección de páginas para OCR según el modo.

**Validates: Requirements 6.4, 6.5, 6.6, 6.8, 6.9, 7.1**
"""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from domain.ocr_selection import OcrMode, select_pages_for_ocr
from domain.scan_policy import PageClass

CLASS_MAPS = st.dictionaries(
    keys=st.integers(0, 100_000),
    values=st.sampled_from(list(PageClass)),
    max_size=200,
)


@given(classes=CLASS_MAPS)
def test_property_24_auto_selects_exactly_the_scanned_pages(
    classes: dict[int, PageClass],
) -> None:
    result = select_pages_for_ocr(OcrMode.AUTO, classes)
    assert set(result) == {p for p, c in classes.items() if c is PageClass.SCANNED}


@given(classes=CLASS_MAPS)
def test_property_24_force_ocr_selects_everything_but_empty(
    classes: dict[int, PageClass],
) -> None:
    result = select_pages_for_ocr(OcrMode.FORCE_OCR, classes)
    assert set(result) == {p for p, c in classes.items() if c is not PageClass.EMPTY}


@given(classes=CLASS_MAPS)
def test_property_24_disabled_selects_nothing(classes: dict[int, PageClass]) -> None:
    assert select_pages_for_ocr(OcrMode.DISABLED, classes) == []


@given(classes=CLASS_MAPS, mode=st.sampled_from(list(OcrMode)))
def test_property_24_result_is_sorted_unique_in_range_and_never_empty_pages(
    classes: dict[int, PageClass], mode: OcrMode
) -> None:
    result = select_pages_for_ocr(mode, classes)
    assert result == sorted(set(result))
    assert set(result) <= set(classes)
    assert all(classes[page] is not PageClass.EMPTY for page in result)