"""Reglas puras de Markdown: encabezados, énfasis, listas, tablas GFM y unión de páginas."""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from domain.markdown import (
    MarkdownBlock,
    MarkdownLine,
    MarkdownOptions,
    MarkdownSpan,
    MarkdownTable,
    format_gfm_table,
    format_line,
    format_span,
    heading_level,
    infer_body_font_size,
    join_pages_markdown,
    normalize_list_line,
    render_page_markdown,
)
from domain.ocr_selection import OcrFallback, OperationKind, offered_ocr_fallbacks


def span(text: str, size: float = 11.0, **style: bool) -> MarkdownSpan:
    return MarkdownSpan(text=text, font_size=size, **style)


def line(*spans: MarkdownSpan, y: float = 0.0) -> MarkdownLine:
    return MarkdownLine(spans=spans, y=y)


# -- opciones y modelos --------------------------------------------------------------------------


def test_options_default_and_strictness() -> None:
    options = MarkdownOptions()
    assert options.include_page_breaks is False
    with pytest.raises(ValidationError):
        MarkdownOptions(include_page_breaks=True, otra=1)  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        options.include_page_breaks = True  # type: ignore[misc]


def test_markdown_operation_offers_continue_without_ocr_and_cancel() -> None:
    assert offered_ocr_fallbacks(OperationKind.TO_MARKDOWN) == {
        OcrFallback.CONTINUE_WITHOUT_OCR,
        OcrFallback.CANCEL,
    }


# -- tamaño del cuerpo ----------------------------------------------------------------------------


def test_body_size_is_the_most_common_size_rounded_to_half_a_point() -> None:
    assert infer_body_font_size([11.0, 11.1, 10.9, 24.0, 11.2, 18.0]) == 11.0
    assert infer_body_font_size([9.8, 10.2, 10.1, 20.0]) == 10.0


def test_body_size_ties_pick_the_smaller_and_empty_falls_back() -> None:
    assert infer_body_font_size([12.0, 12.0, 20.0, 20.0]) == 12.0
    assert infer_body_font_size([]) == 11.0
    assert infer_body_font_size([0.0, -3.0]) == 11.0


# -- encabezados ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("size", "level"),
    [(11.0, 0), (12.0, 0), (12.5, 3), (15.0, 2), (18.0, 1), (24.0, 1)],
)
def test_heading_levels_follow_the_size_ratio(size: float, level: int) -> None:
    assert heading_level(size, 11.0, "Capítulo uno") == level


def test_heading_is_conservative() -> None:
    assert heading_level(24.0, 11.0, "Título", is_ocr=True) == 0
    assert heading_level(24.0, 11.0, "   ") == 0
    assert heading_level(24.0, 11.0, "x" * 141) == 0
    sentence = "Esta es una frase completa que termina con un punto final."
    assert heading_level(24.0, 11.0, sentence) == 0
    assert heading_level(24.0, 11.0, "Sr.") == 1  # una abreviatura corta sí puede ser título
    assert heading_level(24.0, 0.0, "Título") == 0


# -- énfasis --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("style", "expected"),
    [
        ({}, "hola"),
        ({"bold": True}, "**hola**"),
        ({"italic": True}, "*hola*"),
        ({"bold": True, "italic": True}, "***hola***"),
        ({"monospace": True}, "`hola`"),
        ({"monospace": True, "bold": True}, "`hola`"),
    ],
)
def test_format_span_styles(style: dict[str, bool], expected: str) -> None:
    assert format_span(span("hola", **style)) == expected


def test_format_span_keeps_outer_spaces_outside_the_markers() -> None:
    assert format_span(span("  hola mundo ", bold=True)) == "  **hola mundo** "
    assert format_span(span(" x ", italic=True)) == " *x* "
    assert format_span(span("  ", bold=True)) == "  "
    assert format_span(span("a ", bold=True)) == "**a** "
    assert format_span(span(" a", bold=True)) == " **a**"


def test_format_span_with_backticks_uses_a_longer_fence() -> None:
    assert format_span(span("a`b", monospace=True)) == "`` a`b ``"


def test_format_line_merges_neighbours_with_the_same_style() -> None:
    result = format_line(line(span("Hola ", bold=True), span("mundo", bold=True), span(" fin")))
    assert result == "**Hola mundo** fin"
    mixed = format_line(line(span("a", bold=True), span(" "), span("b", bold=True)))
    assert mixed == "**a b**"
    assert format_line(line(span("x  y"))) == "x y"


# -- listas ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("bullet", ["•", "●", "◦", "▪", "–", "—"])
def test_bullets_become_dashes(bullet: str) -> None:
    assert normalize_list_line(f"{bullet} elemento") == "- elemento"
    assert normalize_list_line(f"  {bullet}   elemento") == "  - elemento"


