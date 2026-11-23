"""Property 62: Ida y vuelta del cuerpo de `mailto`.

**Validates: Requirements 18.3, 18.12**
"""

from __future__ import annotations

from hypothesis import assume, given
from hypothesis import strategies as st

from domain.errors import EmptyFeedbackError
from domain.feedback import FeedbackMessage
from domain.mailto import build_feedback_subject, build_mailto_url, decode_mailto_body

SPECIALS = st.sampled_from(list("&?=%#+/\\:;,.@ ") + ["\n", "\r\n", "á", "ñ", "ü", "😀", "漢"])
# Sin sustitutos sueltos (Cs): no existen en UTF-8 y `build_mailto_url` los cambia por `?`.
TEXTS = st.lists(st.one_of(st.characters(blacklist_categories=("Cs",)), SPECIALS), min_size=1, max_size=200).map("".join)


@given(text=TEXTS, category=st.sampled_from(["Idea", "Problema", "Mejora"]))
def test_property_62_decoded_body_is_the_sanitized_text(text: str, category: str) -> None:
    try:
        message = FeedbackMessage(category=category, text=text)  # type: ignore[arg-type]
    except EmptyFeedbackError:
        assume(False)
        return
    subject = build_feedback_subject(message.category, "1.0.0")

    url = build_mailto_url("dev@example.com", subject, message.text)

    assert decode_mailto_body(url) == message.text
    assert "\r\n" not in decode_mailto_body(url)