from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from domain.errors import (
    EmptyFeedbackError,
    ErrorCode,
    FeedbackTooLongError,
    InvalidFeedbackCategoryError,
)
from domain.feedback import (
    MAX_FEEDBACK_CHARS,
    FeedbackCategory,
    FeedbackMessage,
    is_valid_email,
    sanitize_text,
)


def test_constants_and_categories() -> None:
    assert MAX_FEEDBACK_CHARS == 2000
    assert [c.value for c in FeedbackCategory] == ["Idea", "Problema", "Mejora"]


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("", ""),
        ("   ", ""),
        ("  hola  ", "hola"),
        ("hola\tmundo", "holamundo"),
        ("a\r\nb", "a\nb"),
        ("a\nb\n", "a\nb"),
        ("\n\n a \n\n", "a"),
        ("a\x00b\x1fc\x7fd\x85e", "abcde"),
        ("canción ñandú", "canción ñandú"),
        ("a\u00a0", "a"),
    ],
)
def test_sanitize_text(raw: str, expected: str) -> None:
    assert sanitize_text(raw) == expected


def test_empty_and_blank_text_are_rejected() -> None:
    for text in ("", "   ", "\t\n\x00 "):
        with pytest.raises(EmptyFeedbackError) as info:
            FeedbackMessage(category=FeedbackCategory.IDEA, text=text)
        assert info.value.code is ErrorCode.FEEDBACK_EMPTY


def test_text_of_exactly_2000_characters_is_valid() -> None:
    message = FeedbackMessage(category=FeedbackCategory.PROBLEM, text="a" * 2000)
    assert len(message.text) == 2000


def test_text_of_2001_characters_reports_one_excess_character() -> None:
    with pytest.raises(FeedbackTooLongError) as info:
        FeedbackMessage(category=FeedbackCategory.IDEA, text="a" * 2001)
    assert (info.value.length, info.value.maximum, info.value.excess) == (2001, 2000, 1)
    assert info.value.params["excess"] == 1


def test_length_is_counted_after_sanitizing() -> None:
    padded = "  " + "ñ" * 2000 + "\t\n  "
    assert len(FeedbackMessage(category="Mejora", text=padded).text) == 2000


def test_accents_and_enye_are_preserved() -> None:
    message = FeedbackMessage(category="Idea", text="  Más opción, ñandú  ")
    assert message.text == "Más opción, ñandú"


@pytest.mark.parametrize("category", ["idea", "Otro", "", None, 3, "Idea "])
def test_invalid_category_is_rejected(category: Any) -> None:
    with pytest.raises(InvalidFeedbackCategoryError) as info:
        FeedbackMessage(category=category, text="hola")
    assert info.value.code is ErrorCode.FEEDBACK_CATEGORY_INVALID


def test_category_is_checked_before_the_text() -> None:
    with pytest.raises(InvalidFeedbackCategoryError):
        FeedbackMessage(category="x", text="")


def test_category_accepts_enum_and_value_string() -> None:
    assert FeedbackMessage(category="Problema", text="x").category is FeedbackCategory.PROBLEM
    assert FeedbackMessage(category=FeedbackCategory.IDEA, text="x").category is FeedbackCategory.IDEA


def test_message_is_immutable_and_closed() -> None:
    message = FeedbackMessage(category="Idea", text="x")
    with pytest.raises(ValidationError):
        message.text = "y"
    with pytest.raises(ValidationError):
        FeedbackMessage(category="Idea", text="x", extra=1)  # type: ignore[call-arg]


@pytest.mark.parametrize(
    "email,expected",
    [
        ("dev@example.com", True),
        ("a@b.c", True),
        ("nombre.apellido+tag@sub.dominio.es", True),
        ("", False),
        ("@example.com", False),
        ("dev@", False),
        ("dev@example", False),
        ("dev", False),
        ("a@@b.com", False),
        ("a@b@c.com", False),
        ("dev.example.com", False),
    ],
)
def test_is_valid_email(email: str, expected: bool) -> None:
    assert is_valid_email(email) is expected