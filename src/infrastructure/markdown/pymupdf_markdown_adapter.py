"""Adaptador de conversión PDF a Markdown sobre PyMuPDF.

Por página se extrae el texto estructurado (``get_text("dict")``: tamaño, negrita, cursiva y
monoespaciada de cada span) y las tablas con bordes (``find_tables``). El texto que cae dentro de
una tabla no se repite fuera de ella. Todas las decisiones de formato (encabezados, listas, énfasis
y tablas GFM) las toma ``domain.markdown``; este módulo solo lee el PDF.

El tamaño del cuerpo se calcula con todo el documento, de modo que un mismo tamaño de letra da el
mismo nivel de encabezado en todas las páginas. En las páginas con texto de OCR no se buscan
tablas ni se inventan encabezados. Los registros no incluyen rutas ni nombres de archivo.
"""
from __future__ import annotations

import logging
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Final

import pymupdf

from application.cancellation import CancellationToken
from application.ports.markdown_converter import markdown_progress_units
from application.progress import ProgressCallback
from domain.errors import FolioError, InputUnreadableError, NotAPdfError, UnexpectedError
from domain.file_policy import InputProblem
from domain.markdown import (
    MarkdownBlock,
    MarkdownLine,
    MarkdownOptions,
    MarkdownSpan,
    MarkdownTable,
    infer_body_font_size,
    join_pages_markdown,
    render_page_markdown,
)
from domain.progress import ProgressUpdate
from infrastructure.pdf.session_passwords import SessionPasswords, open_unlocked

LOGGER = logging.getLogger("foliopdf.markdown")

STAGE_CONVERT: Final = "Convirtiendo a Markdown"
STAGE_SAVE: Final = "Guardando el archivo Markdown"

_FLAG_ITALIC: Final = 2
_FLAG_MONOSPACE: Final = 8
_FLAG_BOLD: Final = 16
_MONO_FONTS: Final = ("mono", "courier", "consolas", "menlo")
_TABLE_MARGIN: Final = 1.0  # puntos de tolerancia al decidir si una línea cae dentro de una tabla
_CHARS_PER_WEIGHT: Final = 10  # un voto de tamaño de letra por cada 10 caracteres

# Cesión cooperativa del GIL (mismo patrón que la compresión): PyMuPDF no lo suelta en sus bucles.
_YIELD_BUDGET_S: Final = 0.012
_YIELD_S: Final = 0.004


class _GilYield:
    """Cede el GIL (``sleep``) cuando el trabajo continuo supera ``_YIELD_BUDGET_S``."""

    def __init__(self) -> None:
        self._last = time.monotonic()

    def tick(self) -> None:
        if time.monotonic() - self._last >= _YIELD_BUDGET_S:
            time.sleep(_YIELD_S)
            self._last = time.monotonic()


class PyMuPdfMarkdownAdapter:
    """Implementa ``MarkdownConverterPort``."""

    def __init__(self, passwords: SessionPasswords | None = None) -> None:
        self._passwords = passwords if passwords is not None else SessionPasswords()

    def convert(
        self,
        source_pdf: Path,
        dest: Path,
        page_indices: Sequence[int],
        options: MarkdownOptions,
        progress: ProgressCallback,
        token: CancellationToken,
        ocr_pages: frozenset[int] = frozenset(),
    ) -> None:
        pages = list(dict.fromkeys(page_indices))
        if not pages:
            raise UnexpectedError
        if not source_pdf.is_file():
            raise InputUnreadableError(source_pdf.name, InputProblem.NOT_FOUND)
        token.raise_if_cancelled()
        try:
            document = self._open(source_pdf)
            try:
                text = self._build(document, pages, options, progress, token, ocr_pages)
            finally:
                document.close()
            token.raise_if_cancelled()
            units = markdown_progress_units(len(pages))
            progress(ProgressUpdate.of(units - 1, units, STAGE_SAVE, 0, 1))
            dest.write_text(text, encoding="utf-8", newline="\n")
            progress(ProgressUpdate.of(units, units, STAGE_SAVE, 1, 1))
        except FolioError:
            raise
        except Exception as error:
            # La traza queda solo en el registro local; al usuario le llega un error controlado.
            LOGGER.exception("Falló la conversión a Markdown (%s)", type(error).__name__)
            raise UnexpectedError from error

    def _open(self, source_pdf: Path) -> pymupdf.Document:
        try:
            document, _encrypted = open_unlocked(source_pdf, self._passwords)
        except FolioError:
            raise
        except Exception:
            raise NotAPdfError(source_pdf.name) from None
        return document

    def _build(
        self,
        document: pymupdf.Document,
        pages: list[int],
        options: MarkdownOptions,
        progress: ProgressCallback,
        token: CancellationToken,
        ocr_pages: frozenset[int],
    ) -> str:
        if min(pages) < 0 or max(pages) >= document.page_count:
            raise UnexpectedError
        units = markdown_progress_units(len(pages))
        gil = _GilYield()
        extracted: list[tuple[int, list[MarkdownBlock]]] = []
        for done, index in enumerate(pages, start=1):
            token.raise_if_cancelled()
            gil.tick()
            blocks = _extract_page(document[index], index in ocr_pages, token, gil)
            extracted.append((index, blocks))
            progress(ProgressUpdate.of(done, units, STAGE_CONVERT, done, len(pages)))
        body = _body_size(extracted, ocr_pages)
        rendered: list[str] = []
        for index, blocks in extracted:
            token.raise_if_cancelled()
            rendered.append(render_page_markdown(blocks, body, is_ocr=index in ocr_pages))
        return join_pages_markdown(rendered, options)


