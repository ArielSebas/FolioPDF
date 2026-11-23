from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from domain.errors import (
    ErrorCode,
    ImageTooLargeDpiError,
    InvalidJpgQualityError,
    InvalidTotalPages,
    PageOutOfBounds,
)
from domain.images import (
    ImageExportOptions,
    ImageFormat,
    ImageQuality,
    check_pixel_limit,
    image_pixel_size,
    page_file_name,
)

A4 = (595.0, 842.0)


def test_defaults_are_png_150_dpi_jpg_85_and_10000_px() -> None:
    options = ImageExportOptions()
    assert options.format is ImageFormat.PNG
    assert options.quality is ImageQuality.STANDARD_150
    assert options.dpi == 150
    assert options.jpg_quality == 85
    assert options.max_side_px == 10_000


def test_quality_maps_to_dpi() -> None:
    assert [q.dpi for q in ImageQuality] == [96, 150, 300]
    assert ImageExportOptions(quality=ImageQuality.HIGH_300).dpi == 300
    assert ImageExportOptions(quality="SCREEN_96").dpi == 96  # type: ignore[arg-type]


def test_format_values_are_the_file_extensions() -> None:
    assert (ImageFormat.PNG.value, ImageFormat.JPG.value) == ("png", "jpg")


@pytest.mark.parametrize("value", [1, 85, 100])
def test_valid_jpg_quality_is_kept(value: int) -> None:
    assert ImageExportOptions(jpg_quality=value).jpg_quality == value


@pytest.mark.parametrize("value", [0, 101, -1, 85.5, 85.0, "85", None, True, False, [85]])
def test_invalid_jpg_quality_is_rejected_with_the_allowed_range(value: Any) -> None:
    with pytest.raises(InvalidJpgQualityError) as info:
        ImageExportOptions(jpg_quality=value)
    assert info.value.code is ErrorCode.INVALID_JPG_QUALITY
    assert (info.value.minimum, info.value.maximum) == (1, 100)


def test_options_are_immutable_closed_and_validate_the_side_limit() -> None:
    options = ImageExportOptions()
    with pytest.raises(ValidationError):
        options.jpg_quality = 50
    with pytest.raises(ValidationError):
        ImageExportOptions(max_side_px=0)
    with pytest.raises(ValidationError):
        ImageExportOptions(extra=1)  # type: ignore[call-arg]


def test_file_name_pads_to_three_digits() -> None:
    assert page_file_name("doc", 7, 10, ImageFormat.PNG) == "doc_007.png"
    assert page_file_name("doc", 1, 1, ImageFormat.JPG) == "doc_001.jpg"
    assert page_file_name("informe final", 999, 999, ImageFormat.PNG) == "informe final_999.png"


def test_file_name_uses_four_digits_for_1000_pages() -> None:
    assert page_file_name("doc", 1, 1000, ImageFormat.PNG) == "doc_0001.png"
    assert page_file_name("doc", 1000, 1000, ImageFormat.PNG) == "doc_1000.png"
    assert page_file_name("doc", 7, 100_000, ImageFormat.PNG) == "doc_000007.png"


def test_file_names_sort_alphabetically_in_page_order() -> None:
    names = [page_file_name("d", n, 1200, ImageFormat.PNG) for n in range(1, 1201)]
    assert names == sorted(names)


def test_file_name_rejects_pages_outside_the_document() -> None:
    with pytest.raises(PageOutOfBounds):
        page_file_name("doc", 0, 10, ImageFormat.PNG)
    with pytest.raises(PageOutOfBounds):
        page_file_name("doc", 11, 10, ImageFormat.PNG)
    with pytest.raises(InvalidTotalPages):
        page_file_name("doc", 1, 0, ImageFormat.PNG)


def test_pixel_size_rounds_up() -> None:
    assert image_pixel_size(72, 144, 144) == (144, 288)
    assert image_pixel_size(72, 144, 96) == (96, 192)
    assert image_pixel_size(*A4, 150) == (1240, 1755)
    assert image_pixel_size(*A4, 300) == (2480, 3509)


def test_pixel_limit_accepts_the_exact_limit_and_rejects_above() -> None:
    # 72 puntos a 300 DPI = 300 px; alto 72 pt.
    check_pixel_limit(72, 72, 300, 300)
    with pytest.raises(ImageTooLargeDpiError) as info:
        check_pixel_limit(72, 72, 300, 299)
    assert info.value.code is ErrorCode.IMAGE_TOO_LARGE_DPI


def test_pixel_limit_checks_width_and_height() -> None:
    check_pixel_limit(*A4, 300, 10_000)
    with pytest.raises(ImageTooLargeDpiError):
        check_pixel_limit(14_400, 100, 300, 10_000)  # ancho: 60 000 px
    with pytest.raises(ImageTooLargeDpiError):
        check_pixel_limit(100, 14_400, 96, 10_000)  # alto: 19 200 px
    check_pixel_limit(14_400, 14_400, 96, 20_000)


@pytest.mark.parametrize("args", [(0, 10, 150), (10, -1, 150), (float("nan"), 10, 150), (10, 10, 0)])
def test_pixel_size_rejects_invalid_dimensions(args: tuple[float, float, int]) -> None:
    with pytest.raises(ValueError):
        image_pixel_size(*args)