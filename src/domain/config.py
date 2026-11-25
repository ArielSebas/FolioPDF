"""Configuración de la aplicación como modelos Pydantic v2 puros.

La lectura de archivos JSON vive en ``infrastructure``; aquí solo hay valores por defecto y
validadores. El zoom se expresa en centésimas de porcentaje (100 % == 10_000).
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

DEFAULT_TEXT_THRESHOLD = 20

DEFAULT_PAGE_CACHE_SIZE = 20
MIN_PAGE_CACHE_SIZE = 5
MAX_PAGE_CACHE_SIZE = 200

DEFAULT_ZOOM_MIN = 2_500
DEFAULT_ZOOM_MAX = 40_000
DEFAULT_ZOOM_STEP = 1_000

DEFAULT_MAX_FILE_SIZE_BYTES = 524_288_000
DEFAULT_MAX_PAGES = 2_000
DEFAULT_MAX_PATH_LENGTH = 259
DEFAULT_MAX_IMAGE_SIDE_PX = 10_000
DEFAULT_MAILTO_MAX_URL_LENGTH = 2_000
DEFAULT_OCR_DPI: Literal[300] = 300
DEFAULT_OCR_LANGUAGES: Literal["spa+eng"] = "spa+eng"
# La primera ejecución de ``tesseract --version`` tras arrancar Windows puede tardar varios
# segundos mientras Windows Defender analiza el binario (medido: > 2 s en frío, ~1 s en caliente).
DEFAULT_OCR_CHECK_TIMEOUT_S = 10.0

_EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _is_plain_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


class ZoomConfig(BaseModel):
    """Límites y paso del zoom en centésimas de porcentaje (25 % == 2_500).

    Si algún valor no es entero, es ≤ 0, o el mínimo es ≥ al máximo, los tres campos vuelven
    a sus valores por defecto (25 %, 400 % y paso de 10 %).
    """

    model_config = ConfigDict(frozen=True)

    min_centi_percent: int = DEFAULT_ZOOM_MIN
    max_centi_percent: int = DEFAULT_ZOOM_MAX
    step_centi_percent: int = DEFAULT_ZOOM_STEP

    @model_validator(mode="before")
    @classmethod
    def _fall_back_when_invalid(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        values = {
            "min_centi_percent": data.get("min_centi_percent", DEFAULT_ZOOM_MIN),
            "max_centi_percent": data.get("max_centi_percent", DEFAULT_ZOOM_MAX),
            "step_centi_percent": data.get("step_centi_percent", DEFAULT_ZOOM_STEP),
        }
        valid = all(_is_plain_int(v) and v > 0 for v in values.values())
        if valid and values["min_centi_percent"] >= values["max_centi_percent"]:
            valid = False
        if valid:
            return values
        return {
            "min_centi_percent": DEFAULT_ZOOM_MIN,
            "max_centi_percent": DEFAULT_ZOOM_MAX,
            "step_centi_percent": DEFAULT_ZOOM_STEP,
        }


class AppConfig(BaseModel):
    """Configuración completa con los valores por defecto aprobados en ``design.md``."""

    model_config = ConfigDict(frozen=True)

    # Correo del desarrollador: opcional, nunca una constante en el código.
    developer_email: str = ""

    max_file_size_bytes: int = Field(default=DEFAULT_MAX_FILE_SIZE_BYTES, gt=0)
    max_pages: int = Field(default=DEFAULT_MAX_PAGES, gt=0)
    max_merge_files: int = Field(default=50, ge=2, le=50)
    max_images: int = Field(default=200, gt=0)
    max_image_bytes: int = Field(default=50 * 1024 * 1024, gt=0)

    text_threshold: int = Field(default=DEFAULT_TEXT_THRESHOLD, ge=0)

    ocr_dpi: Literal[300] = DEFAULT_OCR_DPI
    ocr_languages: Literal["spa+eng"] = DEFAULT_OCR_LANGUAGES
    ocr_check_timeout_s: float = Field(default=DEFAULT_OCR_CHECK_TIMEOUT_S, gt=0)
    ocr_page_timeout_s: float = Field(default=120.0, gt=0)
    terminate_grace_s: float = Field(default=5.0, gt=0)
    tesseract_path: str = ""
    tessdata_dir: str = ""

    page_cache_size: int = DEFAULT_PAGE_CACHE_SIZE
    render_buffer_pages: int = Field(default=2, ge=0)
    thumb_buffer: int = Field(default=5, ge=0)
    zoom: ZoomConfig = Field(default_factory=ZoomConfig)

    max_image_side_px: int = Field(default=DEFAULT_MAX_IMAGE_SIDE_PX, gt=0)
    jpg_quality_default: int = Field(default=85, ge=1, le=100)

    mailto_max_url_length: int = Field(default=DEFAULT_MAILTO_MAX_URL_LENGTH, ge=200)
    subject_max_chars: int = Field(default=150, gt=0)

    max_path_length: int = Field(default=DEFAULT_MAX_PATH_LENGTH, ge=100, le=259)

    delete_retries: int = Field(default=3, ge=0)
    delete_retry_wait_s: float = Field(default=0.5, ge=0)
    orphan_cleanup_budget_s: float = Field(default=2.0, gt=0)
    shutdown_wait_s: float = Field(default=5.0, gt=0)

    @field_validator("page_cache_size", mode="before")
    @classmethod
    def _cache_size_or_default(cls, value: Any) -> Any:
        if _is_plain_int(value) and MIN_PAGE_CACHE_SIZE <= value <= MAX_PAGE_CACHE_SIZE:
            return value
        return DEFAULT_PAGE_CACHE_SIZE

    @field_validator("zoom", mode="before")
    @classmethod
    def _zoom_or_default(cls, value: Any) -> Any:
        if isinstance(value, (ZoomConfig, dict)):
            return value
        return ZoomConfig()

    @field_validator("developer_email", mode="before")
    @classmethod
    def _email_or_empty(cls, value: Any) -> Any:
        if isinstance(value, str) and _EMAIL_PATTERN.match(value.strip()):
            return value.strip()
        return ""
