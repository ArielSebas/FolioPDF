"""Property 61: El contenido enviado se limita a categoría, texto y versión.

**Validates: Requirements 17.10**
"""

from __future__ import annotations

from urllib.parse import parse_qsl, urlsplit

from hypothesis import assume, given
from hypothesis import strategies as st

from domain.feedback import FeedbackCategory, FeedbackMessage
from domain.mailto import build_feedback_subject, build_mailto_url, decode_mailto_body

VERSIONS = (
    st.text(alphabet=st.characters(blacklist_categories=("Cc", "Cs")), min_size=1, max_size=30)
    .map(str.strip)
    .filter(bool)
)
TEXTS = st.text(min_size=1, max_size=300)


@given(category=st.sampled_from(list(FeedbackCategory)), text=TEXTS, version=VERSIONS)
def test_property_61_only_category_text_and_version_are_sent(
    category: FeedbackCategory, text: str, version: str
) -> None:
    from domain.errors import EmptyFeedbackError

    try:
        message = FeedbackMessage(category=category, text=text)
    except EmptyFeedbackError:
        assume(False)
        return
    subject = build_feedback_subject(message.category, version)
    url = build_mailto_url("dev@example.com", subject, message.text)

    fields = parse_qsl(urlsplit(url).query, keep_blank_values=True)
    assert [name for name, _ in fields] == ["subject", "body"]
    decoded = dict(fields)
    assert decoded["subject"] == f"[{category.value}] FolioPDF {version}"
    assert decode_mailto_body(url) == message.text
    # Ningún otro dato: el destinatario es lo único que precede a los campos.
    assert url.startswith("mailto:dev@example.com?subject=")