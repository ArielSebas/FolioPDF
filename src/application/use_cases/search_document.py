"""Búsqueda de texto e índice de un PDF ya validado: solo lectura, sin escribir archivos."""
from __future__ import annotations

from pathlib import Path

from application.cancellation import CancellationToken
from application.ports.pdf_engine import PdfEnginePort
from application.use_cases.common import controlled_errors
from domain.text_search import (
    MAX_SEARCH_MATCHES,
    SearchResult,
    normalize_query,
)
from domain.toc import TocEntry


class SearchDocument:
    """Abre su propio manejador (se usa desde un hilo secundario) y lo cierra siempre."""

    def __init__(self, engine: PdfEnginePort, max_matches: int = MAX_SEARCH_MATCHES) -> None:
        self._engine = engine
        self._max_matches = max_matches

    def execute(self, path: Path, query: str, token: CancellationToken) -> SearchResult:
        """Una consulta vacía (o solo espacios) devuelve un resultado vacío sin abrir el PDF."""
        normalized = normalize_query(query)
        if not normalized:
            return SearchResult(query="")
        with controlled_errors(), self._engine.open(path) as doc:
            return self._engine.search_text(doc, normalized, token, self._max_matches)


class ReadDocumentToc:
    """Lee el índice / marcadores con un manejador propio."""

    def __init__(self, engine: PdfEnginePort) -> None:
        self._engine = engine

    def execute(self, path: Path) -> tuple[TocEntry, ...]:
        with controlled_errors(), self._engine.open(path) as doc:
            return self._engine.read_toc(doc)
