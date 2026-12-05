"""Configuración de la aplicación como modelos Pydantic v2 puros.

La lectura de archivos JSON vive en ``infrastructure``; aquí solo hay valores por defecto y
validadores. El zoom se expresa en centésimas de porcentaje (100 % == 10_000).
"""

from __future__ import annotations

import ntpath
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from domain.theme import (
    ACCENT_MODES,
    ACCENT_PRESETS,
    DEFAULT_ACCENT_HEX,
    DEFAULT_ACCENT_PRESET,
    THEME_MODES,
    AccentMode,
    ThemeMode,
    normalize_hex,
)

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
DEFAULT_MAX_IMAGE_PIXELS = 100_000_000  # imagen de entrada; Pillow solo avisa hasta ~179 millones
DEFAULT_MAX_RENDER_PIXELS = 150_000_000  # página renderizada (una A0 a 300 DPI son ~139 millones)
# Cotas superiores de los límites configurables: un ``config.json`` manipulado o con un error de
# tecleo no puede desactivar en la práctica las defensas contra archivos hostiles.
MAX_FILE_SIZE_CEILING = 4 * 1024**3
MAX_PAGES_CEILING = 20_000
MAX_IMAGES_CEILING = 2_000
MAX_IMAGE_BYTES_CEILING = 1024**3
MAX_PIXELS_CEILING = 500_000_000
MAX_IMAGE_SIDE_CEILING = 30_000
DEFAULT_MAILTO_MAX_URL_LENGTH = 2_000
DEFAULT_OCR_DPI: Literal[300] = 300
DEFAULT_OCR_LANGUAGES: Literal["spa+eng"] = "spa+eng"
# La primera ejecución de ``tesseract --version`` tras arrancar Windows puede tardar varios
# segundos mientras Windows Defender analiza el binario (medido: > 2 s en frío, ~1 s en caliente).
DEFAULT_OCR_CHECK_TIMEOUT_S = 10.0

_EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
TESSERACT_EXE_NAME = "tesseract.exe"



def is_network_path(raw: str) -> bool:
    r"""Ruta UNC o de dispositivo: ``\\servidor\recurso``, ``//servidor`` o ``\\?\``."""
    return raw.strip().startswith(("\\\\", "//"))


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


