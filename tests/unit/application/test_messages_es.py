from __future__ import annotations

import inspect
import re

import pytest

from application.messages_es import MessageCatalog, format_size
from application.ports.feedback import DeliveryStatus
from domain import errors
from domain.errors import (
    EncryptedInsertNotAllowedError,
    EncryptedMergeNotAllowedError,
    ErrorCode,
    FolioError,
    InvalidJpgQualityError,
    InvalidMergeCountError,
    InvalidPageInputError,
    LimitExceededError,
    OcrPageError,
    PageOutOfBounds,
    PageTooLargeError,
    PathInvalidError,
    InsufficientSpaceError,
)
from domain.paths import PathProblem

CATALOG = MessageCatalog()
_TECHNICAL = re.compile(
    r"Traceback|Exception|Error\b|Error\(|\bFolio|\bdomain\b|\bNone\b|\{|\}|\.py\b|_[A-Z]+\b"
)


def _sample_errors() -> list[FolioError]:
    return [
        PageOutOfBounds(7, 5),
        InvalidMergeCountError(1, 2, 50),
        InvalidJpgQualityError(0, 1, 100),
        InvalidPageInputError(12),
        LimitExceededError("a.pdf", "size", 50 * 1024 * 1024),
        LimitExceededError("a.pdf", "pages", 1000),
        OcrPageError(3, "ValueError: boom"),
        PageTooLargeError(4),
        InsufficientSpaceError(300 * 1024 * 1024),
    ]


def test_every_error_code_has_a_spanish_message() -> None:
    for code in ErrorCode:
        text = CATALOG.message(code, {})
        assert text.strip(), code
        assert code.value not in text


def test_messages_have_no_technical_content_without_params() -> None:
    for code in ErrorCode:
        text = CATALOG.message(code)
        assert _TECHNICAL.search(text) is None, (code, text)


def test_no_message_contains_an_exception_class_name() -> None:
    names = [
        cls.__name__
        for _, cls in inspect.getmembers(errors, inspect.isclass)
        if issubclass(cls, FolioError)
    ]
    assert names
    for code in ErrorCode:
        text = CATALOG.message(code)
        assert not any(name in text for name in names), text


def test_sample_errors_render_without_technical_text() -> None:
    for error in _sample_errors():
        text = CATALOG.message_for(error)
        assert type(error).__name__ not in text
        assert error.code.value not in text
        assert _TECHNICAL.search(text) is None, text


def test_out_of_bounds_mentions_total_pages() -> None:
    text = CATALOG.message_for(PageOutOfBounds(7, 5))
    assert "5 páginas" in text
    assert "página 7" in text


def test_merge_count_jpg_quality_and_page_input_use_their_limits() -> None:
    assert "entre 2 y 50" in CATALOG.message_for(InvalidMergeCountError(1, 2, 50))
    assert "entre 1 y 100" in CATALOG.message_for(InvalidJpgQualityError(0, 1, 100))
    assert "entre 1 y 12" in CATALOG.message_for(InvalidPageInputError(12))


def test_limit_exceeded_distinguishes_size_and_pages() -> None:
    size = CATALOG.message_for(LimitExceededError("a.pdf", "size", 50 * 1024 * 1024))
    pages = CATALOG.message_for(LimitExceededError("a.pdf", "pages", 1000))
    assert "50 MB" in size
    assert "1000 páginas" in pages


def test_insufficient_space_shows_required_size() -> None:
    assert "300 MB" in CATALOG.message_for(InsufficientSpaceError(300 * 1024 * 1024))


def test_ocr_page_failure_shows_page_but_not_cause() -> None:
    text = CATALOG.message_for(OcrPageError(3, "ValueError: boom"))
    assert "página 3" in text
    assert "boom" not in text


@pytest.mark.parametrize("problem", list(PathProblem))
def test_every_path_problem_has_its_own_message(problem: PathProblem) -> None:
    text = CATALOG.message_for(PathInvalidError(problem, "x"))
    assert problem.value not in text
    assert text != CATALOG.message_for(PathInvalidError("OTRO"))


def test_missing_params_do_not_break_messages() -> None:
    for code in ErrorCode:
        CATALOG.message(code, {})


def test_every_delivery_status_has_a_message() -> None:
    for status in DeliveryStatus:
        text = CATALOG.delivery_message(status)
        assert text
        assert status.value not in text
    assert "Copiar mensaje" in CATALOG.delivery_message(DeliveryStatus.URL_TOO_LONG)


@pytest.mark.parametrize(
    ("size", "expected"),
    [(1, "1 KB"), (1025, "2 KB"), (1024 * 1024, "1 MB"), (1024 * 1024 + 1, "2 MB"),
     (2 * 1024**3, "2,0 GB")],
)
def test_format_size_rounds_up(size: int, expected: str) -> None:
    assert format_size(size) == expected

@pytest.mark.parametrize(
    ("reason", "expected"),
    [("NOT_FOUND", "no existe"), ("NOT_A_FILE", "no es un archivo"), ("NO_PERMISSION", "permiso")],
)
def test_unreadable_input_says_which_condition_failed(reason: str, expected: str) -> None:
    text = CATALOG.message(ErrorCode.INPUT_UNREADABLE, {"name": "a.pdf", "reason": reason})
    assert expected in text
    assert "a.pdf" in text
    assert reason not in text


def test_page_too_large_names_the_page_and_says_what_to_do() -> None:
    text = CATALOG.message_for(PageTooLargeError(12))
    assert "página 12" in text and "zoom" in text and "Word" in text and "imagen" in text
    assert "página" in CATALOG.message(ErrorCode.PAGE_TOO_LARGE, {})  # sin parámetros también sirve


def test_page_too_large_text_does_not_tie_the_image_option_to_searchable_pdf() -> None:
    text = CATALOG.message_for(PageTooLargeError(3))
    assert text == (
        "La página 3 es demasiado grande para procesarla de forma segura. "
        "En el visor, reduce el zoom. Si estás usando PDF a Word, puedes dejar esa "
        "página como imagen sin reconocer su texto."
    )
    assert "buscable" not in text


def test_insert_encrypted_message_says_what_to_do_first() -> None:
    text = CATALOG.message_for(EncryptedInsertNotAllowedError("externo.pdf"))
    assert text == (
        "El archivo «externo.pdf» está protegido con contraseña o con restricciones, "
        "así que no se pueden insertar sus páginas. "
        "Usa primero «Quitar contraseña» si deseas insertarlo."
    )
    assert "Quitar contraseña" in CATALOG.message(ErrorCode.INSERT_ENCRYPTED_NOT_ALLOWED)
    assert text != CATALOG.message_for(EncryptedMergeNotAllowedError("externo.pdf"))