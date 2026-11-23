"""Property 60: Validación del mensaje de sugerencia.

**Validates: Requirements 17.3, 17.5, 17.6, 17.8**
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from domain.errors import (
    EmptyFeedbackError,
    FeedbackTooLongError,
    InvalidFeedbackCategoryError,
)
from domain.feedback import MAX_FEEDBACK_CHARS, FeedbackCategory, FeedbackMessage, sanitize_text

VALID_CATEGORIES = ["Idea", "Problema", "Mejora"]
CATEGORIES = st.one_of(
    st.sampled_from(VALID_CATEGORIES),
    st.sampled_from(list(FeedbackCategory)),
    st.text(max_size=12),
    st.none(),
    st.integers(),
)
EDGES = st.text(alphabet=" \t\n\r\x00\u00a0", max_size=6)


@st.composite
def texts_around_the_limit(draw: st.DrawFn) -> str:
    length = draw(
        st.one_of(
            st.integers(0, 5),
            st.integers(MAX_FEEDBACK_CHARS - 3, MAX_FEEDBACK_CHARS + 3),
            st.integers(0, MAX_FEEDBACK_CHARS + 500),
        )
    )
    core = draw(st.sampled_from(["a", "ñ", "漢", "x\ny"])) * length
    return draw(EDGES) + core + draw(EDGES)


def _is_valid_category(category: object) -> bool:
    return isinstance(category, str) and category in VALID_CATEGORIES


@given(category=CATEGORIES, text=texts_around_the_limit())
def test_property_60_valid_iff_known_category_and_length_in_1_to_2000(
    category: object, text: str
) -> None:
    sanitized_length = len(sanitize_text(text))

    if not _is_valid_category(category):
        with pytest.raises(InvalidFeedbackCategoryError):
            FeedbackMessage(category=category, text=text)  # type: ignore[arg-type]
    elif sanitized_length == 0:
        with pytest.raises(EmptyFeedbackError):
            FeedbackMessage(category=category, text=text)  # type: ignore[arg-type]
    elif sanitized_length > MAX_FEEDBACK_CHARS:
        with pytest.raises(FeedbackTooLongError) as info:
            FeedbackMessage(category=category, text=text)  # type: ignore[arg-type]
        assert info.value.excess == sanitized_length - MAX_FEEDBACK_CHARS
        assert info.value.length == sanitized_length
    else:
        message = FeedbackMessage(category=category, text=text)  # type: ignore[arg-type]
        assert message.text == sanitize_text(text)
        assert 1 <= len(message.text) <= MAX_FEEDBACK_CHARS
        assert message.category.value == category


@given(text=texts_around_the_limit())
def test_property_60_too_long_text_is_reported_without_truncating(text: str) -> None:
    sanitized = sanitize_text(text)
    if len(sanitized) <= MAX_FEEDBACK_CHARS:
        return
    original = text
    with pytest.raises(FeedbackTooLongError) as info:
        FeedbackMessage(category="Idea", text=text)
    assert info.value.excess == len(sanitized) - MAX_FEEDBACK_CHARS
    assert text == original  # el texto recibido no se altera ni se trunca