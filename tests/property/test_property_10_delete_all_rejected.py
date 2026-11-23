"""Property 10: Eliminar todo siempre se rechaza y deja ≥ 1 página.

**Validates: Requirements 2.4**
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from domain.errors import CannotDeleteAllPagesError
from domain.operations import build_delete_plan
from domain.page_range import format_page_ranges


@st.composite
def covering_text(draw: st.DrawFn) -> tuple[int, str]:
    """Rango que selecciona las n páginas, con solapes y repeticiones."""
    total = draw(st.integers(1, 3_000))
    cuts = sorted(draw(st.sets(st.integers(1, max(1, total)), max_size=5)) | {total})
    pieces: list[str] = []
    start = 1
    for cut in cuts:
        pieces.append(f"{start}-{cut}")
        start = cut + 1
    extra = draw(st.integers(1, total))
    pieces.append(str(extra))  # repetida
    pieces = draw(st.permutations(pieces))
    return total, ",".join(pieces)


@given(case=covering_text())
def test_property_10_deleting_every_page_is_rejected(case: tuple[int, str]) -> None:
    total, text = case
    with pytest.raises(CannotDeleteAllPagesError):
        build_delete_plan(text, total)


@given(total=st.integers(2, 3_000), data=st.data())
def test_property_10_any_other_range_keeps_at_least_one_page(
    total: int, data: st.DataObject
) -> None:
    survivors = data.draw(st.sets(st.integers(0, total - 1), min_size=1, max_size=total))
    removed = [i for i in range(total) if i not in survivors]
    if not removed:
        return  # eliminar todo ya está cubierto por la otra prueba
    plan = build_delete_plan(format_page_ranges(removed, total), total)
    assert len(plan.kept) >= 1
    assert plan.kept == tuple(sorted(survivors))