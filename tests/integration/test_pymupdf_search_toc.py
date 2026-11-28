"""Búsqueda de texto y lectura del índice con PyMuPDF real."""
from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from application.cancellation import ThreadingCancellationToken
from domain.errors import OperationCancelledError
from domain.text_search import SearchMatch
from domain.toc import TocEntry
from infrastructure.pdf.pymupdf_adapter import PyMuPdfAdapter
from tests.support.pdf_factory import PAGE_H, PAGE_W, make_empty_pdf, make_rotated_pdf, make_text_pdf


def _pdf_with_words(path: Path, pages: list[str]) -> Path:
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page(width=PAGE_W, height=PAGE_H)
        page.insert_text((72, 100), text, fontsize=18)
    doc.save(str(path))
    doc.close()
    return path


def _dark_pixels(adapter: PyMuPdfAdapter, handle: object, match: SearchMatch) -> int:
    """Píxeles oscuros de la página renderizada a 100 % dentro del rectángulo de la coincidencia."""
    rendered = adapter.render_page(handle, match.page_index, 10_000)  # type: ignore[arg-type]
    rect = match.rect
    dark = 0
    for y in range(max(0, int(rect.top)), min(rendered.height_px, int(rect.bottom) + 1)):
        for x in range(max(0, int(rect.left)), min(rendered.width_px, int(rect.right) + 1)):
            offset = (y * rendered.width_px + x) * 3
            if rendered.pixels[offset] < 100:
                dark += 1
    return dark


def test_search_finds_matches_on_several_pages_ignoring_case(tmp_path: Path) -> None:
    path = _pdf_with_words(tmp_path / "a.pdf", ["Hola mundo hola", "nada aquí", "HOLA otra vez"])
    adapter = PyMuPdfAdapter()
    with adapter.open(path) as doc:
        result = adapter.search_text(doc, "hola", ThreadingCancellationToken())
    assert [m.page_index for m in result.matches] == [0, 0, 2]
    assert not result.truncated
    for match in result.matches:
        rect = match.rect
        assert 0 <= rect.left < rect.right <= PAGE_W
        assert 0 <= rect.top < rect.bottom <= PAGE_H


def test_search_without_results_or_with_empty_query_returns_nothing(tmp_path: Path) -> None:
    path = make_text_pdf(tmp_path / "t.pdf", pages=2)
    adapter = PyMuPdfAdapter()
    with adapter.open(path) as doc:
        assert adapter.search_text(doc, "zzzzqqq", ThreadingCancellationToken()).matches == ()
        assert adapter.search_text(doc, "", ThreadingCancellationToken()).matches == ()
    blank = make_empty_pdf(tmp_path / "b.pdf")
    with adapter.open(blank) as doc:
        assert adapter.search_text(doc, "pagina", ThreadingCancellationToken()).matches == ()


def test_search_stops_at_the_limit_and_marks_truncated(tmp_path: Path) -> None:
    path = _pdf_with_words(tmp_path / "m.pdf", ["x x x x", "x x x x"])
    adapter = PyMuPdfAdapter()
    with adapter.open(path) as doc:
        capped = adapter.search_text(doc, "x", ThreadingCancellationToken(), max_matches=5)
        exact = adapter.search_text(doc, "x", ThreadingCancellationToken(), max_matches=8)
    assert len(capped.matches) == 5 and capped.truncated
    assert len(exact.matches) == 8 and not exact.truncated


def test_search_honors_cancellation(tmp_path: Path) -> None:
    path = make_text_pdf(tmp_path / "c.pdf", pages=3)
    adapter = PyMuPdfAdapter()
    token = ThreadingCancellationToken()
    token.cancel()
    with adapter.open(path) as doc, pytest.raises(OperationCancelledError):
        adapter.search_text(doc, "PAGINA", token)


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_search_rectangles_follow_the_displayed_rotated_page(tmp_path: Path, rotation: int) -> None:
    path = make_rotated_pdf(tmp_path / "r.pdf", (rotation,))
    adapter = PyMuPdfAdapter()
    with adapter.open(path) as doc:
        width, height = adapter.page_size_pt(doc, 0)
        result = adapter.search_text(doc, "PAGINA-01", ThreadingCancellationToken())
        assert len(result.matches) == 1
        rect = result.matches[0].rect
        assert 0 <= rect.left < rect.right <= width
        assert 0 <= rect.top < rect.bottom <= height
        # La palabra sale en horizontal sobre la página sin girar y en vertical con 90°/270°.
        wide = (rect.right - rect.left) > (rect.bottom - rect.top)
        assert wide == (rotation in (0, 180))
        # Y el rectángulo cae sobre tinta de la página realmente dibujada.
        assert _dark_pixels(adapter, doc, result.matches[0]) > 20


def test_read_toc_returns_zero_based_entries(tmp_path: Path) -> None:
    path = make_text_pdf(tmp_path / "toc.pdf", pages=4)
    doc = pymupdf.open(str(path))
    doc.set_toc([[1, "Introducción", 1], [2, "Contexto", 2], [1, "Final", 4]])
    saved = tmp_path / "con_indice.pdf"
    doc.save(str(saved))
    doc.close()
    adapter = PyMuPdfAdapter()
    with adapter.open(saved) as handle:
        entries = adapter.read_toc(handle)
    assert entries == (
        TocEntry(level=1, title="Introducción", page_index=0),
        TocEntry(level=2, title="Contexto", page_index=1),
        TocEntry(level=1, title="Final", page_index=3),
    )


def test_read_toc_without_bookmarks_is_empty(tmp_path: Path) -> None:
    path = make_text_pdf(tmp_path / "plain.pdf", pages=2)
    adapter = PyMuPdfAdapter()
    with adapter.open(path) as handle:
        assert adapter.read_toc(handle) == ()


def test_read_toc_skips_entries_without_a_destination_page(tmp_path: Path) -> None:
    path = make_text_pdf(tmp_path / "x.pdf", pages=2)
    doc = pymupdf.open(str(path))
    doc.set_toc([[1, "Con página", 2], [1, "Sin destino", -1]])
    saved = tmp_path / "parcial.pdf"
    doc.save(str(saved))
    doc.close()
    adapter = PyMuPdfAdapter()
    with adapter.open(saved) as handle:
        assert adapter.read_toc(handle) == (TocEntry(level=1, title="Con página", page_index=1),)
