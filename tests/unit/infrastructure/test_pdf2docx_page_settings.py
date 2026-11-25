"""Ajustes por página de ``Pdf2DocxAdapter``: ``parse_stream_table=False`` solo en páginas OCR.

La correspondencia de índices se comprueba con un PDF real de 6 páginas, observando con qué
ajustes llama ``pdf2docx`` a ``Page.parse`` en cada página, tanto con el documento completo como
con un rango parcial (los índices son del PDF, no posiciones dentro del rango).
"""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from application.cancellation import ThreadingCancellationToken
from domain.progress import ProgressUpdate
from infrastructure.docx.pdf2docx_adapter import OCR_PAGE_OVERRIDES, Pdf2DocxAdapter, page_settings
from tests.support import pdf_factory as factory

BASE: dict[str, Any] = {"parse_stream_table": True, "parse_lattice_table": True, "debug": False}


def test_native_pages_keep_every_setting() -> None:
    assert page_settings(BASE, 3, frozenset({1, 2})) == BASE


def test_ocr_pages_disable_only_the_stream_table_detection() -> None:
    result = page_settings(BASE, 2, frozenset({1, 2}))
    assert result["parse_stream_table"] is False
    assert {k: v for k, v in result.items() if k != "parse_stream_table"} == {
        k: v for k, v in BASE.items() if k != "parse_stream_table"
    }
    assert result["parse_lattice_table"] is True  # las tablas con bordes se siguen detectando


def test_page_settings_does_not_mutate_its_input() -> None:
    original = dict(BASE)
    page_settings(BASE, 0, frozenset({0}))
    assert BASE == original
    assert OCR_PAGE_OVERRIDES == {"parse_stream_table": False}


@pytest.fixture
def parse_spy(monkeypatch: pytest.MonkeyPatch) -> dict[int, bool]:
    """Índice de página (base 0) -> valor de ``parse_stream_table`` con el que se analizó."""
    # Importación tardía: el adaptador ya silenció el aviso del alias antiguo ``fitz``.
    from pdf2docx.page.Page import Page

    seen: dict[int, bool] = {}
    original: Callable[..., Any] = Page.parse

    def spy(self: Page, **settings: Any) -> Any:
        seen[self.id] = settings["parse_stream_table"]
        return original(self, **settings)

    monkeypatch.setattr(Page, "parse", spy)
    return seen


def _convert(tmp_path: Path, indices: list[int], ocr_pages: frozenset[int]) -> None:
    pdf = factory.make_text_pdf(tmp_path / "seis.pdf", pages=6)
    Pdf2DocxAdapter().convert(
        pdf,
        tmp_path / "salida.docx",
        indices,
        lambda update: None,
        ThreadingCancellationToken(),
        ocr_pages,
    )


def test_full_document_applies_the_setting_to_exactly_the_ocr_pages(
    tmp_path: Path, parse_spy: dict[int, bool]
) -> None:
    _convert(tmp_path, list(range(6)), frozenset({1, 4}))
    assert parse_spy == {0: True, 1: False, 2: True, 3: True, 4: False, 5: True}


def test_partial_range_uses_pdf_indices_not_range_positions(
    tmp_path: Path, parse_spy: dict[int, bool]
) -> None:
    # Rango "3-5" del usuario: índices 2, 3 y 4. La página OCR es la 4 (tercera del rango).
    _convert(tmp_path, [2, 3, 4], frozenset({4}))
    assert parse_spy == {2: True, 3: True, 4: False}


def test_ocr_pages_outside_the_range_are_ignored(tmp_path: Path, parse_spy: dict[int, bool]) -> None:
    _convert(tmp_path, [2, 3], frozenset({0, 5}))
    assert parse_spy == {2: True, 3: True}


def test_without_ocr_pages_every_page_keeps_stream_tables(
    tmp_path: Path, parse_spy: dict[int, bool]
) -> None:
    _convert(tmp_path, [0, 1, 2], frozenset())
    assert parse_spy == {0: True, 1: True, 2: True}


def test_progress_updates_stay_within_the_declared_total(tmp_path: Path) -> None:
    pdf = factory.make_text_pdf(tmp_path / "tres.pdf", pages=3)
    updates: list[ProgressUpdate] = []
    Pdf2DocxAdapter().convert(
        pdf, tmp_path / "s.docx", [0, 1, 2], updates.append, ThreadingCancellationToken()
    )
    assert all(u.done_units <= u.total_units for u in updates)
    assert updates[-1].done_units == updates[-1].total_units
