"""Property 22: Solo se cuentan caracteres no vacíos Unicode.

**Validates: Requirements 5.7**
"""

from __future__ import annotations

import unicodedata

from hypothesis import given
from hypothesis import strategies as st

from domain.scan_policy import count_non_blank

# Espacios Unicode y controles Cc conocidos, para insertarlos entre los caracteres.
BLANKS = st.sampled_from(
    [" ", "\t", "\n", "\r", "\x0b", "\x0c", "\x00", "\x1f", "\x7f", "\x85", "\xa0",
     "\u2003", "\u2028", "\u2029", "\u3000"]
)


def _is_blank(char: str) -> bool:
    """Oráculo independiente: espacio en blanco Unicode (``isspace``) o control (Cc)."""
    return char.isspace() or unicodedata.category(char) == "Cc"


@given(text=st.text())
def test_property_22_counts_exactly_the_non_blank_characters(text: str) -> None:
    assert count_non_blank(text) == sum(1 for char in text if not _is_blank(char))


@given(text=st.text(), blanks=st.lists(BLANKS, max_size=20), data=st.data())
def test_property_22_adding_blanks_does_not_change_the_count(
    text: str, blanks: list[str], data: st.DataObject
) -> None:
    padded = text
    for blank in blanks:
        position = data.draw(st.integers(0, len(padded)))
        padded = padded[:position] + blank + padded[position:]
    assert count_non_blank(padded) == count_non_blank(text)