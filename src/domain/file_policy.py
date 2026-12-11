"""Políticas puras sobre archivos de entrada: firma ``%PDF-`` y límites. Sin E/S."""

from __future__ import annotations

from enum import StrEnum

from domain.config import DEFAULT_MAX_FILE_SIZE_BYTES, DEFAULT_MAX_PAGES
from domain.errors import FileEmptyError, ImageDecodeError, LimitExceededError, NotAPdfError

PDF_SIGNATURE = b"%PDF-"
SIGNATURE_LENGTH = len(PDF_SIGNATURE)

LIMIT_KIND_SIZE = "size"
LIMIT_KIND_PAGES = "pages"

IMAGE_REASON_TOO_LARGE = "la imagen es demasiado grande"
"""Motivo de ``ImageDecodeError`` para una imagen que supera el lado o los píxeles permitidos."""


class InputProblem(StrEnum):
    """Valores de `InputUnreadableError.reason`: cuál de las tres condiciones falla."""

    NOT_FOUND = "NOT_FOUND"
    NOT_A_FILE = "NOT_A_FILE"
    NO_PERMISSION = "NO_PERMISSION"


def check_signature(name: str, size_bytes: int, header: bytes) -> None:
    """Acepta solo si los primeros 5 bytes son ``%PDF-``.

    Un archivo de 0 bytes se rechaza antes como vacío (``FileEmptyError``); cualquier otra
    cabecera sin la firma lanza ``NotAPdfError``.
    """
    if size_bytes < 0:
        raise ValueError(f"size_bytes no puede ser negativo: {size_bytes}")
    if size_bytes == 0:
        raise FileEmptyError(name)
    if header[:SIGNATURE_LENGTH] != PDF_SIGNATURE:
        raise NotAPdfError(name)


def check_limits(
    name: str,
    size_bytes: int,
    page_count: int,
    max_file_size_bytes: int = DEFAULT_MAX_FILE_SIZE_BYTES,
    max_pages: int = DEFAULT_MAX_PAGES,
) -> None:
    """Rechaza si el tamaño supera ``max_file_size_bytes`` o las páginas superan ``max_pages``.

    El valor exacto del límite se acepta. Si se superan ambos, se informa el de tamaño.
    ``LimitExceededError.kind`` es ``"size"`` o ``"pages"`` y ``limit`` el valor del límite.
    """
    if size_bytes < 0 or page_count < 0:
        raise ValueError("size_bytes y page_count no pueden ser negativos")
    if size_bytes > max_file_size_bytes:
        raise LimitExceededError(name, LIMIT_KIND_SIZE, max_file_size_bytes)
    if page_count > max_pages:
        raise LimitExceededError(name, LIMIT_KIND_PAGES, max_pages)


def check_image_limits(
    name: str,
    size_bytes: int,
    width_px: int,
    height_px: int,
    *,
    max_image_bytes: int,
    max_side_px: int,
    max_pixels: int,
) -> None:
    """Rechaza una imagen por peso, lado máximo o píxeles totales; el valor exacto se acepta.

    El peso excedido lanza ``LimitExceededError`` (``kind="size"``); un lado o un total de píxeles
    excedido lanza ``ImageDecodeError`` con ``IMAGE_REASON_TOO_LARGE``, igual que al abrir una
    imagen enorme desde un archivo. Es pura: sirve también para imágenes del portapapeles.
    """
    if size_bytes < 0:
        raise ValueError(f"size_bytes no puede ser negativo: {size_bytes}")
    if min(width_px, height_px, max_image_bytes, max_side_px, max_pixels) <= 0:
        raise ValueError("las dimensiones y los límites deben ser positivos")
    if size_bytes > max_image_bytes:
        raise LimitExceededError(name, LIMIT_KIND_SIZE, max_image_bytes)
    if width_px > max_side_px or height_px > max_side_px or width_px * height_px > max_pixels:
        raise ImageDecodeError(name, IMAGE_REASON_TOO_LARGE)