class AppearanceConfig(BaseModel):
    """Preferencias de apariencia. Cada subcampo inválido vuelve a su valor por defecto sin
    afectar a los demás (ni al resto de ``AppConfig``)."""

    model_config = ConfigDict(frozen=True)

    theme_mode: ThemeMode = "system"
    accent_mode: AccentMode = "default"
    accent_preset: str = DEFAULT_ACCENT_PRESET
    accent_custom: str = DEFAULT_ACCENT_HEX

    @model_validator(mode="before")
    @classmethod
    def _fall_back_per_field(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return {}
        theme_mode = data.get("theme_mode")
        accent_mode = data.get("accent_mode")
        preset = data.get("accent_preset")
        custom = normalize_hex(data.get("accent_custom"))
        return {
            "theme_mode": theme_mode if isinstance(theme_mode, str) and theme_mode in THEME_MODES else "system",
            "accent_mode": (
                accent_mode if isinstance(accent_mode, str) and accent_mode in ACCENT_MODES else "default"
            ),
            "accent_preset": preset if isinstance(preset, str) and preset in ACCENT_PRESETS else DEFAULT_ACCENT_PRESET,
            "accent_custom": custom if custom is not None else DEFAULT_ACCENT_HEX,
        }


class AppConfig(BaseModel):
    """Configuración completa con los valores por defecto aprobados en ``design.md``."""

    model_config = ConfigDict(frozen=True)

    # Correo del desarrollador: opcional, nunca una constante en el código.
    developer_email: str = ""

    max_file_size_bytes: int = Field(default=DEFAULT_MAX_FILE_SIZE_BYTES, gt=0, le=MAX_FILE_SIZE_CEILING)
    max_pages: int = Field(default=DEFAULT_MAX_PAGES, gt=0, le=MAX_PAGES_CEILING)
    max_merge_files: int = Field(default=50, ge=2, le=50)
    max_images: int = Field(default=200, gt=0, le=MAX_IMAGES_CEILING)
    max_image_bytes: int = Field(default=50 * 1024 * 1024, gt=0, le=MAX_IMAGE_BYTES_CEILING)
    max_image_pixels: int = Field(default=DEFAULT_MAX_IMAGE_PIXELS, ge=1_000_000, le=MAX_PIXELS_CEILING)
    max_render_pixels: int = Field(default=DEFAULT_MAX_RENDER_PIXELS, ge=1_000_000, le=MAX_PIXELS_CEILING)

    text_threshold: int = Field(default=DEFAULT_TEXT_THRESHOLD, ge=0, le=100_000)

    ocr_dpi: Literal[300] = DEFAULT_OCR_DPI
    ocr_languages: Literal["spa+eng"] = DEFAULT_OCR_LANGUAGES
    ocr_check_timeout_s: float = Field(default=DEFAULT_OCR_CHECK_TIMEOUT_S, gt=0, le=300)
    ocr_page_timeout_s: float = Field(default=120.0, gt=0, le=3_600)
    terminate_grace_s: float = Field(default=5.0, gt=0, le=60)
    tesseract_path: str = ""
    tessdata_dir: str = ""

    page_cache_size: int = DEFAULT_PAGE_CACHE_SIZE
    render_buffer_pages: int = Field(default=2, ge=0, le=20)
    thumb_buffer: int = Field(default=5, ge=0, le=50)
    zoom: ZoomConfig = Field(default_factory=ZoomConfig)
    appearance: AppearanceConfig = Field(default_factory=AppearanceConfig)

    max_image_side_px: int = Field(default=DEFAULT_MAX_IMAGE_SIDE_PX, gt=0, le=MAX_IMAGE_SIDE_CEILING)
    jpg_quality_default: int = Field(default=85, ge=1, le=100)

    mailto_max_url_length: int = Field(default=DEFAULT_MAILTO_MAX_URL_LENGTH, ge=200, le=8_000)
    subject_max_chars: int = Field(default=150, gt=0, le=500)

    max_path_length: int = Field(default=DEFAULT_MAX_PATH_LENGTH, ge=100, le=259)

    delete_retries: int = Field(default=3, ge=0, le=20)
    delete_retry_wait_s: float = Field(default=0.5, ge=0, le=10)
    orphan_cleanup_budget_s: float = Field(default=2.0, gt=0, le=60)
    shutdown_wait_s: float = Field(default=5.0, gt=0, le=60)

    @field_validator("tesseract_path", mode="after")
    @classmethod
    def _local_tesseract_executable(cls, value: str) -> str:
        """Solo un ``tesseract.exe`` de este equipo: ni rutas de red ni otros programas."""
        text = value.strip()
        if not text:
            return ""
        if is_network_path(text) or ntpath.basename(text).lower() != TESSERACT_EXE_NAME:
            raise ValueError("tesseract_path debe ser un tesseract.exe local")
        return value

    @field_validator("tessdata_dir", mode="after")
    @classmethod
    def _local_tessdata_folder(cls, value: str) -> str:
        if is_network_path(value):
            raise ValueError("tessdata_dir no puede ser una ruta de red")
        return value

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

    @field_validator("appearance", mode="before")
    @classmethod
    def _appearance_or_default(cls, value: Any) -> Any:
        if isinstance(value, (AppearanceConfig, dict)):
            return value
        return AppearanceConfig()

    @field_validator("developer_email", mode="before")
    @classmethod
    def _email_or_empty(cls, value: Any) -> Any:
        if isinstance(value, str) and _EMAIL_PATTERN.match(value.strip()):
            return value.strip()
        return ""
