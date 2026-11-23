"""Property 7: Extraer conserva exactamente las páginas pedidas, en orden y sin duplicados.

Parte de dominio: ``ExtractPlan.indices``.

**Validates: Requirements 2.1**
"""

from __future__ import annotations

from hypothesis import given

from domain.operations import build_extract_plan
from domain.page_range import parse_page_ranges
from tests.support.range_strategies import (
    Item,
    compact_text,
    expected_indices,
    totals_and_items,
)


@given(data=totals_and_items())
def test_property_07_extract_plan_is_the_parsed_range(data: tuple[int, list[Item]]) -> None:
    total, items = data
    # Se repiten los items para que el rango incluya páginas duplicadas.
    text = compact_text(items + items)

    plan = build_extract_plan(text, total)

    assert plan.indices == tuple(parse_page_ranges(text, total))
    assert plan.indices == tuple(expected_indices(items))
    assert all(a < b for a, b in zip(plan.indices, plan.indices[1:], strict=False))
    assert all(0 <= index < total for index in plan.indices)