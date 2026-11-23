from __future__ import annotations

from urllib.parse import parse_qsl, urlsplit

import pytest

from domain.feedback import FeedbackCategory, FeedbackMessage
from domain.mailto import (
    SUBJECT_MAX_CHARS,
    build_feedback_subject,
    build_mailto_url,
    decode_mailto_body,
    is_url_too_long,
)

TO = "dev@example.com"


def _fields(url: str) -> list[tuple[str, str]]:
    return parse_qsl(urlsplit(url).query, keep_blank_values=True)


def test_basic_url_shape() -> None:
    url = build_mailto_url(TO, "Asunto", "Hola")
    assert url == "mailto:dev@example.com?subject=Asunto&body=Hola"


def test_subject_has_category_and_version() -> None:
    assert build_feedback_subject(FeedbackCategory.PROBLEM, "1.2.3") == "[Problema] FolioPDF 1.2.3"
    assert build_feedback_subject(FeedbackCategory.IDEA, " 0.1 \n") == "[Idea] FolioPDF 0.1"


def test_line_breaks_in_the_body_are_encoded_as_crlf() -> None:
    url = build_mailto_url(TO, "s", "uno\ndos\r\ntres")
    assert "body=uno%0D%0Ados%0D%0Atres" in url


def test_accents_and_enye_are_percent_encoded_in_utf8() -> None:
    url = build_mailto_url(TO, "Sugerencia ñ", "canción ñandú")
    assert "ca" "nci%C3%B3n%20%C3%B1and%C3%BA" in url
    assert "subject=Sugerencia%20%C3%B1" in url
    assert decode_mailto_body(url) == "canción ñandú"


@pytest.mark.parametrize(
    "text",
    ["&cc=otro@x.com", "?bcc=otro@x.com", "a&body=falso", "x#y", "100%", "a=b", "+ + +"],
)
def test_injection_attempts_stay_inside_the_body(text: str) -> None:
    url = build_mailto_url(TO, "s", text)
    assert [name for name, _ in _fields(url)] == ["subject", "body"]
    assert decode_mailto_body(url) == text
    assert url.count("?") == 1
    assert url.count("&") == 1


def test_injection_attempts_in_the_subject_are_neutralized() -> None:
    url = build_mailto_url(TO, "hola&cc=x@y.com?bcc=z\r\nBcc: a@b.com", "cuerpo")
    assert [name for name, _ in _fields(url)] == ["subject", "body"]
    assert "%0A" not in url.split("&body=")[0]
    assert "%0D" not in url.split("&body=")[0]
    subject = dict(_fields(url))["subject"]
    assert "\n" not in subject and "\r" not in subject


def test_injection_in_the_recipient_cannot_add_fields() -> None:
    url = build_mailto_url("a@b.com?cc=x&bcc=y#z", "s", "b")
    assert url.count("?") == 1 and url.count("&") == 1 and "#" not in url


def test_subject_is_limited_to_150_characters_before_encoding() -> None:
    url = build_mailto_url(TO, "ñ" * 400, "b")
    assert len(dict(_fields(url))["subject"]) == SUBJECT_MAX_CHARS == 150
    short = build_mailto_url(TO, "ñ" * 400, "b", subject_max_chars=10)
    assert dict(_fields(short))["subject"] == "ñ" * 10


def test_round_trip_for_a_feedback_message() -> None:
    message = FeedbackMessage(category="Mejora", text="  Línea 1\r\nLínea 2 & más?  ")
    subject = build_feedback_subject(message.category, "1.0.0")
    url = build_mailto_url(TO, subject, message.text)
    assert decode_mailto_body(url) == "Línea 1\nLínea 2 & más?"
    assert dict(_fields(url))["subject"] == "[Mejora] FolioPDF 1.0.0"


def test_decode_requires_a_body_field() -> None:
    with pytest.raises(ValueError):
        decode_mailto_body("mailto:a@b.com?subject=x")


def test_url_length_decision() -> None:
    url = build_mailto_url(TO, "s", "b")
    assert not is_url_too_long(url, len(url))
    assert is_url_too_long(url, len(url) - 1)