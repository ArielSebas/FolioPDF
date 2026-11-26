"""Límites de seguridad del dominio: render de páginas, cotas de la configuración y extensiones."""
from __future__ import annotations

import math
from typing import Any

import pytest
from pydantic import ValidationError

from domain.config import (
    DEFAULT_MAX_IMAGE_PIXELS,
    DEFAULT_MAX_RENDER_PIXELS,
    AppConfig,
    is_network_path,
)
from domain.errors import ErrorCode, PageTooLargeError
from domain.images import check_render_limit
from domain.paths import ensure_extension

LETTER = (612.0, 792.0)
A0 = (2384.0, 3370.0)
HUGE = (14_400.0, 14_400.0)


# --- Límite de píxeles al renderizar -----------------------------------------------------------


def test_normal_pages_are_allowed_at_ocr_and_zoom_scales() -> None:
    check_render_limit(*LETTER, 300 / 72, DEFAULT_MAX_RENDER_PIXELS, 1)
    check_render_limit(*LETTER, 4.0, DEFAULT_MAX_RENDER_PIXELS, 1)  # zoom máximo del visor
    check_render_limit(*A0, 300 / 72, DEFAULT_MAX_RENDER_PIXELS, 1)  # una A0 escaneada a 300 DPI


def test_a_huge_page_is_rejected_with_its_human_page_number() -> None:
    with pytest.raises(PageTooLargeError) as info:
        check_render_limit(*HUGE, 1.0, DEFAULT_MAX_RENDER_PIXELS, 7)
    assert info.value.code is ErrorCode.PAGE_TOO_LARGE
    assert info.value.page == 7 and info.value.params == {"page": 7}


def test_the_exact_limit_is_accepted_and_one_pixel_more_is_not() -> None:
    check_render_limit(1000.0, 500.0, 1.0, 500_000, 1)
    with pytest.raises(PageTooLargeError):
        check_render_limit(1000.0, 501.0, 1.0, 500_000, 1)


def test_a_huge_page_that_fits_at_a_low_zoom_is_allowed() -> None:
    check_render_limit(*HUGE, 0.25, DEFAULT_MAX_RENDER_PIXELS, 1)  # 25 %: el zoom mínimo
    with pytest.raises(PageTooLargeError):
        check_render_limit(*HUGE, 300 / 72, DEFAULT_MAX_RENDER_PIXELS, 1)  # OCR: 60000 px por lado


@pytest.mark.parametrize("bad", [math.inf, math.nan])
def test_non_finite_sizes_are_rejected(bad: float) -> None:
    with pytest.raises(PageTooLargeError):
        check_render_limit(bad, 100.0, 1.0, DEFAULT_MAX_RENDER_PIXELS, 1)
    with pytest.raises(PageTooLargeError):
        check_render_limit(100.0, 100.0, bad, DEFAULT_MAX_RENDER_PIXELS, 1)


# --- Cotas de la configuración ------------------------------------------------------------------


def test_new_limits_have_safe_defaults() -> None:
    config = AppConfig()
    assert config.max_image_pixels == DEFAULT_MAX_IMAGE_PIXELS == 100_000_000
    assert config.max_render_pixels == DEFAULT_MAX_RENDER_PIXELS == 150_000_000


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("max_pages", 10**12),
        ("max_file_size_bytes", 10**15),
        ("max_images", 10**6),
        ("max_image_bytes", 10**15),
        ("max_image_pixels", 10**12),
        ("max_render_pixels", 10**12),
        ("max_image_side_px", 10**9),
        ("ocr_page_timeout_s", 10**9),
        ("terminate_grace_s", 10**6),
        ("delete_retries", 10**6),
        ("mailto_max_url_length", 10**7),
        ("text_threshold", 10**9),
    ],
)
def test_absurd_limits_are_rejected(field: str, value: Any) -> None:
    with pytest.raises(ValidationError):
        AppConfig(**{field: value})


@pytest.mark.parametrize(
    ("field", "value"),
    [("max_pages", 20_000), ("max_image_side_px", 30_000), ("max_render_pixels", 500_000_000)],
)
def test_the_ceiling_itself_is_accepted(field: str, value: int) -> None:
    assert getattr(AppConfig(**{field: value}), field) == value


@pytest.mark.parametrize("path", [r"\\servidor\recurso\tesseract.exe", "//servidor/recurso/tesseract.exe"])
def test_network_tesseract_paths_are_rejected(path: str) -> None:
    with pytest.raises(ValidationError):
        AppConfig(tesseract_path=path)


@pytest.mark.parametrize(
    "path",
    [
        r"C:\Windows\System32\cmd.exe",
        r"C:\Tools\tesseract.bat",
        r"C:\Tools\tesseract.exe.exe",
        r"C:\Tools\mytesseract.exe",
        r"C:\Tools\tesseract",
        r"C:\Tools\tesseract.exe\payload.dll",
    ],
)
def test_tesseract_path_must_be_tesseract_exe(path: str) -> None:
    with pytest.raises(ValidationError):
        AppConfig(tesseract_path=path)


@pytest.mark.parametrize(
    "path",
    [
        "",
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Tools\TESSERACT.EXE",
        r"third_party\tesseract\tesseract.exe",
        "tesseract.exe",
    ],
)
def test_local_tesseract_paths_are_accepted(path: str) -> None:
    assert AppConfig(tesseract_path=path).tesseract_path == path


def test_tessdata_dir_cannot_be_a_network_path() -> None:
    with pytest.raises(ValidationError):
        AppConfig(tessdata_dir=r"\\servidor\share\tessdata")
    assert AppConfig(tessdata_dir=r"C:\Datos\tessdata").tessdata_dir == r"C:\Datos\tessdata"


def test_network_path_detection() -> None:
    assert is_network_path(r"\\server\share") and is_network_path("//server/share")
    assert is_network_path(r"\\?\C:\largo") and is_network_path(r"  \\server\x")
    assert not is_network_path(r"C:\local") and not is_network_path(r"carpeta\relativa")


# --- Extensión del destino -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "extension", "expected"),
    [
        ("informe", ".pdf", "informe.pdf"),
        ("informe.pdf", ".pdf", "informe.pdf"),
        ("informe.PDF", ".pdf", "informe.PDF"),
        ("x.bat", ".pdf", "x.bat.pdf"),
        ("x.docx", ".pdf", "x.docx.pdf"),
        ("v1.2", ".docx", "v1.2.docx"),
        ("C:\\Mis docs\\archivo", ".docx", "C:\\Mis docs\\archivo.docx"),
        ("C:\\Mis docs.v2\\archivo", ".pdf", "C:\\Mis docs.v2\\archivo.pdf"),
        ("informe.", ".pdf", "informe..pdf"),
    ],
)
def test_ensure_extension(name: str, extension: str, expected: str) -> None:
    assert ensure_extension(name, extension) == expected