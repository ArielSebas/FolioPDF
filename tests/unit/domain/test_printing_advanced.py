"""Impresión avanzada (2A): subconjunto par/impar, N-up, 100 % y DPI seguro por celda."""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from domain.errors import UnexpectedError
from domain.printing import (
    MAX_PRINT_DPI,
    MAX_PRINT_PIXELS,
    MIN_PRINT_DPI,
    PagesPerSheet,
    PrintDuplex,
    PrintOrientation,
    PrintPageSubset,
    PrintScale,
    PrintScope,
    PrintSettings,
    actual_size_centered,
    expand_sheet_copies,
    filter_page_subset,
    group_pages_into_sheets,
    nup_cell_rects,
    nup_gap,
    nup_grid,
    resolve_print_pages,
    safe_nup_cell_dpi,
    sheet_is_landscape_for_nup,
)

A4 = (595.0, 842.0)


def test_settings_defaults_are_backwards_compatible() -> None:
    settings = PrintSettings(pages=(0,))
    assert settings.pages_per_sheet is PagesPerSheet.ONE
    assert settings.scale is PrintScale.FIT
    assert settings.duplex is PrintDuplex.NONE
    assert settings.page_subset is PrintPageSubset.ALL
    with pytest.raises(ValidationError):
        PrintSettings(pages=(0,), pages_per_sheet=3)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        PrintSettings(pages=(0,), extra_field=1)  # type: ignore[call-arg]


@pytest.mark.parametrize(
    ("per_sheet", "scale", "expected"),
    [
        (PagesPerSheet.ONE, PrintScale.ACTUAL_SIZE, PrintScale.ACTUAL_SIZE),
        (PagesPerSheet.ONE, PrintScale.FIT, PrintScale.FIT),
        (PagesPerSheet.TWO, PrintScale.ACTUAL_SIZE, PrintScale.FIT),
        (PagesPerSheet.SIX, PrintScale.ACTUAL_SIZE, PrintScale.FIT),
    ],
)
def test_effective_scale_is_fit_with_several_pages_per_sheet(
    per_sheet: PagesPerSheet, scale: PrintScale, expected: PrintScale
) -> None:
    assert PrintSettings(pages=(0,), pages_per_sheet=per_sheet, scale=scale).effective_scale is expected


def test_filter_page_subset_uses_the_real_page_number() -> None:
    pages = (0, 1, 2, 3, 4)  # páginas 1..5
    assert filter_page_subset(pages, PrintPageSubset.ODD) == (0, 2, 4)
    assert filter_page_subset(pages, PrintPageSubset.EVEN) == (1, 3)
    assert filter_page_subset(pages, PrintPageSubset.ALL) == pages


def test_filter_page_subset_can_be_empty() -> None:
    assert filter_page_subset((1, 3), PrintPageSubset.ODD) == ()
    assert filter_page_subset((0,), PrintPageSubset.EVEN) == ()


def test_resolve_print_pages_applies_the_subset_last() -> None:
    assert resolve_print_pages(PrintScope.ALL, 5, 1, subset=PrintPageSubset.EVEN) == (1, 3)
    assert resolve_print_pages(PrintScope.CUSTOM, 6, 1, "2-5", PrintPageSubset.ODD) == (2, 4)
    assert resolve_print_pages(PrintScope.CURRENT, 5, 2, subset=PrintPageSubset.ODD) == ()
    assert resolve_print_pages(PrintScope.ALL, 3, 1) == (0, 1, 2)


def test_group_pages_into_sheets() -> None:
    assert group_pages_into_sheets((0, 1, 2, 3), PagesPerSheet.TWO) == ((0, 1), (2, 3))
    assert group_pages_into_sheets((0, 1, 2, 3, 4), PagesPerSheet.FOUR) == ((0, 1, 2, 3), (4,))
    assert group_pages_into_sheets((3, 1), PagesPerSheet.ONE) == ((3,), (1,))
    assert group_pages_into_sheets((), PagesPerSheet.SIX) == ()


def test_expand_sheet_copies_repeats_whole_sheets_interleaved() -> None:
    assert expand_sheet_copies(((0, 1), (2,)), 2) == ((0, 1), (2,), (0, 1), (2,))
    assert expand_sheet_copies(((0,),), 1) == ((0,),)
    with pytest.raises(UnexpectedError):
        expand_sheet_copies(((0,),), 0)


@pytest.mark.parametrize(
    ("per_sheet", "landscape", "expected"),
    [
        (PagesPerSheet.ONE, True, (1, 1)),
        (PagesPerSheet.TWO, True, (2, 1)),
        (PagesPerSheet.TWO, False, (1, 2)),
        (PagesPerSheet.FOUR, True, (2, 2)),
        (PagesPerSheet.FOUR, False, (2, 2)),
        (PagesPerSheet.SIX, True, (3, 2)),
        (PagesPerSheet.SIX, False, (2, 3)),
    ],
)
def test_nup_grid(per_sheet: PagesPerSheet, landscape: bool, expected: tuple[int, int]) -> None:
    assert nup_grid(per_sheet, landscape) == expected


