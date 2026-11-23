"""Integración de ``MailtoFeedbackAdapter`` con un ``UrlOpenerPort`` registrador (23.2)."""
from __future__ import annotations

from urllib.parse import parse_qs, unquote, urlsplit

import pytest

from application.ports.feedback import DeliveryStatus
from application.use_cases.send_feedback import FeedbackRequest, SendFeedback
from domain.config import AppConfig
from domain.feedback import FeedbackCategory, FeedbackMessage
from domain.mailto import decode_mailto_body
from infrastructure.feedback.mailto_adapter import MailtoFeedbackAdapter
from tests.support.fakes import FakeUrlOpener

pytestmark = pytest.mark.integration

EMAIL = "dev@ejemplo.test"  # dirección ficticia de prueba (dominio reservado .test)
VERSION = "1.0.0"


def config(**values: object) -> AppConfig:
    return AppConfig(developer_email=EMAIL, **values)  # type: ignore[arg-type]


def message(text: str, category: FeedbackCategory = FeedbackCategory.IDEA) -> FeedbackMessage:
    return FeedbackMessage(category=category, text=text)


def fields(url: str) -> dict[str, list[str]]:
    return parse_qs(urlsplit(url).query, keep_blank_values=True)


def test_opens_url_with_only_subject_and_body() -> None:
    opener = FakeUrlOpener()
    result = MailtoFeedbackAdapter(config(), opener).deliver(message("Me gusta la app"), VERSION)
    assert result.status is DeliveryStatus.OPENED
    [url] = opener.urls
    parts = urlsplit(url)
    assert parts.scheme == "mailto" and unquote(parts.path) == EMAIL
    assert set(fields(url)) == {"subject", "body"}
    assert fields(url)["subject"] == ["[Idea] FolioPDF 1.0.0"]
    assert fields(url)["body"] == ["Me gusta la app"]


@pytest.mark.parametrize(
    "text",
    [
        "Acción con tildes: áéíóú ÁÉÍÓÚ ü ñ Ñ ¿¡",
        "Línea uno\nLínea dos\n\nLínea cuatro",
        "x&cc=otro@malo.test&bcc=b@malo.test",
        "a?subject=falso#frag%0D%0Abcc:z@malo.test",
        "fin\nbcc: z@malo.test\nattach=C:\\secreto.pdf",
        "emoji 🙂 y comillas \"dobles\" 'simples' <html>",
    ],
)
def test_body_round_trips_and_injection_adds_no_fields(text: str) -> None:
    opener = FakeUrlOpener()
    MailtoFeedbackAdapter(config(), opener).deliver(message(text), VERSION)
    [url] = opener.urls
    assert set(fields(url)) == {"subject", "body"}
    assert unquote(urlsplit(url).path) == EMAIL
    assert decode_mailto_body(url) == text
    assert "\n" not in url and "\r" not in url and " " not in url


def test_line_breaks_are_encoded_as_crlf() -> None:
    opener = FakeUrlOpener()
    MailtoFeedbackAdapter(config(), opener).deliver(message("uno\ndos"), VERSION)
    assert "uno%0D%0Ados" in opener.urls[0]


def test_category_and_version_go_in_a_single_line_subject() -> None:
    opener = FakeUrlOpener()
    adapter = MailtoFeedbackAdapter(config(), opener)
    adapter.deliver(message("hola", FeedbackCategory.PROBLEM), "2.0\nbcc: x@malo.test")
    [subject] = fields(opener.urls[0])["subject"]
    assert subject.startswith("[Problema] FolioPDF 2.0")
    assert "\n" not in subject and "\r" not in subject
    assert set(fields(opener.urls[0])) == {"subject", "body"}


@pytest.mark.parametrize("email", ["", "   ", "sin-arroba", "@dominio.test", "a@sinpunto", "a@b@c.test"])
def test_missing_or_invalid_email_is_not_configured(email: str) -> None:
    opener = FakeUrlOpener()
    cfg = AppConfig.model_construct(**{**AppConfig().model_dump(), "developer_email": email})
    result = MailtoFeedbackAdapter(cfg, opener).deliver(message("hola"), VERSION)
    assert result.status is DeliveryStatus.NOT_CONFIGURED
    assert opener.urls == []


def test_default_config_has_no_email_and_is_not_configured() -> None:
    opener = FakeUrlOpener()
    result = MailtoFeedbackAdapter(AppConfig(), opener).deliver(message("hola"), VERSION)
    assert result.status is DeliveryStatus.NOT_CONFIGURED
    assert opener.urls == []


def test_too_long_url_does_not_open_client() -> None:
    opener = FakeUrlOpener()
    adapter = MailtoFeedbackAdapter(config(mailto_max_url_length=200), opener)
    result = adapter.deliver(message("ñ" * 100), VERSION)  # cada ñ ocupa 6 caracteres codificada
    assert result.status is DeliveryStatus.URL_TOO_LONG
    assert opener.urls == []


def test_url_exactly_at_limit_is_opened() -> None:
    probe = MailtoFeedbackAdapter(config(), FakeUrlOpener())
    length = len(probe.build_url(message("hola"), VERSION) or "")
    opener = FakeUrlOpener()
    result = MailtoFeedbackAdapter(config(mailto_max_url_length=max(length, 200)), opener).deliver(
        message("hola"), VERSION
    )
    assert result.status is DeliveryStatus.OPENED
    assert len(opener.urls) == 1


def test_longest_valid_message_with_default_limit_reports_too_long() -> None:
    opener = FakeUrlOpener()
    result = MailtoFeedbackAdapter(config(), opener).deliver(message("á" * 2000), VERSION)
    assert result.status is DeliveryStatus.URL_TOO_LONG
    assert opener.urls == []


def test_no_mail_client_when_opener_reports_failure() -> None:
    opener = FakeUrlOpener(handled=False)
    result = MailtoFeedbackAdapter(config(), opener).deliver(message("hola"), VERSION)
    assert result.status is DeliveryStatus.NO_MAIL_CLIENT
    assert len(opener.urls) == 1


def test_no_mail_client_when_opener_raises_os_error() -> None:
    class Raising:
        def open_url(self, url: str) -> bool:
            raise OSError("sin asociación")

    result = MailtoFeedbackAdapter(config(), Raising()).deliver(message("hola"), VERSION)
    assert result.status is DeliveryStatus.NO_MAIL_CLIENT


def test_subject_is_trimmed_to_configured_length() -> None:
    opener = FakeUrlOpener()
    MailtoFeedbackAdapter(config(subject_max_chars=10), opener).deliver(message("hola"), VERSION)
    assert fields(opener.urls[0])["subject"] == ["[Idea] Fol"]


def test_url_contains_no_file_references_or_attachments() -> None:
    opener = FakeUrlOpener()
    MailtoFeedbackAdapter(config(), opener).deliver(message("texto"), VERSION)
    lowered = opener.urls[0].lower()
    assert "attach" not in lowered and "file" not in lowered and ".pdf" not in lowered


def test_send_feedback_use_case_with_real_adapter() -> None:
    opener = FakeUrlOpener()
    use_case = SendFeedback(MailtoFeedbackAdapter(config(), opener))
    result = use_case.execute(FeedbackRequest(category="Mejora", text="  Más zoom\n", app_version=VERSION))
    assert result.status is DeliveryStatus.OPENED
    assert decode_mailto_body(opener.urls[0]) == "Más zoom"
    assert fields(opener.urls[0])["subject"] == ["[Mejora] FolioPDF 1.0.0"]
