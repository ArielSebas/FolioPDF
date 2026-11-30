"""Dominio de «Numerar páginas» y «Marca de agua»: formato, alcance, validación y geometría."""
from __future__ import annotations

import pytest

from application.messages_es import MessageCatalog
from domain.errors import (
    EmptyRange,
    FolioError,
    InvalidFontSizeError,
    InvalidOpacityError,
    InvalidStartNumberError,
    NoPagesSelectedError,
    PageOutOfBounds,
    WatermarkTextEmptyError,
    WatermarkTextTooLongError,
    WatermarkTextUnsupportedError,
)
from domain.page_numbers import (
    PageNumberFormat,
    PageNumberOptions,
    PageNumberPosition,
    PageNumberScope,
    build_page_number_plan,
    format_page_number,
    page_number_origin,
)
from domain.watermark import (
    MAX_TEXT_LENGTH,
    WatermarkColor,
    WatermarkLayout,
    WatermarkOptions,
    WatermarkScope,
    WatermarkSize,
    build_watermark_plan,
    layout_watermark,
)

# --- numeración -----------------------------------------------------------------------------


def test_the_four_formats() -> None:
    assert format_page_number(PageNumberFormat.NUMBER, 3, 34) == "3"
    assert format_page_number(PageNumberFormat.NUMBER_OF_TOTAL, 3, 34) == "3 / 34"
    assert format_page_number(PageNumberFormat.PAGE, 3, 34) == "Página 3"
    assert format_page_number(PageNumberFormat.PAGE_OF_TOTAL, 3, 34) == "Página 3 de 34"


def test_defaults() -> None:
    options = PageNumberOptions()
    assert options.position is PageNumberPosition.BOTTOM_CENTER
    assert options.number_format is PageNumberFormat.NUMBER
    assert (options.start_number, options.font_size, options.scope) == (1, 10, PageNumberScope.ALL)
    assert len(PageNumberPosition) == 6


def test_all_pages_are_numbered_from_the_start_number() -> None:
    plan = build_page_number_plan(
        PageNumberOptions(number_format=PageNumberFormat.PAGE_OF_TOTAL, start_number=5), 3
    )
    assert [(s.page_index, s.text) for s in plan.stamps] == [
        (0, "Página 5 de 7"),
        (1, "Página 6 de 7"),
        (2, "Página 7 de 7"),
    ]


def test_skipping_the_cover_starts_numbering_on_page_two() -> None:
    plan = build_page_number_plan(PageNumberOptions(scope=PageNumberScope.SKIP_FIRST), 4)
    assert [(s.page_index, s.text) for s in plan.stamps] == [(1, "1"), (2, "2"), (3, "3")]


def test_skipping_the_cover_of_a_one_page_document_has_nothing_to_number() -> None:
    with pytest.raises(NoPagesSelectedError):
        build_page_number_plan(PageNumberOptions(scope=PageNumberScope.SKIP_FIRST), 1)


def test_a_custom_range_reuses_the_range_parser() -> None:
    options = PageNumberOptions(scope=PageNumberScope.CUSTOM, range_text="2-3, 5", start_number=10)
    plan = build_page_number_plan(options, 6)
    assert [(s.page_index, s.text) for s in plan.stamps] == [(1, "10"), (2, "11"), (4, "12")]
    with pytest.raises(PageOutOfBounds):
        build_page_number_plan(options, 4)
    with pytest.raises(EmptyRange):
        PageNumberOptions(scope=PageNumberScope.CUSTOM, range_text="  ")


@pytest.mark.parametrize("start", [0, -1, 100_000, True, 1.5, "1"])
def test_invalid_start_numbers(start: object) -> None:
    with pytest.raises(InvalidStartNumberError):
        PageNumberOptions(start_number=start)  # type: ignore[arg-type]


@pytest.mark.parametrize("size", [7, 25, True])
def test_invalid_font_sizes(size: object) -> None:
    with pytest.raises(InvalidFontSizeError):
        PageNumberOptions(font_size=size)  # type: ignore[arg-type]


@pytest.mark.parametrize("position", list(PageNumberPosition))
@pytest.mark.parametrize("size", [(595.0, 842.0), (842.0, 595.0), (300.0, 400.0)])
def test_the_number_always_stays_inside_the_margins(
    position: PageNumberPosition, size: tuple[float, float]
) -> None:
    width, height = size
    text_width = 60.0
    x, y = page_number_origin(position, width, height, 36.0, 10.0, text_width)
    assert 36.0 <= x and x + text_width <= width - 36.0
    assert 36.0 <= y - 7.2 and y + 2.2 <= height - 36.0 + 1e-9
    name = position.value
    assert (y < height / 2) == name.startswith("TOP")
    if name.endswith("LEFT"):
        assert x == 36.0
    if name.endswith("CENTER"):
        assert x + text_width / 2 == pytest.approx(width / 2)


# --- marca de agua --------------------------------------------------------------------------


