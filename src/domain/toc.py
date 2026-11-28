"""Índice / marcadores de un PDF: modelo inmutable y normalización segura. Módulo puro."""
from __future__ import annotations

from collections.abc import Iterable

from pydantic import BaseModel, ConfigDict, Field

MAX_TOC_ENTRIES = 5000
"""Tope de entradas que se conservan (defensa ante índices enormes o corruptos)."""
MAX_TOC_TITLE_CHARS = 200
MAX_TOC_LEVEL = 20


class TocEntry(BaseModel):
    """Una entrada del índice. ``level`` empieza en 1; ``page_index`` es base 0."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    level: int = Field(ge=1, le=MAX_TOC_LEVEL)
    title: str = Field(min_length=1, max_length=MAX_TOC_TITLE_CHARS)
    page_index: int = Field(ge=0)


def _clean_title(raw: object) -> str:
    text = raw if isinstance(raw, str) else ""
    printable = "".join(char if char.isprintable() else " " for char in text)
    return " ".join(printable.split())[:MAX_TOC_TITLE_CHARS]


def normalize_toc(
    raw_entries: Iterable[tuple[object, object, object]], page_count: int
) -> tuple[TocEntry, ...]:
    """Convierte ``(nivel, título, página base 1)`` en entradas válidas.

    Descarta las entradas sin título o sin página destino válida (``<= 0`` o más allá del
    documento) y las que no tengan tipos correctos. El primer nivel pasa a 1 y ningún nivel
    salta más de uno respecto del anterior, para que la jerarquía sea siempre coherente.
    """
    entries: list[TocEntry] = []
    previous_level = 0
    for raw_level, raw_title, raw_page in raw_entries:
        if len(entries) >= MAX_TOC_ENTRIES:
            break
        if not (isinstance(raw_level, int) and isinstance(raw_page, int)):
            continue
        title = _clean_title(raw_title)
        if not title or not 1 <= raw_page <= page_count:
            continue
        level = min(max(raw_level, 1), previous_level + 1, MAX_TOC_LEVEL)
        entries.append(TocEntry(level=level, title=title, page_index=raw_page - 1))
        previous_level = level
    return tuple(entries)
