"""Property 12: Unir suma páginas y conserva el orden.

Parte de dominio: ``MergePlan.expected_pages`` y el orden de ``sources``.

**Validates: Requirements 3.1, 3.2**
"""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from domain.operations import build_merge_plan


@given(
    page_counts=st.lists(st.integers(1, 100_000), min_size=2, max_size=50),
    data=st.data(),
)
def test_property_12_merge_plan_sums_pages_and_keeps_order(
    page_counts: list[int], data: st.DataObject
) -> None:
    names = [f"doc_{i:02d}.pdf" for i in range(len(page_counts))]
    order = data.draw(st.permutations(range(len(names))))
    sources = [names[i] for i in order]
    counts = [page_counts[i] for i in order]

    plan = build_merge_plan(sources, counts)

    assert plan.expected_pages == sum(counts)
    assert plan.sources == tuple(sources)