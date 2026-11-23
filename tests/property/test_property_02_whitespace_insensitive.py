"""Property 2: Los espacios y tabulaciones no alteran el resultado.

**Validates: Requirements 1.2**
"""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from domain.page_range import parse_page_ranges
from tests.support.range_strategies import BLANKS, Item, compact_text, totals_and_items


@st.composite
def spaced_case(draw: st.DrawFn) -> tuple[int, list[Item], str]:
    total, items = draw(totals_and_items())
    pieces: list[str] = [draw(BLANKS)]
    for position, (start, end) in enumerate(items):
        if position > 0:
            pieces += [draw(BLANKS), ",", draw(BLANKS)]
        if start == end:
            pieces.append(str(start))
        else:
            pieces += [str(start), draw(BLANKS), "-", draw(BLANKS), str(end)]
    pieces.append(draw(BLANKS))
    return total, items, "".join(pieces)


@given(case=spaced_case())
def test_property_02_blanks_do_not_change_the_result(case: tuple[int, list[Item], str]) -> None:
    total, items, spaced = case
    assert parse_page_ranges(spaced, total) == parse_page_ranges(compact_text(items), total)
