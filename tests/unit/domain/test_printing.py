from __future__ import annotations

import pytest

from pydantic import ValidationError

from domain.errors import FolioError, InvalidPageInputError, UnexpectedError
from domain.printing import (
    MAX_PRINT_DPI,
    MAX_PRINT_PIXELS,
    PrintColor,
    PrintOrientation,
    PrintScope,
    PrintSettings,
    displayed_size_pt,
    expand_copies,
    fit_centered,
    is_landscape,
    resolve_print_pages,
    safe_print_dpi,
    sheet_is_landscape,
    zoom_key_for_dpi,
)


def test_all_pages() -> None:
    assert resolve_print_pages(PrintScope.ALL, 4, 2) == (0, 1, 2, 3)


def test_current_page() -> None:
    assert resolve_print_pages(PrintScope.CURRENT, 4, 3) == (2,)


@pytest.mark.parametrize("current", [0, 5, -1])
def test_current_page_out_of_document_is_rejected(current: int) -> None:
    with pytest.raises(InvalidPageInputError):
        resolve_print_pages(PrintScope.CURRENT, 4, current)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1-3, 5", (0, 1, 2, 4)),
        ("5, 1-3", (0, 1, 2, 4)),  # sin importar el orden en que se escribe
        ("2", (1,)),
        ("1-4", (0, 1, 2, 3)),
        ("2-3,2", (1, 2)),  # sin repetir
        (" 4 , 1 ", (0, 3)),
    ],
)
def test_custom_ranges_accept_any_sequence_of_pages(text: str, expected: tuple[int, ...]) -> None:
    assert resolve_print_pages(PrintScope.CUSTOM, 5, 1, text) == expected


@pytest.mark.parametrize("text", ["", "9-12", "0", "abc", "3-1", "1-", "2,,", "6"])
def test_invalid_custom_ranges_raise_domain_errors(text: str) -> None:
    with pytest.raises(FolioError):
        resolve_print_pages(PrintScope.CUSTOM, 5, 1, text)


def test_document_without_pages_is_rejected() -> None:
    with pytest.raises(InvalidPageInputError):
        resolve_print_pages(PrintScope.ALL, 0, 1)


@pytest.mark.parametrize(
    ("orientation", "width", "height", "landscape"),
    [
        (PrintOrientation.AUTO, 595, 842, False),
        (PrintOrientation.AUTO, 842, 595, True),
        (PrintOrientation.AUTO, 500, 500, False),
        (PrintOrientation.PORTRAIT, 842, 595, False),  # forzada: manda la elección
        (PrintOrientation.PORTRAIT, 595, 842, False),
        (PrintOrientation.LANDSCAPE, 595, 842, True),
        (PrintOrientation.LANDSCAPE, 842, 595, True),
    ],
)
def test_sheet_orientation_is_automatic_per_page_or_forced(
    orientation: PrintOrientation, width: float, height: float, landscape: bool
) -> None:
    assert sheet_is_landscape(orientation, width, height) is landscape


def test_settings_default_to_one_color_copy_with_automatic_orientation() -> None:
    settings = PrintSettings(pages=(0, 2))
    assert settings.copies == 1
    assert settings.color is PrintColor.COLOR
    assert settings.orientation is PrintOrientation.AUTO
    assert PrintSettings(pages=(0,), color=PrintColor.GRAYSCALE).color is PrintColor.GRAYSCALE


@pytest.mark.parametrize("copies", [0, -1, 100])
def test_settings_reject_copies_outside_1_to_99(copies: int) -> None:
    with pytest.raises(ValidationError):
        PrintSettings(pages=(0,), copies=copies)


@pytest.mark.parametrize("copies", [1, 99])
def test_settings_accept_the_copy_limits(copies: int) -> None:
    assert PrintSettings(pages=(0,), copies=copies).copies == copies


@pytest.mark.parametrize("pages", [(), (-1,), (0, -3)])
def test_settings_reject_empty_or_negative_pages(pages: tuple[int, ...]) -> None:
    with pytest.raises(ValidationError):
        PrintSettings(pages=pages)


def test_expand_copies_repeats_the_whole_sequence() -> None:
    assert expand_copies((0, 4), 3) == (0, 4, 0, 4, 0, 4)
    assert expand_copies((2,), 1) == (2,)
    for bad in (0, 100):
        with pytest.raises(UnexpectedError):
            expand_copies((0,), bad)

@pytest.mark.parametrize("device_dpi", [600, 1200, 9600])
def test_dpi_never_exceeds_the_cap(device_dpi: int) -> None:
    assert safe_print_dpi(device_dpi, 595, 842) == MAX_PRINT_DPI


def test_dpi_follows_a_normal_printer_and_has_a_floor() -> None:
    assert safe_print_dpi(150, 595, 842) == 150
    assert safe_print_dpi(10, 595, 842) == 72


def test_huge_page_lowers_the_dpi_to_respect_the_pixel_limit() -> None:
    width, height = 14_400.0, 14_400.0  # 200 x 200 pulgadas
    dpi = safe_print_dpi(1200, width, height)
    assert dpi < MAX_PRINT_DPI
    pixels = (width / 72 * dpi) * (height / 72 * dpi)
    assert pixels <= MAX_PRINT_PIXELS


def test_zoom_key_matches_the_engine_scale() -> None:
    assert zoom_key_for_dpi(72) == 10_000
    assert zoom_key_for_dpi(300) == round(300 / 72 * 10_000)


def test_displayed_size_swaps_only_for_quarter_turns() -> None:
    assert displayed_size_pt(100, 200, 0) == (100, 200)
    assert displayed_size_pt(100, 200, 90) == (200, 100)
    assert displayed_size_pt(100, 200, 180) == (100, 200)
    assert displayed_size_pt(100, 200, 270) == (200, 100)
    assert is_landscape(200, 100) and not is_landscape(100, 200) and not is_landscape(100, 100)


def test_fit_keeps_aspect_ratio_and_centers() -> None:
    x, y, w, h = fit_centered(100, 200, 400, 400)  # vertical dentro de un cuadrado
    assert (w, h) == (200, 400)
    assert (x, y) == (100, 0)
    x, y, w, h = fit_centered(200, 100, 400, 400)  # horizontal
    assert (w, h) == (400, 200)
    assert (x, y) == (0, 100)
