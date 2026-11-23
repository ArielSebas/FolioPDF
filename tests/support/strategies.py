"""Estrategias de Hypothesis compartidas por las pruebas de propiedad.

Reexporta las de ``range_strategies`` (que sigue siendo importable) y añade totales de páginas,
rangos humanos válidos e inválidos, rutas de Windows, listas de documentos y mapas página→clase.
"""
from __future__ import annotations

from hypothesis import strategies as st

from domain.config import DEFAULT_MAX_PATH_LENGTH
from domain.scan_policy import PageClass
from tests.support.range_strategies import (
    BLANKS,
    Item,
    compact_text,
    expected_indices,
    items_within,
    totals_and_items,
)

__all__ = [
    "BLANKS",
    "Item",
    "compact_text",
    "document_page_counts",
    "expected_indices",
    "invalid_range_texts",
    "items_within",
    "malicious_windows_paths",
    "page_class_maps",
    "page_totals",
    "totals_and_items",
    "valid_range_texts",
    "valid_windows_paths",
]

MAX_TOTAL_PAGES = 100_000
MIN_MERGE_DOCUMENTS = 2
MAX_MERGE_DOCUMENTS = 50

page_totals = st.integers(min_value=1, max_value=MAX_TOTAL_PAGES)
"""Totales de páginas de un documento."""

document_page_counts = st.lists(
    st.integers(min_value=1, max_value=500),
    min_size=MIN_MERGE_DOCUMENTS,
    max_size=MAX_MERGE_DOCUMENTS,
)
"""Páginas de cada documento de una lista a unir (2 a 50 documentos)."""

page_classes = st.sampled_from(list(PageClass))


@st.composite
def valid_range_texts(draw: st.DrawFn, total: int) -> tuple[str, list[int]]:
    """Texto de rango humano válido para ``total`` (con ruido de espacios) y sus índices base 0."""
    items = draw(items_within(total))
    pieces: list[str] = []
    for start, end in items:
        piece = str(start) if start == end and draw(st.booleans()) else f"{start}-{end}"
        pieces.append(f"{draw(BLANKS)}{piece}{draw(BLANKS)}")
    return ",".join(pieces), expected_indices(items)


@st.composite
def invalid_range_texts(draw: st.DrawFn, total: int) -> str:
    """Texto que ``parse_page_ranges`` debe rechazar para ``total``."""
    kind = draw(st.sampled_from(["empty", "syntax", "inverted", "out_of_bounds", "zero"]))
    if kind == "empty":
        return draw(BLANKS)
    if kind == "syntax":
        junk = draw(st.sampled_from(["a", "1-", "-3", "1--2", "1,,2", "1;2", "1.5", "x-y", ","]))
        return junk
    if kind == "inverted":
        start = draw(st.integers(min_value=2, max_value=total + 5))
        end = draw(st.integers(min_value=1, max_value=start - 1))
        return f"{start}-{end}"
    if kind == "zero":
        return draw(st.sampled_from(["0", "0-1", "0-0"]))
    page = draw(st.integers(min_value=total + 1, max_value=total + 1000))
    return str(page)


_RESERVED = {"CON", "PRN", "AUX", "NUL"} | {f"COM{n}" for n in range(1, 10)} | {
    f"LPT{n}" for n in range(1, 10)
}

_SAFE_NAME_CHARS = st.characters(
    whitelist_categories=("Ll", "Lu", "Nd"), whitelist_characters=" _-.áéíóúñÁÉÍÓÚÑ"
)
_segment: st.SearchStrategy[str] = st.text(_SAFE_NAME_CHARS, min_size=1, max_size=12).filter(
    lambda s: s.strip(" .") == s and s.split(".")[0].upper() not in _RESERVED
)


@st.composite
def valid_windows_paths(draw: st.DrawFn) -> str:
    """Ruta absoluta válida, mucho más corta que el límite de longitud."""
    drive = draw(st.sampled_from("CDEcde"))
    folders = draw(st.lists(_segment, min_size=0, max_size=4))
    name = draw(_segment)
    return "\\".join([f"{drive}:", *folders, f"{name}.pdf"])


_BAD_CHARS = '<>"|?*:\x00\x1f'
_RESERVED_SEGMENTS = ["CON", "NUL", "AUX", "COM1", "lpt9", "con.txt"]


@st.composite
def malicious_windows_paths(draw: st.DrawFn) -> str:
    """Ruta que ``validate_windows_path`` debe rechazar: caracteres, nombres reservados, longitud."""
    kind = draw(st.sampled_from(["char", "reserved", "too_long", "empty"]))
    base = draw(valid_windows_paths())
    if kind == "empty":
        return ""
    if kind == "char":
        bad = draw(st.sampled_from(_BAD_CHARS))
        position = draw(st.integers(min_value=3, max_value=len(base)))
        return base[:position] + bad + base[position:]
    if kind == "reserved":
        return f"C:\\{draw(st.sampled_from(_RESERVED_SEGMENTS))}\\{base[3:]}"
    return "C:\\" + "a" * (DEFAULT_MAX_PATH_LENGTH + 1) + ".pdf"


@st.composite
def page_class_maps(draw: st.DrawFn, max_pages: int = 40) -> dict[int, PageClass]:
    """Mapa índice base 0 → clase para un documento de 1 a ``max_pages`` páginas."""
    total = draw(st.integers(min_value=1, max_value=max_pages))
    return {i: draw(page_classes) for i in range(total)}