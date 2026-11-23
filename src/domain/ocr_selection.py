"""Selección de páginas para OCR y opciones de contingencia. Módulo puro."""

from __future__ import annotations

from collections.abc import Mapping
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
    MAKE_SEARCHABLE = "MAKE_SEARCHABLE"
    TO_IMAGES = "TO_IMAGES"
    FROM_IMAGES = "FROM_IMAGES"


class OcrFallback(StrEnum):
    CONTINUE_WITHOUT_OCR = "CONTINUE_WITHOUT_OCR"
    CANCEL = "CANCEL"


def select_pages_for_ocr(mode: OcrMode, classes: Mapping[int, PageClass]) -> list[int]:
    """Devuelve los índices que reciben OCR, ordenados y sin duplicados.

    ``classes`` contiene solo las páginas del rango a procesar. AUTO elige las SCANNED,
    FORCE_OCR todas salvo las EMPTY y DISABLED ninguna.
    """
    if mode is OcrMode.DISABLED:
        return []
    if mode is OcrMode.AUTO:
        return sorted(page for page, kind in classes.items() if kind is PageClass.SCANNED)
    return sorted(page for page, kind in classes.items() if kind is not PageClass.EMPTY)


def offered_ocr_fallbacks(operation: OperationKind) -> frozenset[OcrFallback]:
    """Opciones ante OCR no disponible o fallido.

    "Crear PDF buscable" solo ofrece cancelar; las demás operaciones también ofrecen
    "Continuar sin OCR".
    """
    if operation is OperationKind.MAKE_SEARCHABLE:
        return frozenset({OcrFallback.CANCEL})
    return frozenset({OcrFallback.CONTINUE_WITHOUT_OCR, OcrFallback.CANCEL})
