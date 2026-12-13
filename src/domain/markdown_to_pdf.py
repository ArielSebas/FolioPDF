"""Reglas puras de Markdown a PDF: tamaños de página, márgenes y política de entrada.
No toca archivos ni motores. Aquí se decide qué texto es aceptable y qué referencias a imágenes
pueden considerarse locales; el adaptador de ``infrastructure`` aplica estas reglas al renderizar.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Final
from urllib.parse import unquote

from domain.errors import FileEmptyError, LimitExceededError, NotATextFileError
from domain.file_policy import LIMIT_KIND_SIZE

MAX_MARKDOWN_BYTES: Final = 10 * 1024 * 1024
"""Peso máximo de un ``.md`` de entrada (10 MB: de sobra para texto, protege la memoria)."""

ALLOWED_IMAGE_SUFFIXES: Final = frozenset({".png", ".jpg", ".jpeg", ".webp"})
ALLOWED_IMAGE_FORMATS: Final = frozenset({"PNG", "JPEG", "WEBP"})

_SCHEME: Final = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.\-]*:")
_UTF8_BOM: Final = "\ufeff"


class MarkdownPageSize(StrEnum):
    A4 = "A4"
    LETTER = "LETTER"

    @property
    def width_pt(self) -> int:
        return _PAGE_POINTS[self][0]

    @property
    def height_pt(self) -> int:
        return _PAGE_POINTS[self][1]


class MarkdownMargins(StrEnum):
    NARROW = "NARROW"
    NORMAL = "NORMAL"
    WIDE = "WIDE"

    @property
    def points(self) -> int:
        return _MARGIN_POINTS[self]


_PAGE_POINTS: Final[dict[MarkdownPageSize, tuple[int, int]]] = {
    MarkdownPageSize.A4: (595, 842),
    MarkdownPageSize.LETTER: (612, 792),
}
_MARGIN_POINTS: Final[dict[MarkdownMargins, int]] = {
    MarkdownMargins.NARROW: 36,
    MarkdownMargins.NORMAL: 54,
    MarkdownMargins.WIDE: 72,
}


@dataclass(frozen=True)
class MarkdownToPdfOptions:
    page_size: MarkdownPageSize = MarkdownPageSize.A4
    margins: MarkdownMargins = MarkdownMargins.NORMAL

    @property
    def content_width_pt(self) -> int:
        return self.page_size.width_pt - 2 * self.margins.points

    @property
    def content_height_pt(self) -> int:
        return self.page_size.height_pt - 2 * self.margins.points


def check_markdown_size(
    name: str, size_bytes: int, max_bytes: int = MAX_MARKDOWN_BYTES
) -> None:
    """Rechaza un ``.md`` vacío (``FileEmptyError``) o mayor que ``max_bytes`` (``LimitExceededError``)."""
    if size_bytes < 0:
        raise ValueError(f"size_bytes no puede ser negativo: {size_bytes}")
    if size_bytes == 0:
        raise FileEmptyError(name)
    if size_bytes > max_bytes:
        raise LimitExceededError(name, LIMIT_KIND_SIZE, max_bytes)


def decode_markdown(name: str, data: bytes) -> str:
    """Texto UTF-8 (acepta la marca BOM de Windows) con saltos de línea ``\\n``.
    Rechaza con ``NotATextFileError`` los bytes nulos y la codificación inválida; un texto sin
    nada más que espacios se rechaza como vacío (``FileEmptyError``).
    """
    if b"\x00" in data:
        raise NotATextFileError(name)
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise NotATextFileError(name) from None
    text = text.removeprefix(_UTF8_BOM).replace("\r\n", "\n").replace("\r", "\n")
    if not text.strip():
        raise FileEmptyError(name)
    return text


def local_image_reference(src: str) -> str | None:
    """Ruta relativa y segura de una imagen Markdown, o ``None`` si hay que omitirla.
    Se omiten las URL con esquema (``http:``, ``https:``, ``ftp:``, ``file:``, ``data:``...), las
    que empiezan por ``//``, las rutas UNC o absolutas, las unidades de disco, los bytes nulos y
    cualquier segmento ``..``. El resultado usa ``/`` y no lleva el porcentaje de la URL.
    """
    text = unquote(src).strip()
    if not text or "\x00" in text:
        return None
    if _SCHEME.match(text) or text.startswith(("/", "\\")):
        return None
    segments = [part for part in re.split(r"[\\/]", text) if part not in ("", ".")]
    if not segments or any(part == ".." for part in segments):
        return None
    return "/".join(segments)
