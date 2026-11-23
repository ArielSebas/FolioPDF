"""Property 4: Ida y vuelta formato/parseo.

**Validates: Requirements 1.10, 1.11**
"""

from __future__ import annotations

import re

from hypothesis import given
from hypothesis import strategies as st

from domain.page_range import format_page_ranges, parse_page_ranges


@st.composite
def total_and_indices(draw: st.DrawFn) -> tuple[int, list[int]]:
    """Índices base 0 ordenados, sin duplicados y dentro de [0, total-1], mezclando series."""
    total = draw(st.integers(min_value=1, max_value=100_000))
    chosen: set[int] = set()
    for _ in range(draw(st.integers(min_value=1, max_value=10))):
        start = draw(st.integers(min_value=0, max_value=total - 1))
        length = draw(st.one_of(st.integers(1, 4), st.integers(1, 3_000)))
        chosen.update(range(start, min(total, start + length)))
    return total, sorted(chosen)


@given(data=total_and_indices())
def test_property_04_round_trip_and_canonical_text(data: tuple[int, list[int]]) -> None:
    total, indices = data
    text = format_page_ranges(indices, total)

    assert parse_page_ranges(text, total) == indices
    assert not re.search(r"\s", text)

    # Cada serie consecutiva de 2 o más páginas es "inicio-fin" y las series son maximales.
    previous_end = 0
    for part in text.split(","):
        match = re.fullmatch(r"(\d+)(?:-(\d+))?", part)
        assert match is not None
        start = int(match.group(1))
        end = int(match.group(2)) if match.group(2) is not None else start
        if match.group(2) is not None:
            assert end > start
        assert start > previous_end + 1 or previous_end == 0
        previous_end = end
