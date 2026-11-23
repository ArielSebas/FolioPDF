"""Property 3: Parseo determinista e idempotente.

**Validates: Requirements 1.12**
"""

from __future__ import annotations

from hypothesis import given

from domain.page_range import format_page_ranges, parse_page_ranges
from tests.support.range_strategies import Item, compact_text, totals_and_items


@given(data=totals_and_items())
def test_property_03_parsing_twice_gives_identical_lists(data: tuple[int, list[Item]]) -> None:
    total, items = data
    text = compact_text(items)

    first = parse_page_ranges(text, total)
    second = parse_page_ranges(text, total)

    assert first == second
    assert first is not second  # cada llamada devuelve una lista nueva
    # Idempotencia: reformatear el resultado y volver a parsearlo no lo cambia.
    assert parse_page_ranges(format_page_ranges(first, total), total) == first
