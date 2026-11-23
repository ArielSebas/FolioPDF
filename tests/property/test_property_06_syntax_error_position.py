"""Property 6: Error de sintaxis indica la posición del primer carácter infractor.

Convención para sintaxis incompleta al final ("1-", "1,"): la posición es la del separador
que se quedó sin operando.

**Validates: Requirements 1.7**
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from domain.errors import InvalidRangeSyntax
from domain.page_range import parse_page_ranges

TOTAL = 100_000
BLANKS = st.text(alphabet=" \t", max_size=3)
NUMBER = st.integers(1, TOTAL).map(str)
FOREIGN_CHAR = st.characters(blacklist_characters="0123456789,- \t")


@st.composite
def valid_prefix(draw: st.DrawFn) -> str:
    """Cero o más elementos válidos, cada uno seguido de coma (con espacios opcionales)."""
    pieces: list[str] = []
    for _ in range(draw(st.integers(0, 3))):
        first = draw(NUMBER)
        if draw(st.booleans()):
            low, high = sorted((int(first), int(draw(NUMBER))))
            pieces += [str(low), draw(BLANKS), "-", draw(BLANKS), str(high)]
        else:
            pieces.append(first)
        pieces += [draw(BLANKS), ",", draw(BLANKS)]
    return "".join(pieces)


@st.composite
def syntax_case(draw: st.DrawFn) -> tuple[str, int]:
    """Devuelve ``(texto, posición_base_1_esperada)``."""
    prefix = draw(valid_prefix())
    kind = draw(
        st.sampled_from(
            [
                "foreign_char",
                "foreign_after_number",
                "double_separator",
                "separator_after_hyphen",
                "second_hyphen",
                "dangling_hyphen",
                "dangling_comma",
                "split_number",
            ]
        )
    )
    number = draw(NUMBER)
    blanks_1, blanks_2 = draw(BLANKS), draw(BLANKS)

    if kind == "foreign_char":
        char = draw(FOREIGN_CHAR)
        return f"{prefix}{char}{number}", len(prefix) + 1
    if kind == "foreign_after_number":
        char = draw(FOREIGN_CHAR)
        head = f"{prefix}{number}{blanks_1}"
        return f"{head}{char}", len(head) + 1
    if kind == "double_separator":
        # ",3", "-3", "1,,3", "1,-3"
        separator = draw(st.sampled_from([",", "-"]))
        return f"{prefix}{separator}{number}", len(prefix) + 1
    if kind == "separator_after_hyphen":
        # "1--3", "1-,3"
        head = f"{prefix}{number}{blanks_1}-{blanks_2}"
        separator = draw(st.sampled_from(["-", ","]))
        return f"{head}{separator}{number}", len(head) + 1
    if kind == "second_hyphen":
        # "1-2-3"
        other = draw(NUMBER)
        low, high = sorted((int(number), int(other)))
        head = f"{prefix}{low}{blanks_1}-{blanks_2}{high}{draw(BLANKS)}"
        return f"{head}-{number}", len(head) + 1
    if kind == "dangling_hyphen":
        # "1-", "1 - "
        text = f"{prefix}{number}{blanks_1}-{blanks_2}"
        return text, len(prefix) + len(number) + len(blanks_1) + 1
    if kind == "dangling_comma":
        # "1,", "1 , "
        body = f"{number}{blanks_1}"
        text = f"{prefix}{body},{blanks_2}"
        return text, len(prefix) + len(body) + 1
    # split_number: "1 2"
    gap = draw(st.text(alphabet=" \t", min_size=1, max_size=3))
    head = f"{prefix}{number}{gap}"
    return f"{head}{draw(NUMBER)}", len(head) + 1


@given(case=syntax_case())
def test_property_06_syntax_error_reports_first_offending_position(
    case: tuple[str, int],
) -> None:
    text, expected_position = case
    with pytest.raises(InvalidRangeSyntax) as info:
        parse_page_ranges(text, TOTAL)
    assert info.value.position == expected_position
