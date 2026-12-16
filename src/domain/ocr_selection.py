"""Selección de páginas para OCR y opciones de contingencia. Módulo puro."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from enum import StrEnum

from domain.scan_policy import PageClass


class OcrMode(StrEnum):
    AUTO = "AUTO"
    FORCE_OCR = "FORCE_OCR"
    DISABLED = "DISABLED"


class OperationKind(StrEnum):
    MERGE = "MERGE"
    SPLIT = "SPLIT"
    EXTRACT = "EXTRACT"
    DELETE = "DELETE"
    ROTATE = "ROTATE"
    TO_WORD = "TO_WORD"
    TO_MARKDOWN = "TO_MARKDOWN"
    MAKE_SEARCHABLE = "MAKE_SEARCHABLE"
    TO_IMAGES = "TO_IMAGES"
    FROM_IMAGES = "FROM_IMAGES"
    FROM_MARKDOWN = "FROM_MARKDOWN"
    FROM_EPUB = "FROM_EPUB"
    TO_EPUB = "TO_EPUB"
    COMPRESS = "COMPRESS"
    PROTECT = "PROTECT"
    UNLOCK = "UNLOCK"
    NUMBER_PAGES = "NUMBER_PAGES"
    WATERMARK = "WATERMARK"
    INSERT_PAGES = "INSERT_PAGES"


class OcrFallback(StrEnum):
    CONTINUE_WITHOUT_OCR = "CONTINUE_WITHOUT_OCR"
    CANCEL = "CANCEL"


def select_pages_for_ocr(
    mode: OcrMode,
    classes: Mapping[int, PageClass],
    keep_as_image: frozenset[int] = frozenset(),
) -> list[int]:
    """Devuelve los índices que reciben OCR, ordenados y sin duplicados.

    ``classes`` contiene solo las páginas del rango a procesar. AUTO elige las SCANNED,
    FORCE_OCR todas salvo las EMPTY y DISABLED ninguna. Las páginas de ``keep_as_image``
    nunca reciben OCR, sea cual sea el modo: conservan su imagen original.
    """
    if mode is OcrMode.DISABLED:
        return []
    if mode is OcrMode.AUTO:
        chosen = (page for page, kind in classes.items() if kind is PageClass.SCANNED)
    else:
        chosen = (page for page, kind in classes.items() if kind is not PageClass.EMPTY)
    return sorted(page for page in chosen if page not in keep_as_image)


def scanned_pages_in(
    classes: Mapping[int, PageClass], pages: Iterable[int] | None = None
) -> list[int]:
    """Índices SCANNED de ``classes`` que están en ``pages`` (``None`` = todas), ordenados.

    Sirve para ofrecer solo las páginas escaneadas del rango elegido.
    """
    allowed = None if pages is None else frozenset(pages)
    return sorted(
        page
        for page, kind in classes.items()
        if kind is PageClass.SCANNED and (allowed is None or page in allowed)
    )


def offered_ocr_fallbacks(operation: OperationKind) -> frozenset[OcrFallback]:
    """Opciones ante OCR no disponible o fallido.

    "Crear PDF buscable" solo ofrece cancelar; las demás operaciones también ofrecen
    "Continuar sin OCR".
    """
    if operation is OperationKind.MAKE_SEARCHABLE:
        return frozenset({OcrFallback.CANCEL})
    return frozenset({OcrFallback.CONTINUE_WITHOUT_OCR, OcrFallback.CANCEL})
