"""Consulta de búsqueda y normalización del índice (módulos puros del dominio)."""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from domain.ocr_geometry import BoundingBox
from domain.text_search import MAX_QUERY_CHARS, SearchMatch, SearchResult, normalize_query
from domain.toc import MAX_TOC_ENTRIES, MAX_TOC_TITLE_CHARS, TocEntry, normalize_toc


def test_normalize_query_trims_and_removes_control_characters() -> None:
    assert normalize_query("  hola mundo \t") == "hola mundo"
    assert normalize_query("ho\x00la\n") == "hola"
    assert normalize_query("   ") == ""


def test_normalize_query_caps_the_length() -> None:
    assert len(normalize_query("a" * (MAX_QUERY_CHARS + 50))) == MAX_QUERY_CHARS


def test_search_models_are_immutable_and_reject_negative_pages() -> None:
    rect = BoundingBox(left=1, top=2, right=3, bottom=4)
    match = SearchMatch(page_index=0, rect=rect)
    with pytest.raises(ValidationError):
        match.page_index = 1  # type: ignore[misc]
    with pytest.raises(ValidationError):
        SearchMatch(page_index=-1, rect=rect)
    assert SearchResult(query="x", matches=(match,)).truncated is False


def test_normalize_toc_keeps_valid_entries_with_zero_based_pages() -> None:
    entries = normalize_toc([(1, "Capítulo 1", 1), (2, "Sección 1.1", 3), (1, "Capítulo 2", 5)], 5)
    assert entries == (
        TocEntry(level=1, title="Capítulo 1", page_index=0),
        TocEntry(level=2, title="Sección 1.1", page_index=2),
        TocEntry(level=1, title="Capítulo 2", page_index=4),
    )


def test_normalize_toc_drops_entries_without_a_valid_page_or_title() -> None:
    raw = [
        (1, "Sin destino", -1),
        (1, "Página cero", 0),
        (1, "Más allá del final", 6),
        (1, "   ", 2),
        (1, "Bien", 2),
        ("1", "Nivel como texto", 2),
        (1, None, 2),
    ]
    assert normalize_toc(raw, 5) == (TocEntry(level=1, title="Bien", page_index=1),)


def test_normalize_toc_fixes_level_jumps_and_the_first_level() -> None:
    entries = normalize_toc([(3, "A", 1), (6, "B", 1), (0, "C", 1), (2, "D", 1)], 3)
    assert [entry.level for entry in entries] == [1, 2, 1, 2]


def test_normalize_toc_cleans_titles_and_caps_their_length() -> None:
    entries = normalize_toc([(1, "  Dos\n  líneas\x00 ", 1), (1, "x" * 500, 1)], 1)
    assert entries[0].title == "Dos líneas"
    assert len(entries[1].title) == MAX_TOC_TITLE_CHARS


def test_normalize_toc_caps_the_number_of_entries() -> None:
    raw = [(1, f"T{n}", 1) for n in range(MAX_TOC_ENTRIES + 10)]
    assert len(normalize_toc(raw, 1)) == MAX_TOC_ENTRIES


def test_normalize_toc_of_nothing_is_empty() -> None:
    assert normalize_toc([], 3) == ()
