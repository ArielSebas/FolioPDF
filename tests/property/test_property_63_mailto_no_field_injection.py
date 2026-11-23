"""Property 63: La URL `mailto` no admite inyección de campos.

**Validates: Requirements 18.2, 18.4**
"""

from __future__ import annotations

from urllib.parse import parse_qsl, urlsplit

from hypothesis import given
from hypothesis import strategies as st

from domain.mailto import SUBJECT_MAX_CHARS, build_mailto_url

INJECTION_PIECES = st.sampled_from(
    ["&cc=x@y.com", "?bcc=z@y.com", "&body=falso", "&subject=otro", "\n", "\r\n",
     "\nBcc: a@b.com", "#frag", "%0D%0A", "%26cc%3D", "=", "&", "?", "+", " "]
)
USER_TEXT = st.lists(st.one_of(st.text(max_size=20), INJECTION_PIECES), max_size=30).map("".join)


@given(to=USER_TEXT, subject=USER_TEXT, body=USER_TEXT)
def test_property_63_only_subject_and_body_fields_exist(
    to: str, subject: str, body: str
) -> None:
    url = build_mailto_url(to, subject, body)

    fields = parse_qsl(urlsplit(url).query, keep_blank_values=True)
    assert [name for name, _ in fields] == ["subject", "body"]
    # La URL tiene exactamente un "?" y un "&" estructurales, sin "#" ni saltos crudos.
    assert url.count("?") == 1
    assert url.count("&") == 1
    assert "#" not in url
    assert not any(char in url for char in "\r\n ")


@given(subject=USER_TEXT)
def test_property_63_subject_is_one_line_and_at_most_150_characters(subject: str) -> None:
    url = build_mailto_url("dev@example.com", subject, "cuerpo")

    decoded_subject = dict(parse_qsl(urlsplit(url).query, keep_blank_values=True))["subject"]
    assert len(decoded_subject) <= SUBJECT_MAX_CHARS
    assert "\n" not in decoded_subject and "\r" not in decoded_subject