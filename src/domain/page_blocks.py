"""Bloques ordenados de páginas: el plan que la persona puede reordenar antes de guardar.

Un bloque es una secuencia de índices de página (base 0) que formará un PDF. El orden de cada
bloque y el orden de los bloques son exactamente los que se escriben: nunca se ordenan de
forma ascendente ni se exige que sean rangos contiguos. Todas las funciones son puras y
devuelven valores nuevos.

Las posiciones de inserción (``insert_before``) se expresan sobre la lista original, de 0 a
``len(lista)``: «antes del elemento que hoy ocupa esa posición». Así coinciden con la barra de
inserción que se dibuja al arrastrar.
"""
from __future__ import annotations

from collections.abc import Sequence

from domain.errors import EmptyRange, PageOutOfBounds
from domain.operations import ExtractPlan, SplitPlan, move_block

type PageBlocks = tuple[tuple[int, ...], ...]


def validate_page_sequence(pages: Sequence[int], total_pages: int) -> tuple[int, ...]:
    """Devuelve ``pages`` como tupla (mismo orden). Debe tener al menos 1 página y todas
    dentro del documento. ``PageOutOfBounds`` informa el número base 1 de la primera infractora.
    """
    if not pages:
        raise EmptyRange()
    for page in pages:
        if not 0 <= page < total_pages:
            raise PageOutOfBounds(page + 1, total_pages)
    return tuple(pages)


def validate_page_blocks(blocks: Sequence[Sequence[int]], total_pages: int) -> PageBlocks:
    """Al menos 1 bloque, cada bloque con al menos 1 página y todos los índices válidos."""
    if not blocks:
        raise EmptyRange()
    return tuple(validate_page_sequence(block, total_pages) for block in blocks)


def build_extract_plan_from_pages(pages: Sequence[int], total_pages: int) -> ExtractPlan:
    """Plan de «Extraer a 1 PDF» con el orden exacto elegido (sin ordenar ni quitar repetidas)."""
    return ExtractPlan(validate_page_sequence(pages, total_pages))


def build_split_plan_from_blocks(
    blocks: Sequence[Sequence[int]], total_pages: int
) -> SplitPlan:
    """Plan de «Dividir en PDFs» con los bloques y el orden de páginas elegidos."""
    return SplitPlan(validate_page_blocks(blocks, total_pages))


def _check_block(blocks: Sequence[object], block: int) -> None:
    if not 0 <= block < len(blocks):
        raise IndexError(f"bloque fuera de rango: {block}")


def _check_position(block: Sequence[int], position: int) -> None:
    if not 0 <= position < len(block):
        raise IndexError(f"posición fuera de rango: {position}")


def reorder_page_in_block(
    blocks: Sequence[Sequence[int]], block: int, position: int, insert_before: int
) -> PageBlocks:
    """Mueve la página en ``position`` de ``block`` para que quede antes de ``insert_before``."""
    _check_block(blocks, block)
    _check_position(blocks[block], position)
    reordered = tuple(move_block(blocks[block], [position], insert_before))
    return tuple(reordered if index == block else tuple(item) for index, item in enumerate(blocks))


def move_page_between_blocks(
    blocks: Sequence[Sequence[int]],
    source_block: int,
    position: int,
    target_block: int,
    insert_before: int,
) -> PageBlocks:
    """Pasa una página de un bloque a otro. Si el bloque de origen queda vacío, se elimina.

    Con el mismo bloque de origen y destino equivale a ``reorder_page_in_block``.
    """
    _check_block(blocks, source_block)
    _check_block(blocks, target_block)
    _check_position(blocks[source_block], position)
    if source_block == target_block:
        return reorder_page_in_block(blocks, source_block, position, insert_before)
    target = blocks[target_block]
    if not 0 <= insert_before <= len(target):
        raise IndexError(f"insert_before fuera de rango: {insert_before}")
    page = blocks[source_block][position]
    result: list[tuple[int, ...]] = []
    for index, block in enumerate(blocks):
        if index == source_block:
            remaining = tuple(item for place, item in enumerate(block) if place != position)
            if remaining:
                result.append(remaining)
        elif index == target_block:
            result.append((*block[:insert_before], page, *block[insert_before:]))
        else:
            result.append(tuple(block))
    return tuple(result)


def reorder_blocks(
    blocks: Sequence[Sequence[int]], block: int, insert_before: int
) -> PageBlocks:
    """Mueve el bloque completo ``block`` para que quede antes de ``insert_before``."""
    _check_block(blocks, block)
    normalized = tuple(tuple(item) for item in blocks)
    return tuple(move_block(normalized, [block], insert_before))