def _body_size(
    extracted: Sequence[tuple[int, Sequence[MarkdownBlock]]], ocr_pages: frozenset[int]
) -> float:
    """Tamaño del texto normal del documento; el texto de OCR solo cuenta si no hay otro."""
    native: list[float] = []
    recognized: list[float] = []
    for index, blocks in extracted:
        target = recognized if index in ocr_pages else native
        for block in blocks:
            for line in block.lines:
                votes = max(1, len(line.text.strip()) // _CHARS_PER_WEIGHT)
                target.extend([line.font_size] * votes)
    return infer_body_font_size(native or recognized)


def _extract_page(
    page: pymupdf.Page, is_ocr: bool, token: CancellationToken, gil: _GilYield
) -> list[MarkdownBlock]:
    tables = [] if is_ocr else _find_tables(page)
    data: Any = page.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT, sort=True)
    blocks: list[MarkdownBlock] = []
    for raw in data.get("blocks", []):
        token.raise_if_cancelled()
        gil.tick()
        if raw.get("type") != 0:
            continue
        lines = [
            line
            for item in raw.get("lines", [])
            if not _inside_any_table(item.get("bbox", (0.0, 0.0, 0.0, 0.0)), tables)
            and (line := _read_line(item)) is not None
        ]
        if lines:
            blocks.append(MarkdownBlock(lines=tuple(lines), y=float(raw["bbox"][1])))
    for bbox, table in tables:  # cada tabla va antes del primer bloque que empieza más abajo
        position = next((i for i, b in enumerate(blocks) if b.y > bbox.y0), len(blocks))
        blocks.insert(position, MarkdownBlock(table=table, y=float(bbox.y0)))
    return blocks


def _read_line(raw: Any) -> MarkdownLine | None:
    spans: list[MarkdownSpan] = []
    for item in raw.get("spans", []):
        text = str(item.get("text", ""))
        if not text:
            continue
        flags = int(item.get("flags", 0))
        font = str(item.get("font", "")).lower()
        spans.append(
            MarkdownSpan(
                text=text,
                font_size=float(item.get("size", 0.0)) or 11.0,
                bold=bool(flags & _FLAG_BOLD) or "bold" in font or "black" in font,
                italic=bool(flags & _FLAG_ITALIC) or "italic" in font or "oblique" in font,
                monospace=bool(flags & _FLAG_MONOSPACE) or any(m in font for m in _MONO_FONTS),
            )
        )
    if not any(span.text.strip() for span in spans):
        return None
    bbox = raw.get("bbox", (0.0, 0.0, 0.0, 0.0))
    return MarkdownLine(spans=tuple(spans), x=float(bbox[0]), y=float(bbox[1]))


def _find_tables(page: pymupdf.Page) -> list[tuple[pymupdf.Rect, MarkdownTable]]:
    """Tablas con estructura real (2 o más filas y columnas); si algo falla, no hay tablas."""
    found: list[tuple[pymupdf.Rect, MarkdownTable]] = []
    try:
        finder = page.find_tables()
        candidates = list(finder.tables)
    except Exception as error:
        LOGGER.info("No se buscaron tablas en una página (%s)", type(error).__name__)
        return found
    for candidate in candidates:
        try:
            rows = tuple(
                tuple("" if cell is None else str(cell) for cell in row)
                for row in candidate.extract()
            )
            bbox = pymupdf.Rect(candidate.bbox)
        except Exception as error:
            LOGGER.info("Se omitió una tabla ilegible (%s)", type(error).__name__)
            continue
        rows = _drop_blank_lines(rows)
        columns = max((len(row) for row in rows), default=0)
        if len(rows) >= 2 and columns >= 2:
            found.append((bbox, MarkdownTable(rows=rows)))
    found.sort(key=lambda item: item[0].y0)
    return found


def _drop_blank_lines(rows: tuple[tuple[str, ...], ...]) -> tuple[tuple[str, ...], ...]:
    """Quita las filas y las columnas sin texto (el detector a veces las crea entre celdas)."""
    kept = [row for row in rows if any(cell.strip() for cell in row)]
    width = max((len(row) for row in kept), default=0)
    padded = [row + ("",) * (width - len(row)) for row in kept]
    used = [c for c in range(width) if any(row[c].strip() for row in padded)]
    return tuple(tuple(row[c] for c in used) for row in padded)


def _inside_any_table(
    bbox: Sequence[float], tables: Sequence[tuple[pymupdf.Rect, MarkdownTable]]
) -> bool:
    """El centro de la línea (``x0, y0, x1, y1``) cae dentro de alguna tabla."""
    center_x = (bbox[0] + bbox[2]) / 2
    center_y = (bbox[1] + bbox[3]) / 2
    return any(
        area.x0 - _TABLE_MARGIN <= center_x <= area.x1 + _TABLE_MARGIN
        and area.y0 - _TABLE_MARGIN <= center_y <= area.y1 + _TABLE_MARGIN
        for area, _table in tables
    )