@pytest.mark.parametrize(
    ("per_sheet", "page", "expected"),
    [
        (PagesPerSheet.ONE, (595.0, 842.0), False),
        (PagesPerSheet.ONE, (842.0, 595.0), True),
        (PagesPerSheet.FOUR, (595.0, 842.0), False),
        (PagesPerSheet.FOUR, (842.0, 595.0), True),
        (PagesPerSheet.TWO, (595.0, 842.0), True),  # 2 verticales lado a lado
        (PagesPerSheet.TWO, (842.0, 595.0), False),  # 2 horizontales una sobre otra
        (PagesPerSheet.SIX, (595.0, 842.0), True),  # 3x2
        (PagesPerSheet.SIX, (842.0, 595.0), False),
    ],
)
def test_sheet_orientation_in_auto(
    per_sheet: PagesPerSheet, page: tuple[float, float], expected: bool
) -> None:
    assert sheet_is_landscape_for_nup(PrintOrientation.AUTO, *page, per_sheet) is expected


@pytest.mark.parametrize("per_sheet", list(PagesPerSheet))
def test_explicit_orientation_is_respected(per_sheet: PagesPerSheet) -> None:
    assert sheet_is_landscape_for_nup(PrintOrientation.LANDSCAPE, *A4, per_sheet) is True
    assert sheet_is_landscape_for_nup(PrintOrientation.PORTRAIT, 842.0, 595.0, per_sheet) is False


@pytest.mark.parametrize("per_sheet", list(PagesPerSheet))
@pytest.mark.parametrize("landscape", [True, False])
def test_cells_are_ordered_inside_the_area_and_never_overlap(
    per_sheet: PagesPerSheet, landscape: bool
) -> None:
    area_w, area_h = (800.0, 560.0) if landscape else (560.0, 800.0)
    cols, rows = nup_grid(per_sheet, landscape)
    cells = nup_cell_rects(area_w, area_h, cols, rows, nup_gap(area_w, per_sheet))
    assert len(cells) == per_sheet.value
    for x, y, w, h in cells:
        assert x >= 0 and y >= 0 and w > 0 and h > 0
        assert x + w <= area_w + 1e-9 and y + h <= area_h + 1e-9
    for index, (x, y, w, h) in enumerate(cells):
        for ox, oy, ow, oh in cells[index + 1 :]:
            assert x + w <= ox + 1e-9 or ox + ow <= x + 1e-9 or y + h <= oy + 1e-9 or oy + oh <= y + 1e-9
    positions = [(round(y), round(x)) for x, y, _, _ in cells]
    assert positions == sorted(positions)  # izquierda a derecha, arriba hacia abajo


def test_cells_have_a_visible_gap_only_when_there_are_several() -> None:
    assert nup_gap(500.0, PagesPerSheet.ONE) == 0.0
    gap = nup_gap(500.0, PagesPerSheet.FOUR)
    assert 0 < gap < 50
    first, second = nup_cell_rects(500.0, 500.0, 2, 1, gap)[:2]
    assert second[0] - (first[0] + first[2]) == pytest.approx(gap)


def test_cells_reject_impossible_geometry() -> None:
    with pytest.raises(UnexpectedError):
        nup_cell_rects(0, 100, 1, 1)
    with pytest.raises(UnexpectedError):
        nup_cell_rects(100, 100, 2, 2, gap=200)


def test_actual_size_smaller_than_the_paper_is_centered_without_scaling() -> None:
    assert actual_size_centered(200, 300, 500, 700) == (150, 200, 200, 300)


def test_actual_size_larger_than_the_paper_gets_negative_offsets() -> None:
    x, y, w, h = actual_size_centered(800, 1000, 500, 700)
    assert (x, y, w, h) == (-150, -150, 800, 1000)


def test_actual_size_rejects_invalid_sizes() -> None:
    with pytest.raises(UnexpectedError):
        actual_size_centered(0, 10, 10, 10)


@pytest.mark.parametrize("per_sheet", list(PagesPerSheet))
def test_cell_dpi_respects_the_limits_and_the_sheet_memory_budget(
    per_sheet: PagesPerSheet,
) -> None:
    dpi = safe_nup_cell_dpi(1200, *A4, 400.0, 500.0, per_sheet)
    assert MIN_PRINT_DPI <= dpi <= MAX_PRINT_DPI
    for width, height in ((A4[0] * 8, A4[1] * 8), (3000.0, 4000.0)):
        budget = 4_000_000
        dpi = safe_nup_cell_dpi(600, width, height, 300.0, 400.0, per_sheet, budget)
        pixels = (width / 72 * dpi) * (height / 72 * dpi)
        assert pixels * per_sheet.value <= budget * 1.05 or dpi == 20


def test_cell_dpi_follows_the_reduction_and_never_exceeds_the_global_cap() -> None:
    assert safe_nup_cell_dpi(300, *A4, A4[0] / 2, A4[1] / 2, PagesPerSheet.FOUR) == 150
    assert safe_nup_cell_dpi(600, *A4, 300.0, 400.0, PagesPerSheet.TWO) <= MAX_PRINT_DPI
    assert safe_nup_cell_dpi(300, *A4, 100.0, 100.0, PagesPerSheet.SIX) >= MIN_PRINT_DPI
    assert MAX_PRINT_PIXELS > 0


def test_cell_dpi_rejects_invalid_sizes() -> None:
    with pytest.raises(UnexpectedError):
        safe_nup_cell_dpi(300, 0, 100, 10, 10, PagesPerSheet.TWO)
