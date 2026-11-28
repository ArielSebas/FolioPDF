"""Casos de uso de búsqueda e índice: normalizan la consulta y siempre cierran el manejador."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from application.cancellation import CancellationToken, ThreadingCancellationToken
from application.use_cases.search_document import ReadDocumentToc, SearchDocument
from domain.errors import FolioError, UnexpectedError
from domain.text_search import SearchResult
from domain.toc import TocEntry


class _Handle:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True

    def __enter__(self) -> _Handle:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


class _Engine:
    def __init__(self, fail: bool = False) -> None:
        self.handles: list[_Handle] = []
        self.queries: list[tuple[str, int]] = []
        self.fail = fail

    def open(self, path: Path) -> _Handle:
        handle = _Handle()
        self.handles.append(handle)
        return handle

    def search_text(
        self, doc: object, query: str, token: CancellationToken, max_matches: int
    ) -> SearchResult:
        if self.fail:
            raise RuntimeError("fallo interno")
        self.queries.append((query, max_matches))
        return SearchResult(query=query)

    def read_toc(self, doc: object) -> tuple[TocEntry, ...]:
        if self.fail:
            raise RuntimeError("fallo interno")
        return (TocEntry(level=1, title="Uno", page_index=0),)


def test_search_normalizes_the_query_and_closes_the_handle() -> None:
    engine = _Engine()
    use_case = SearchDocument(engine, max_matches=7)  # type: ignore[arg-type]
    result = use_case.execute(Path("a.pdf"), "  hola\x00 ", ThreadingCancellationToken())
    assert result.query == "hola"
    assert engine.queries == [("hola", 7)]
    assert all(handle.closed for handle in engine.handles)


def test_blank_query_does_not_open_the_document() -> None:
    engine = _Engine()
    result = SearchDocument(engine).execute(Path("a.pdf"), "   ", ThreadingCancellationToken())  # type: ignore[arg-type]
    assert result.matches == () and result.query == ""
    assert engine.handles == []


def test_engine_failures_become_domain_errors_and_the_handle_is_closed() -> None:
    engine: Any = _Engine(fail=True)
    with pytest.raises(FolioError) as caught:
        SearchDocument(engine).execute(Path("a.pdf"), "x", ThreadingCancellationToken())
    assert isinstance(caught.value, UnexpectedError)
    with pytest.raises(UnexpectedError):
        ReadDocumentToc(engine).execute(Path("a.pdf"))
    assert all(handle.closed for handle in engine.handles)


def test_read_toc_returns_the_engine_entries() -> None:
    engine = _Engine()
    entries = ReadDocumentToc(engine).execute(Path("a.pdf"))  # type: ignore[arg-type]
    assert [entry.title for entry in entries] == ["Uno"]
    assert engine.handles[0].closed
