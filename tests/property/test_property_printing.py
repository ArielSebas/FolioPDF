from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from domain.errors import FolioError
from domain.page_range import format_page_ranges
from domain.printing import (
    MAX_PRINT_DPI,
    MAX_PRINT_PIXELS,
    PrintScope,
    fit_centered,
    resolve_print_pages,
    safe_print_dpi,
)

_totals = st.integers(min_value=1, max_value=200)


@given(st.data(), _totals)
def test_custom_selection_round_trips_through_the_text_and_stays_in_the_document(
    data: st.DataObject, total: int
) -> None:
    chosen = data.draw(st.sets(st.integers(min_value=0, max_value=total - 1), min_size=1))
    text = format_page_ranges(sorted(chosen), total)
    result = resolve_print_pages(PrintScope.CUSTOM, total, 1, text)
    assert result == tuple(sorted(chosen))


@given(_totals, st.text(max_size=12))
def test_arbitrary_text_either_resolves_inside_the_document_or_raises_a_domain_error(
    total: int, text: str
) -> None:
    try:
        result = resolve_print_pages(PrintScope.CUSTOM, total, 1, text)
    except FolioError:
        return
    assert result and list(result) == sorted(set(result))
    assert 0 <= result[0] and result[-1] < total

@given(
    st.integers(min_value=1, max_value=20_000),
    st.floats(min_value=1, max_value=100_000),
    st.floats(min_value=1, max_value=100_000),
)
def test_dpi_is_capped_and_respects_the_pixel_budget(
    device_dpi: int, width: float, height: float
) -> None:
    dpi = safe_print_dpi(device_dpi, width, height)
    assert 1 <= dpi <= MAX_PRINT_DPI
    if dpi > 20:  # por debajo es el mínimo absoluto para páginas descomunales
        assert (width / 72 * dpi) * (height / 72 * dpi) <= MAX_PRINT_PIXELS * 1.0001


@given(
    st.floats(min_value=1, max_value=5000),
    st.floats(min_value=1, max_value=5000),
    st.floats(min_value=1, max_value=5000),
    st.floats(min_value=1, max_value=5000),
)
def test_fit_stays_inside_the_area_with_the_same_aspect_ratio(
    w: float, h: float, area_w: float, area_h: float
) -> None:
    x, y, out_w, out_h = fit_centered(w, h, area_w, area_h)
    eps = 1e-6 * max(area_w, area_h)
    assert x >= -eps and y >= -eps
    assert x + out_w <= area_w + eps and y + out_h <= area_h + eps
    assert abs(out_w / out_h - w / h) <= 1e-6 * (w / h)
    assert abs(x - (area_w - out_w - x)) <= eps and abs(y - (area_h - out_h - y)) <= eps
