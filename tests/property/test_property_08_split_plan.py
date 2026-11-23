"""Property 8: Cortar genera un PDF por rango.

**Validates: Requirements 2.2**
"""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from domain.operations import build_split_plan
from tests.support.range_strategies import (
    Item,
    compact_text,
    expected_indices,
    items_within,
)


@st.composite
def total_and_range_items(draw: st.DrawFn) -> tuple[int, list[list[Item]]]:
    total = draw(st.integers(1, 100_000))
    groups = [
        draw(items_within(total, max_size=4)) for _ in range(draw(st.integers(1, 6)))
    ]
    return total, groups


@given(data=total_and_range_items())
def test_property_08_split_plan_has_one_group_per_range(
    data: tuple[int, list[list[Item]]],
) -> None:
    total, groups = data
    texts = [compact_text(items) for items in groups]

    plan = build_split_plan(texts, total)

    assert len(plan.groups) == len(texts)
    for group, items in zip(plan.groups, groups, strict=True):
        assert group == tuple(expected_indices(items))