"""Property 59: La sanitización es idempotente y elimina caracteres de control.

**Validates: Requirements 17.4, 17.9**
"""

from __future__ import annotations

import unicodedata

from hypothesis import given
from hypothesis import strategies as st

from domain.feedback import sanitize_text

CONTROLS_AND_BLANKS = st.sampled_from(
    ["\n", "\r", "\t", "\x00", "\x07", "\x1f", "\x7f", "\x85", " ", "\u00a0", "\u2003"]
)
TEXTS = st.lists(st.one_of(st.characters(), CONTROLS_AND_BLANKS), max_size=60).map("".join)


@given(text=TEXTS)
def test_property_59_sanitize_is_idempotent(text: str) -> None:
    once = sanitize_text(text)
    assert sanitize_text(once) == once


@given(text=TEXTS)
def test_property_59_result_has_no_control_characters_but_newline(text: str) -> None:
    result = sanitize_text(text)
    assert all(c == "\n" or unicodedata.category(c) != "Cc" for c in result)


@given(text=TEXTS)
def test_property_59_result_has_no_surrounding_whitespace(text: str) -> None:
    result = sanitize_text(text)
    assert result == result.strip()


@given(text=TEXTS)
def test_property_59_only_control_characters_and_edges_are_removed(text: str) -> None:
    expected = "".join(
        c for c in text if c == "\n" or unicodedata.category(c) != "Cc"
    ).strip()
    assert sanitize_text(text) == expected