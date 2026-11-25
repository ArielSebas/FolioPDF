from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from domain.config import (
    DEFAULT_OCR_CHECK_TIMEOUT_S,
    DEFAULT_TEXT_THRESHOLD,
    AppConfig,
    ZoomConfig,
)


def test_defaults_match_the_approved_design() -> None:
    cfg = AppConfig()
    assert DEFAULT_TEXT_THRESHOLD == 20
    assert cfg.text_threshold == 20
    assert cfg.page_cache_size == 20
    assert (cfg.zoom.min_centi_percent, cfg.zoom.max_centi_percent) == (2_500, 40_000)
    assert cfg.zoom.step_centi_percent == 1_000
    assert cfg.max_file_size_bytes == 524_288_000
    assert cfg.max_pages == 2000
    assert cfg.max_path_length == 259
    assert cfg.mailto_max_url_length == 2000
    assert cfg.ocr_dpi == 300
    assert cfg.ocr_languages == "spa+eng"
    assert cfg.terminate_grace_s == 5.0
    assert cfg.ocr_check_timeout_s == 10.0
    assert cfg.ocr_page_timeout_s == 120.0
    assert cfg.developer_email == ""


def test_ocr_check_timeout_tolerates_a_cold_start_antivirus_scan() -> None:
    """Medido en el ejecutable: la primera comprobación en frío superó 2 s."""
    assert DEFAULT_OCR_CHECK_TIMEOUT_S == 10.0
    assert AppConfig().ocr_check_timeout_s == DEFAULT_OCR_CHECK_TIMEOUT_S
    assert AppConfig(ocr_check_timeout_s=3.5).ocr_check_timeout_s == 3.5  # sigue configurable


@pytest.mark.parametrize("size", [5, 20, 200])
def test_valid_cache_size_is_kept(size: int) -> None:
    assert AppConfig(page_cache_size=size).page_cache_size == size


@pytest.mark.parametrize("size", [4, 201, 0, -1, "20", None, 10.5, True])
def test_invalid_cache_size_falls_back_to_20(size: Any) -> None:
    assert AppConfig(page_cache_size=size).page_cache_size == 20


def test_absent_cache_size_is_20() -> None:
    assert AppConfig.model_validate({}).page_cache_size == 20


def test_valid_zoom_is_kept() -> None:
    zoom = ZoomConfig(min_centi_percent=5_000, max_centi_percent=20_000, step_centi_percent=500)
    assert (zoom.min_centi_percent, zoom.max_centi_percent, zoom.step_centi_percent) == (
        5_000,
        20_000,
        500,
    )


@pytest.mark.parametrize(
    "values",
    [
        {"min_centi_percent": 40_000, "max_centi_percent": 2_500},
        {"min_centi_percent": 5_000, "max_centi_percent": 5_000},
        {"min_centi_percent": 0},
        {"max_centi_percent": -10},
        {"step_centi_percent": 0},
        {"min_centi_percent": "abc"},
        {"step_centi_percent": None},
        {"max_centi_percent": 1.5},
    ],
)
def test_invalid_zoom_falls_back_to_defaults(values: dict[str, Any]) -> None:
    zoom = ZoomConfig.model_validate(values)
    assert (zoom.min_centi_percent, zoom.max_centi_percent, zoom.step_centi_percent) == (
        2_500,
        40_000,
        1_000,
    )


def test_invalid_zoom_inside_app_config_falls_back() -> None:
    cfg = AppConfig.model_validate({"zoom": {"min_centi_percent": 9, "max_centi_percent": 1}})
    assert cfg.zoom == ZoomConfig()
    assert AppConfig.model_validate({"zoom": "x"}).zoom == ZoomConfig()


def test_developer_email_is_optional_and_validated() -> None:
    assert AppConfig(developer_email="dev@example.com").developer_email == "dev@example.com"
    assert AppConfig(developer_email="no-es-correo").developer_email == ""


@pytest.mark.parametrize(
    "field,value",
    [("max_path_length", 260), ("max_path_length", 99), ("mailto_max_url_length", 199)],
)
def test_out_of_range_limits_are_rejected(field: str, value: int) -> None:
    with pytest.raises(ValidationError):
        AppConfig.model_validate({field: value})


def test_config_is_immutable() -> None:
    with pytest.raises(ValidationError):
        AppConfig().max_pages = 1  # type: ignore[misc]
