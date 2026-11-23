"""Property 9: Eliminar conserva el orden y el conteo es total menos eliminadas.

**Validates: Requirements 2.3, 2.5**
"""

from __future__ import annotations

from hypothesis import assume, given
from hypothesis import strategies as st

from domain.operations import build_delete_plan
from tests.support.range_strategies import (
    Item,
    compact_text,
    expected_indices,
    items_within,
)


@st.composite
def partial_delete_case(draw: st.DrawFn) -> tuple[int, list[Item]]:
    total = draw(st.integers(2, 3_000))
    items = draw(items_within(total))
    assume(len(expected_indices(items)) < total)  # el rango no cubre todas las páginas
    return total, items


@given(data=partial_delete_case())
def test_property_09_delete_keeps_order_and_count(data: tuple[int, list[Item]]) -> None:
    total, items = data
    removed = expected_indices(items)

    plan = build_delete_plan(compact_text(items), total)

    assert plan.removed == tuple(removed)
    assert plan.kept == tuple(i for i in range(total) if i not in set(removed))
    assert len(plan.kept) == total - len(set(removed))
    assert all(a < b for a, b in zip(plan.kept, plan.kept[1:], strict=False))  # orden original
    assert set(plan.kept).isdisjoint(plan.removed)
    assert set(plan.kept) | set(plan.removed) == set(range(total))