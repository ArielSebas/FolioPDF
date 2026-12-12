"""Reglas puras de «Insertar páginas»: dónde se inserta y cuántas páginas tendrá el resultado."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from domain.config import DEFAULT_MAX_PAGES
from domain.errors import (
    InvalidPageInputError,
    InvalidTotalPages,
    LimitExceededError,
    NoPagesSelectedError,
    PageOutOfBounds,
)
from domain.file_policy import LIMIT_KIND_PAGES


class InsertPlacement(StrEnum):
    BEGINNING = "BEGINNING"
    BEFORE_PAGE = "BEFORE_PAGE"
    AFTER_PAGE = "AFTER_PAGE"
    END = "END"


@dataclass(frozen=True)
class InsertPlan:
    insert_at: int
    """Índice base 0 (de ``0`` a ``base_pages``) delante del cual entran las páginas nuevas."""
    base_pages: int
    inserted_pages: int
    expected_pages: int


def resolve_insert_index(
    placement: InsertPlacement, base_pages: int, reference_page: int | None = None
) -> int:
    """Índice base 0 de inserción. ``reference_page`` es la página base 1 de «antes/después de»."""
    if base_pages < 1:
        raise InvalidTotalPages(base_pages)
    if placement is InsertPlacement.BEGINNING:
        return 0
    if placement is InsertPlacement.END:
        return base_pages
    if type(reference_page) is not int:  # ni ``None`` ni ``bool`` ni otros tipos
        raise InvalidPageInputError(base_pages)
    if not 1 <= reference_page <= base_pages:
        raise PageOutOfBounds(reference_page, base_pages)
    return reference_page - 1 if placement is InsertPlacement.BEFORE_PAGE else reference_page


def build_insert_plan(
    placement: InsertPlacement,
    base_pages: int,
    inserted_pages: int,
    *,
    reference_page: int | None = None,
    max_pages: int = DEFAULT_MAX_PAGES,
    target_name: str = "",
) -> InsertPlan:
    if inserted_pages < 1:
        raise NoPagesSelectedError
    insert_at = resolve_insert_index(placement, base_pages, reference_page)
    expected = base_pages + inserted_pages
    if expected > max_pages:
        raise LimitExceededError(target_name, LIMIT_KIND_PAGES, max_pages)
    return InsertPlan(insert_at, base_pages, inserted_pages, expected)


@dataclass(frozen=True)
class MultiInsertPlan:
    """Varias inserciones en una sola operación, todas medidas sobre el PDF base original."""

    base_pages: int
    slot_indices: tuple[int, ...]
    """Por cada entrada, el índice base 0 (de ``0`` a ``base_pages``) de la página original
    delante de la cual entra; ``base_pages`` es el final."""
    inserted_pages: int
    expected_pages: int


def build_multi_insert_plan(
    placements: Sequence[tuple[InsertPlacement, int | None]],
    page_counts: Sequence[int],
    base_pages: int,
    *,
    max_pages: int = DEFAULT_MAX_PAGES,
    target_name: str = "",
) -> MultiInsertPlan:
    """Plan para varias entradas: ``placements[i]`` es (posición, página de referencia base 1) de
    la entrada que aporta ``page_counts[i]`` páginas. Las referencias se resuelven siempre sobre
    la numeración original del PDF base, nunca sobre el resultado parcial."""
    if len(placements) != len(page_counts):
        raise ValueError("placements y page_counts deben tener la misma longitud")
    if base_pages < 1:
        raise InvalidTotalPages(base_pages)
    if not placements or any(count < 1 for count in page_counts):
        raise NoPagesSelectedError
    slots = tuple(
        resolve_insert_index(placement, base_pages, reference)
        for placement, reference in placements
    )
    inserted = sum(page_counts)
    expected = base_pages + inserted
    if expected > max_pages:
        raise LimitExceededError(target_name, LIMIT_KIND_PAGES, max_pages)
    return MultiInsertPlan(base_pages, slots, inserted, expected)
