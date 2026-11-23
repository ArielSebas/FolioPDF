"""Políticas puras sobre archivos de entrada: firma ``%PDF-`` y límites. Sin E/S."""

from __future__ import annotations

from enum import StrEnum

from domain.config import DEFAULT_MAX_FILE_SIZE_BYTES, DEFAULT_MAX_PAGES
from domain.errors import FileEmptyError, LimitExceededError, NotAPdfError

PDF_SIGNATURE = b"%PDF-"
SIGNATURE_LENGTH = len(PDF_SIGNATURE)

LIMIT_KIND_SIZE = "size"
LIMIT_KIND_PAGES = "pages"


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