def test_numbered_parenthesis_becomes_a_period() -> None:
    assert normalize_list_line("1) primero") == "1. primero"
    assert normalize_list_line("12) doce") == "12. doce"


@pytest.mark.parametrize("text", ["sin viñeta", "-guion pegado", "–pegado", "1.5 metros", "1)sin espacio", ""])
def test_other_lines_do_not_change(text: str) -> None:
    assert normalize_list_line(text) == text


# -- tablas ---------------------------------------------------------------------------------------


def test_table_is_valid_gfm() -> None:
    table = MarkdownTable(rows=(("Nombre", "Edad"), ("Ana", "30"), ("Luis", "25")))
    assert format_gfm_table(table) == (
        "| Nombre | Edad |\n| --- | --- |\n| Ana | 30 |\n| Luis | 25 |"
    )


def test_table_escapes_pipes_and_flattens_newlines() -> None:
    table = MarkdownTable(rows=(("a|b", "c"), ("uno\ndos\r\ntres", " x ")))
    result = format_gfm_table(table)
    assert r"| a\|b | c |" in result
    assert "| uno dos tres | x |" in result
    assert result.count("\n") == 2


def test_table_pads_uneven_rows_to_the_widest() -> None:
    table = MarkdownTable(rows=(("a",), ("b", "c", "d"), ("e", "f")))
    lines = format_gfm_table(table).split("\n")
    assert lines[0] == "| a |  |  |"
    assert lines[1] == "| --- | --- | --- |"
    assert lines[3] == "| e | f |  |"
    assert {row.count("|") for row in lines} == {4}


def test_empty_table_renders_nothing() -> None:
    assert format_gfm_table(MarkdownTable(rows=())) == ""
    assert format_gfm_table(MarkdownTable(rows=((),))) == ""


# -- página ---------------------------------------------------------------------------------------


def test_page_with_heading_paragraph_list_and_table() -> None:
    blocks = [
        MarkdownBlock(lines=(line(span("Título grande", 24.0, bold=True)),)),
        MarkdownBlock(
            lines=(line(span("Texto con ")), line(span("negrita", bold=True), span(" aquí")))
        ),
        MarkdownBlock(lines=(line(span("• uno")), line(span("• dos")), line(span("2) tres")))),
        MarkdownBlock(table=MarkdownTable(rows=(("a", "b"), ("1", "2")))),
    ]
    assert render_page_markdown(blocks, 11.0) == (
        "# Título grande\n\n"
        "Texto con **negrita** aquí\n\n"
        "- uno\n- dos\n2. tres\n\n"
        "| a | b |\n| --- | --- |\n| 1 | 2 |"
    )

def test_list_continuation_and_adjacent_list_blocks_merge() -> None:
    blocks = [
        MarkdownBlock(lines=(line(span("- primero")), line(span("sigue aquí")))),
        MarkdownBlock(lines=(line(span("- segundo")),)),
    ]
    assert render_page_markdown(blocks, 11.0) == "- primero sigue aquí\n- segundo"


def test_ocr_page_never_gets_headings() -> None:
    blocks = [MarkdownBlock(lines=(line(span("GRANDE", 30.0)),))]
    assert render_page_markdown(blocks, 11.0, is_ocr=True) == "GRANDE"
    assert render_page_markdown(blocks, 11.0) == "# GRANDE"


def test_empty_page_renders_empty() -> None:
    assert render_page_markdown([], 11.0) == ""
    assert render_page_markdown([MarkdownBlock(lines=(line(span("  ")),))], 11.0) == ""


# -- documento ------------------------------------------------------------------------------------


def test_join_pages_without_separators() -> None:
    assert join_pages_markdown(["uno", "dos"], MarkdownOptions()) == "uno\n\ndos\n"


def test_join_pages_with_page_breaks_skips_empty_pages() -> None:
    options = MarkdownOptions(include_page_breaks=True)
    assert join_pages_markdown(["uno", "", "  \n", "dos", "tres"], options) == (
        "uno\n\n---\n\ndos\n\n---\n\ntres\n"
    )


def test_join_pages_collapses_blank_runs_and_ends_with_one_newline() -> None:
    assert join_pages_markdown(["a\n\n\n\n\nb\n\n\n"], MarkdownOptions()) == "a\n\nb\n"


def test_join_pages_without_text_is_empty() -> None:
    assert join_pages_markdown([], MarkdownOptions()) == ""
    assert join_pages_markdown(["", " \n "], MarkdownOptions(include_page_breaks=True)) == ""