def test_watermark_defaults() -> None:
    options = WatermarkOptions("  BORRADOR ")
    assert options.text == "BORRADOR"
    assert options.layout is WatermarkLayout.DIAGONAL
    assert (options.opacity, options.size, options.color) == (
        25,
        WatermarkSize.MEDIUM,
        WatermarkColor.GRAY,
    )
    assert options.scope is WatermarkScope.ALL


@pytest.mark.parametrize("text", ["", "   ", "\t\n"])
def test_empty_text_is_rejected(text: str) -> None:
    with pytest.raises(WatermarkTextEmptyError):
        WatermarkOptions(text)


def test_text_length_limit_and_unsupported_characters() -> None:
    WatermarkOptions("A" * MAX_TEXT_LENGTH)
    with pytest.raises(WatermarkTextTooLongError):
        WatermarkOptions("A" * (MAX_TEXT_LENGTH + 1))
    for bad in ("€uro", "日本", "a\x00b", "a\nb"):
        with pytest.raises(WatermarkTextUnsupportedError):
            WatermarkOptions(bad)
    assert WatermarkOptions("Reunión ñandú").text == "Reunión ñandú"


@pytest.mark.parametrize("opacity", [9, 81, 0, True, 12.5])
def test_opacity_out_of_range(opacity: object) -> None:
    with pytest.raises(InvalidOpacityError):
        WatermarkOptions("X", opacity=opacity)  # type: ignore[arg-type]


def test_watermark_scope() -> None:
    assert build_watermark_plan(WatermarkOptions("X"), 3).pages == (0, 1, 2)
    custom = WatermarkOptions("X", scope=WatermarkScope.CUSTOM, range_text="1,3")
    assert build_watermark_plan(custom, 3).pages == (0, 2)
    with pytest.raises(PageOutOfBounds):
        build_watermark_plan(custom, 2)
    with pytest.raises(EmptyRange):
        WatermarkOptions("X", scope=WatermarkScope.CUSTOM)


@pytest.mark.parametrize("layout", list(WatermarkLayout))
@pytest.mark.parametrize("size", list(WatermarkSize))
@pytest.mark.parametrize("page", [(595.0, 842.0), (612.0, 792.0), (842.0, 595.0), (300.0, 400.0)])
@pytest.mark.parametrize("text", ["OK", "CONFIDENCIAL", "A" * 80])
def test_every_stamp_fits_inside_the_page(
    layout: WatermarkLayout, size: WatermarkSize, page: tuple[float, float], text: str
) -> None:
    import math

    width, height = page
    per_pt = 0.62 * len(text)
    stamps = layout_watermark(WatermarkOptions(text, layout=layout, size=size), width, height, per_pt)
    assert stamps
    for stamp in stamps:
        radians = math.radians(stamp.angle)
        text_w, text_h = per_pt * stamp.font_size, 0.8 * stamp.font_size
        half_w = (text_w * abs(math.cos(radians)) + text_h * abs(math.sin(radians))) / 2
        half_h = (text_w * abs(math.sin(radians)) + text_h * abs(math.cos(radians))) / 2
        if stamp.font_size > 8.0 + 1e-9:  # con la letra mínima una página diminuta no se garantiza
            assert half_w <= stamp.center_x <= width - half_w + 1e-6
            assert half_h <= stamp.center_y <= height - half_h + 1e-6


def test_layout_angles_and_sizes() -> None:
    def one(layout: WatermarkLayout, size: WatermarkSize = WatermarkSize.MEDIUM) -> float:
        return layout_watermark(WatermarkOptions("TEXTO", layout=layout, size=size), 595, 842, 3.0)[0].font_size

    assert layout_watermark(WatermarkOptions("T"), 595, 842, 1.0)[0].angle == 45.0
    assert layout_watermark(WatermarkOptions("T", layout=WatermarkLayout.HORIZONTAL), 595, 842, 1.0)[0].angle == 0.0
    assert one(WatermarkLayout.DIAGONAL, WatermarkSize.SMALL) < one(WatermarkLayout.DIAGONAL) < one(
        WatermarkLayout.DIAGONAL, WatermarkSize.LARGE
    )
    tiles = layout_watermark(WatermarkOptions("TEXTO", layout=WatermarkLayout.TILED), 595, 842, 3.0)
    assert len(tiles) > 4 and len({(t.center_x, t.center_y) for t in tiles}) == len(tiles)


# --- mensajes en español ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("error", "fragment"),
    [
        (WatermarkTextEmptyError(), "Escribe el texto"),
        (WatermarkTextTooLongError(90, 80), "máximo es de 80"),
        (WatermarkTextUnsupportedError(), "no se pueden dibujar"),
        (InvalidStartNumberError(0, 1, 99999), "entre 1 y 99999"),
        (InvalidOpacityError(5, 10, 80), "entre 10 y 80"),
        (InvalidFontSizeError(3, 8, 24), "entre 8 y 24"),
        (NoPagesSelectedError(), "No hay páginas"),
    ],
)
def test_clear_spanish_messages(error: FolioError, fragment: str) -> None:
    message = MessageCatalog().message_for(error)
    assert fragment in message
    assert "Error" not in message
