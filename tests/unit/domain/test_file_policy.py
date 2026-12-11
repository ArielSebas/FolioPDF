from __future__ import annotations

import pytest

from domain.errors import ErrorCode, FileEmptyError, ImageDecodeError, LimitExceededError, NotAPdfError
from domain.file_policy import (
    IMAGE_REASON_TOO_LARGE,
    LIMIT_KIND_PAGES,
    LIMIT_KIND_SIZE,
    PDF_SIGNATURE,
    SIGNATURE_LENGTH,
    check_image_limits,
    check_limits,
    check_signature,
)

MB_500 = 500 * 1024 * 1024


def test_signature_constants() -> None:
    assert PDF_SIGNATURE == b"%PDF-"
    assert SIGNATURE_LENGTH == 5


@pytest.mark.parametrize(
    "header",
    [b"%PDF-", b"%PDF-1.7\n%\xe2\xe3\xcf\xd3", b"%PDF-2.0", b"%PDF-\x00\x00"],
)
def test_valid_signatures_are_accepted(header: bytes) -> None:
    check_signature("a.pdf", len(header), header)


@pytest.mark.parametrize(
    "header",
    [
        b"%PDF",  # solo 4 bytes
        b"%pdf-",
        b" %PDF-",
        b"\xef\xbb\xbf%PDF-",
        b"PK\x03\x04\x14",
        b"<html>",
        b"%PDF1",
        b"",
        b"\x00" * 5,
    ],
)
def test_invalid_signatures_are_rejected_as_not_a_pdf(header: bytes) -> None:
    with pytest.raises(NotAPdfError) as info:
        check_signature("a.pdf", max(len(header), 1), header)
    assert info.value.code is ErrorCode.NOT_A_PDF
    assert info.value.name == "a.pdf"


def test_empty_file_is_rejected_as_empty_before_the_signature() -> None:
    with pytest.raises(FileEmptyError) as info:
        check_signature("vacío.pdf", 0, b"")
    assert info.value.code is ErrorCode.FILE_EMPTY
    assert info.value.name == "vacío.pdf"
    with pytest.raises(FileEmptyError):
        check_signature("vacío.pdf", 0, b"%PDF-")  # el tamaño 0 manda


def test_negative_size_is_a_programming_error() -> None:
    with pytest.raises(ValueError):
        check_signature("a.pdf", -1, b"%PDF-")


def test_limits_at_the_exact_boundary_are_accepted() -> None:
    check_limits("a.pdf", MB_500, 2000)
    check_limits("a.pdf", 0, 0)
    check_limits("a.pdf", 1, 1)


def test_size_over_the_limit_reports_size_and_its_value() -> None:
    with pytest.raises(LimitExceededError) as info:
        check_limits("grande.pdf", MB_500 + 1, 10)
    error = info.value
    assert error.code is ErrorCode.LIMIT_EXCEEDED
    assert (error.name, error.kind, error.limit) == ("grande.pdf", LIMIT_KIND_SIZE, 524_288_000)


def test_pages_over_the_limit_report_pages_and_their_value() -> None:
    with pytest.raises(LimitExceededError) as info:
        check_limits("largo.pdf", 1000, 2001)
    assert (info.value.kind, info.value.limit) == (LIMIT_KIND_PAGES, 2000)


def test_size_is_reported_first_when_both_limits_are_exceeded() -> None:
    with pytest.raises(LimitExceededError) as info:
        check_limits("x.pdf", MB_500 + 1, 5000)
    assert info.value.kind == LIMIT_KIND_SIZE


def test_configured_limits_replace_the_defaults() -> None:
    check_limits("a.pdf", 100, 10, max_file_size_bytes=100, max_pages=10)
    with pytest.raises(LimitExceededError) as info:
        check_limits("a.pdf", 101, 10, max_file_size_bytes=100, max_pages=10)
    assert info.value.limit == 100
    with pytest.raises(LimitExceededError) as info:
        check_limits("a.pdf", 100, 11, max_file_size_bytes=100, max_pages=10)
    assert info.value.limit == 10


def test_negative_values_are_a_programming_error() -> None:
    with pytest.raises(ValueError):
        check_limits("a.pdf", -1, 1)
    with pytest.raises(ValueError):
        check_limits("a.pdf", 1, -1)


# -- check_image_limits ------------------------------------------------------------------------

LIMITS = {"max_image_bytes": 1000, "max_side_px": 100, "max_pixels": 5000}


def test_an_image_within_the_limits_is_accepted() -> None:
    check_image_limits("a.png", 10, 50, 40, **LIMITS)


def test_every_limit_accepts_its_exact_value() -> None:
    check_image_limits("a.png", 1000, 50, 100, **LIMITS)  # peso exacto y lado exacto
    check_image_limits("a.png", 0, 100, 50, **LIMITS)  # píxeles exactos (5000) y archivo vacío
    check_image_limits("a.png", 1, 1, 1, **LIMITS)


def test_an_image_over_the_byte_limit_reports_size() -> None:
    with pytest.raises(LimitExceededError) as info:
        check_image_limits("grande.png", 1001, 10, 10, **LIMITS)
    assert (info.value.name, info.value.kind, info.value.limit) == ("grande.png", LIMIT_KIND_SIZE, 1000)


@pytest.mark.parametrize("width, height", [(101, 10), (10, 101), (101, 101)])
def test_an_image_over_the_side_limit_is_too_large(width: int, height: int) -> None:
    with pytest.raises(ImageDecodeError) as info:
        check_image_limits("ancha.png", 10, width, height, **LIMITS)
    assert info.value.code is ErrorCode.IMAGE_DECODE
    assert (info.value.name, info.value.reason) == ("ancha.png", IMAGE_REASON_TOO_LARGE)


def test_an_image_over_the_pixel_limit_is_too_large() -> None:
    with pytest.raises(ImageDecodeError) as info:
        check_image_limits("enorme.png", 10, 100, 51, **LIMITS)  # 5100 > 5000, lados válidos
    assert info.value.reason == IMAGE_REASON_TOO_LARGE


def test_size_is_reported_before_the_dimensions() -> None:
    with pytest.raises(LimitExceededError):
        check_image_limits("a.png", 1001, 500, 500, **LIMITS)


@pytest.mark.parametrize(
    "args",
    [
        {"size_bytes": -1},
        {"width_px": 0},
        {"width_px": -5},
        {"height_px": 0},
        {"height_px": -5},
        {"max_image_bytes": 0},
        {"max_side_px": 0},
        {"max_pixels": -1},
    ],
)
def test_invalid_arguments_are_a_programming_error(args: dict[str, int]) -> None:
    values = {"size_bytes": 10, "width_px": 10, "height_px": 10, **LIMITS, **args}
    with pytest.raises(ValueError):
        check_image_limits(
            "a.png",
            values["size_bytes"],
            values["width_px"],
            values["height_px"],
            max_image_bytes=values["max_image_bytes"],
            max_side_px=values["max_side_px"],
            max_pixels=values["max_pixels"],
        )