"""Property 1: Parseo produce índices base 0 ordenados y sin duplicados.

**Validates: Requirements 1.1, 1.3**
"""

from __future__ import annotations

from hypothesis import given

from domain.page_range import parse_page_ranges
from tests.support.range_strategies import (
    Item,
    compact_text,
    expected_indices,
    totals_and_items,
)


@given(data=totals_and_items())
def test_property_01_parse_is_sorted_unique_and_base_0(data: tuple[int, list[Item]]) -> None:
    total, items = data
    result = parse_page_ranges(compact_text(items), total)

    assert result == expected_indices(items)
    assert all(a < b for a, b in zip(result, result[1:], strict=False))  # estrictamente creciente
    assert len(result) == len(set(result))
    assert all(0 <= index < total for index in result)
