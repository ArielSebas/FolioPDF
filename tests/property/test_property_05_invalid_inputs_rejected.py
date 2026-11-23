"""Property 5: Entradas inválidas se rechazan sin resultado parcial.

**Validates: Requirements 1.4, 1.5, 1.6, 1.8**
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from domain.errors import EmptyRange, InvalidTotalPages, InvertedRange, PageOutOfBounds
from domain.page_range import parse_page_ranges
from tests.support.range_strategies import compact_text, items_within


def _valid_prefix(items: list[tuple[int, int]]) -> str:
    text = compact_text(items)
    return text + "," if text else ""


@given(text=st.text(alphabet=" \t", max_size=50), total=st.integers(1, 100_000))
def test_property_05_blank_text_is_empty_range(text: str, total: int) -> None:
    with pytest.raises(EmptyRange):
        parse_page_ranges(text, total)


@st.composite
def inverted_case(draw: st.DrawFn) -> tuple[int, str, int, int]:
    total = draw(st.integers(2, 100_000))
    prefix = _valid_prefix(draw(items_within(total, min_size=0, max_size=3)))
    low = draw(st.integers(1, total - 1))
    high = draw(st.integers(low + 1, total))
    return total, f"{prefix}{high}-{low}", high, low


@given(case=inverted_case())
def test_property_05_inverted_range_is_rejected(case: tuple[int, str, int, int]) -> None:
    total, text, high, low = case
    with pytest.raises(InvertedRange) as info:
        parse_page_ranges(text, total)
    assert info.value.range_text == f"{high}-{low}"


@st.composite
def out_of_bounds_case(draw: st.DrawFn) -> tuple[int, str, int]:
    total = draw(st.integers(1, 100_000))
    prefix = _valid_prefix(draw(items_within(total, min_size=0, max_size=3)))
    bad = draw(st.one_of(st.just(0), st.integers(total + 1, total + 1_000_000)))
    valid = draw(st.integers(1, total))
    if bad == 0:
        shape = draw(st.sampled_from(["single", "as_start"]))
        text = f"{prefix}0" if shape == "single" else f"{prefix}0-{valid}"
    else:
        shape = draw(st.sampled_from(["single", "as_end", "as_start"]))
        if shape == "single":
            text = f"{prefix}{bad}"
        elif shape == "as_end":
            text = f"{prefix}{valid}-{bad}"
        else:
            text = f"{prefix}{bad}-{bad + 1}"
    return total, text, bad


@given(case=out_of_bounds_case())
def test_property_05_out_of_bounds_page_is_rejected_with_total(
    case: tuple[int, str, int],
) -> None:
    total, text, bad = case
    with pytest.raises(PageOutOfBounds) as info:
        parse_page_ranges(text, total)
    assert (info.value.page, info.value.total) == (bad, total)


@given(
    total=st.one_of(st.integers(max_value=0), st.integers(min_value=100_001)),
    text=st.sampled_from(["1", "1-3,5", "", "abc"]),
)
def test_property_05_invalid_total_is_rejected(total: int, text: str) -> None:
    with pytest.raises(InvalidTotalPages) as info:
        parse_page_ranges(text, total)
    assert info.value.total == total
