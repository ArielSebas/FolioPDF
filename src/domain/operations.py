"""Planes de operación sobre documentos. Funciones puras: no tocan archivos ni motores.

Cada plan es un valor inmutable construido por una función ``build_*`` que recibe datos
(texto de rango, conteos de páginas, rotaciones actuales). Los índices son base 0.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType

from domain.errors import (
    CannotDeleteAllPagesError,
    EmptyRange,
    InvalidMergeCountError,
    InvalidTotalPages,
)
from domain.page_range import parse_page_ranges
from domain.rotation import apply_rotation, normalize_angle

MIN_MERGE_FILES = 2
MAX_MERGE_FILES = 50


@dataclass(frozen=True)
class ExtractPlan:
    indices: tuple[int, ...]


@dataclass(frozen=True)
class SplitPlan:
    """Un grupo de índices por cada rango recibido, en el mismo orden."""

    groups: tuple[tuple[int, ...], ...]


@dataclass(frozen=True)
class DeletePlan:
    removed: tuple[int, ...]
    kept: tuple[int, ...]  # nunca vacío


@dataclass(frozen=True)
class RotatePlan:
    """Nueva rotación (0, 90, 180 o 270) solo de las páginas afectadas por la operación."""

    new_rotations: Mapping[int, int]

    def __post_init__(self) -> None:
        object.__setattr__(self, "new_rotations", MappingProxyType(dict(self.new_rotations)))


@dataclass(frozen=True)
class MergePlan[T]:
    """Fuentes en el orden de unión y total de páginas esperado del resultado."""

    sources: tuple[T, ...]
    expected_pages: int


def build_extract_plan(range_text: str, total_pages: int) -> ExtractPlan:
    return ExtractPlan(tuple(parse_page_ranges(range_text, total_pages)))


def build_split_plan(range_texts: Sequence[str], total_pages: int) -> SplitPlan:
    """Un grupo por rango. Sin rangos se rechaza con ``EmptyRange``."""
    if not range_texts:
        raise EmptyRange()
    return SplitPlan(tuple(tuple(parse_page_ranges(text, total_pages)) for text in range_texts))


def build_delete_plan(range_text: str, total_pages: int) -> DeletePlan:
    """Rechaza con ``CannotDeleteAllPagesError`` si no quedaría ninguna página."""
    removed = parse_page_ranges(range_text, total_pages)
    removed_set = set(removed)
    kept = tuple(index for index in range(total_pages) if index not in removed_set)
    if not kept:
        raise CannotDeleteAllPagesError()
    return DeletePlan(tuple(removed), kept)


def build_rotate_plan(
    angle: object, range_text: str | None, current_rotations: Sequence[int]
) -> RotatePlan:
    """Calcula la rotación resultante de las páginas del rango.

    ``range_text=None`` rota todas las páginas; un texto vacío es un rango inválido. Primero
    se valida el ángulo y luego el rango. ``current_rotations[i]`` es la rotación actual de la
    página ``i``. Las páginas fuera del rango no aparecen en el plan.
    """
    normalized = normalize_angle(angle)
    total_pages = len(current_rotations)
    if range_text is None:
        if total_pages < 1:
            raise InvalidTotalPages(total_pages)
        indices: Sequence[int] = range(total_pages)
    else:
        indices = parse_page_ranges(range_text, total_pages)
    return RotatePlan({i: apply_rotation(current_rotations[i], normalized) for i in indices})


def build_merge_plan[T](
    sources: Sequence[T],
    page_counts: Sequence[int],
    max_files: int = MAX_MERGE_FILES,
) -> MergePlan[T]:
    """Valida 2 a ``max_files`` entradas y calcula ``expected_pages`` como suma de páginas."""
    if len(sources) != len(page_counts):
        raise ValueError("sources y page_counts deben tener la misma longitud")
    if not MIN_MERGE_FILES <= len(sources) <= max_files:
        raise InvalidMergeCountError(len(sources), MIN_MERGE_FILES, max_files)
    for count in page_counts:
        if count < 1:
            raise InvalidTotalPages(count)
    return MergePlan(tuple(sources), sum(page_counts))


def move_item[T](items: Sequence[T], from_index: int, to_index: int) -> list[T]:
    """Mueve un elemento para que quede en ``to_index``. Devuelve una permutación nueva."""
    size = len(items)
    if not 0 <= from_index < size:
        raise IndexError(f"from_index fuera de rango: {from_index}")
    if not 0 <= to_index < size:
        raise IndexError(f"to_index fuera de rango: {to_index}")
    result = list(items)
    result.insert(to_index, result.pop(from_index))
    return result

def move_block[T](items: Sequence[T], rows: Sequence[int], insert_before: int) -> list[T]:
    """Mueve juntos los elementos de ``rows`` (en su orden relativo original) para que queden
    donde estaba la posición ``insert_before`` de la lista original (0 a ``len(items)``).
    Devuelve una permutación nueva; ``rows`` vacío la deja igual."""
    size = len(items)
    chosen = sorted(set(rows))
    if any(not 0 <= row < size for row in chosen):
        raise IndexError(f"filas fuera de rango: {chosen}")
    if not 0 <= insert_before <= size:
        raise IndexError(f"insert_before fuera de rango: {insert_before}")
    moved = [items[row] for row in chosen]
    rest = [item for index, item in enumerate(items) if index not in set(chosen)]
    position = insert_before - sum(1 for row in chosen if row < insert_before)
    return rest[:position] + moved + rest[position:]
