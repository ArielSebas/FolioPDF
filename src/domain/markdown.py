"""Reglas puras para convertir texto extraído de un PDF en Markdown (GitHub Flavored).

Sin Qt ni PyMuPDF: el adaptador extrae spans, líneas y tablas y este módulo decide qué es un
encabezado, una lista o una tabla y cómo se escribe cada cosa. Es determinista y se prueba sin
abrir ningún PDF.
"""
from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from typing import Final

from pydantic import BaseModel, ConfigDict

DEFAULT_BODY_SIZE: Final = 11.0
_SIZE_STEP: Final = 0.5
HEADING_1_RATIO: Final = 1.6
HEADING_2_RATIO: Final = 1.3
HEADING_3_RATIO: Final = 1.12
MAX_HEADING_CHARS: Final = 140
_LONG_SENTENCE_CHARS: Final = 40
PAGE_BREAK: Final = "\n\n---\n\n"

_BULLET_SYMBOLS: Final = "•●◦▪▫‣⁃∙○■□\uf0b7\uf0a7\uf0d8\uf076\uf0fc\uf06c\uf06e\uf06f\uf071\uf075\uf0a8\uf0e0\uf0fe"
"""Viñetas que no son texto normal: valen con o sin espacio detrás (Word las separa por posición).
Incluye las de las fuentes Symbol y Wingdings (área de uso privado de Unicode)."""
_BULLET_DASHES: Final = "–—"
"""Rayas: solo son viñeta si hay un espacio detrás (``–5 °C`` o ``—Hola`` no lo son)."""
_BULLET_SYMBOL_RE: Final = re.compile(rf"^(\s*)[{_BULLET_SYMBOLS}]\s*(?=\S)")
_BULLET_DASH_RE: Final = re.compile(rf"^(\s*)[{_BULLET_DASHES}]\s+(?=\S)")
_NUMBER_PAREN_RE: Final = re.compile(r"^(\s*)(\d{1,3})\)\s+(?=\S)")
_LIST_ITEM_RE: Final = re.compile(r"^\s*(?:[-*+]|\d{1,3}\.)\s+\S")
_SPACES_RE: Final = re.compile(r"[ \t\u00a0\u2000-\u200a\u202f\u205f\u3000]+")
_BLANK_RUN_RE: Final = re.compile(r"\n{3,}")
_NEWLINES_RE: Final = re.compile(r"\r\n|\r|\n")


class MarkdownOptions(BaseModel):
    """Opciones de la conversión. ``include_page_breaks`` separa las páginas con ``---``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    include_page_breaks: bool = False


class MarkdownSpan(BaseModel):
    """Fragmento de texto con un mismo estilo."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    text: str
    font_size: float = DEFAULT_BODY_SIZE
    bold: bool = False
    italic: bool = False
    monospace: bool = False


class MarkdownLine(BaseModel):
    """Una línea visual del PDF: sus spans y su posición en la página."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    spans: tuple[MarkdownSpan, ...]
    y: float = 0.0
    x: float = 0.0

    @property
    def text(self) -> str:
        return "".join(span.text for span in self.spans)

    @property
    def font_size(self) -> float:
        """Tamaño dominante de la línea (el del span con más texto)."""
        weights: Counter[float] = Counter()
        for span in self.spans:
            weights[span.font_size] += len(span.text.strip())
        if not weights:
            return DEFAULT_BODY_SIZE
        return max(weights.items(), key=lambda item: (item[1], -item[0]))[0]


class MarkdownTable(BaseModel):
    """Filas de celdas ya extraídas; la primera fila es el encabezado."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    rows: tuple[tuple[str, ...], ...]


class MarkdownBlock(BaseModel):
    """Bloque de la página: líneas de texto o una tabla. ``y`` sirve para ordenarlos."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    lines: tuple[MarkdownLine, ...] = ()
    table: MarkdownTable | None = None
    y: float = 0.0


# -- tamaño del cuerpo y encabezados ------------------------------------------------------------


def infer_body_font_size(sizes: Sequence[float]) -> float:
    """Tamaño del texto normal: la moda de los tamaños redondeados a 0,5 pt (en empate, el menor).

    Sin datos válidos devuelve 11 pt.
    """
    counts: Counter[float] = Counter(
        round(size / _SIZE_STEP) * _SIZE_STEP for size in sizes if size > 0
    )
    if not counts:
        return DEFAULT_BODY_SIZE
    return min(counts.items(), key=lambda item: (-item[1], item[0]))[0]


def heading_level(
    font_size: float, body_size: float, text: str, *, is_ocr: bool = False
) -> int:
    """Nivel de encabezado (1 a 3) o 0 si es texto normal.

    Es conservador: el texto de OCR, las líneas vacías, las muy largas y las frases que terminan
    en punto nunca son encabezados.
    """
    clean = text.strip()
    if is_ocr or not clean or body_size <= 0 or len(clean) > MAX_HEADING_CHARS:
        return 0
    if clean.endswith(".") and len(clean) > _LONG_SENTENCE_CHARS:
        return 0
    ratio = font_size / body_size
    if ratio >= HEADING_1_RATIO:
        return 1
    if ratio >= HEADING_2_RATIO:
        return 2
    if ratio >= HEADING_3_RATIO:
        return 3
    return 0


# -- texto en línea -------------------------------------------------------------------------


def format_span(span: MarkdownSpan) -> str:
    """Texto con su énfasis. Los espacios de los extremos quedan fuera de los marcadores."""
    text = span.text
    core = text.strip()
    if not core:
        return text
    lead = text[: len(text) - len(text.lstrip())]
    trail = text[len(text.rstrip()) :]
    if span.monospace:
        fence = "``" if "`" in core else "`"
        wrapped = f"{fence} {core} {fence}" if "`" in core else f"{fence}{core}{fence}"
    elif span.bold and span.italic:
        wrapped = f"***{core}***"
    elif span.bold:
        wrapped = f"**{core}**"
    elif span.italic:
        wrapped = f"*{core}*"
    else:
        wrapped = core
    return f"{lead}{wrapped}{trail}"


def _same_style(a: MarkdownSpan, b: MarkdownSpan) -> bool:
    return (a.bold, a.italic, a.monospace) == (b.bold, b.italic, b.monospace)


def format_line(line: MarkdownLine) -> str:
    """Línea con énfasis; los spans contiguos del mismo estilo se unen (``**a b**``, no ``**a** **b**``).

    Un fragmento de solo espacios entre dos spans iguales no corta el énfasis.
    """
    merged: list[MarkdownSpan] = []
    for span in line.spans:
        if not span.text:
            continue
        if merged and (_same_style(merged[-1], span) or not span.text.strip()):
            merged[-1] = merged[-1].model_copy(update={"text": merged[-1].text + span.text})
        else:
            merged.append(span)
    return _SPACES_RE.sub(" ", "".join(format_span(span) for span in merged)).strip()


def normalize_list_line(text: str) -> str:
    """Viñetas de PDF (``• ● ◦ ▪ – —``) a ``- `` y ``1)`` a ``1. ``; el resto no cambia."""
    for pattern in (_BULLET_SYMBOL_RE, _BULLET_DASH_RE):
        bullet = pattern.sub(r"\1- ", text, count=1)
        if bullet != text:
            return bullet
    return _NUMBER_PAREN_RE.sub(r"\1\2. ", text, count=1)


# -- tablas ---------------------------------------------------------------------------------


def _cell(value: str) -> str:
    return _NEWLINES_RE.sub(" ", value).replace("|", r"\|").strip()


def format_gfm_table(table: MarkdownTable) -> str:
    """Tabla GFM: columnas parejas, ``|`` escapado y sin saltos de línea dentro de las celdas."""
    if not table.rows:
        return ""
    columns = max((len(row) for row in table.rows), default=0)
    if columns == 0:
        return ""
    rows = [[_cell(value) for value in row] + [""] * (columns - len(row)) for row in table.rows]
    lines = ["| " + " | ".join(rows[0]) + " |", "| " + " | ".join(["---"] * columns) + " |"]
    lines.extend("| " + " | ".join(row) + " |" for row in rows[1:])
    return "\n".join(lines)


# -- página y documento -----------------------------------------------------------------------


def _is_list_item(text: str) -> bool:
    return _LIST_ITEM_RE.match(text) is not None


def _strip_leading_bullet(line: MarkdownLine) -> tuple[bool, MarkdownLine]:
    """Separa la viñeta inicial de la línea (también si va en su propio span, con otro estilo o
    pegada al texto) y devuelve la línea sin ella. Así el énfasis nunca envuelve la viñeta
    (``**●**``) ni queda sin convertir."""
    spans = list(line.spans)
    for index, span in enumerate(spans):
        stripped = span.text.lstrip()
        if not stripped:
            continue  # espacios sueltos antes de la viñeta
        char, rest = stripped[0], stripped[1:]
        has_next = any(other.text.strip() for other in spans[index + 1 :])
        symbol = char in _BULLET_SYMBOLS
        dash = char in _BULLET_DASHES and (rest[:1].isspace() or (not rest and has_next))
        if not (symbol or dash):
            return False, line
        remaining = rest.lstrip()
        if remaining:
            spans[index] = span.model_copy(update={"text": remaining})
        else:
            del spans[index]
        return True, line.model_copy(update={"spans": tuple(spans)})
    return False, line


def _render_lines(
    lines: Sequence[MarkdownLine], body_size: float, is_ocr: bool
) -> list[tuple[str, str]]:
    """Fragmentos ``(tipo, texto)`` de un bloque: ``heading``, ``paragraph`` o ``list``."""
    chunks: list[tuple[str, str]] = []
    paragraph: list[str] = []
    items: list[str] = []
    pending_bullet = False  # viñeta sola en su línea: el texto llega en la siguiente

    def flush_paragraph() -> None:
        if paragraph:
            chunks.append(("paragraph", " ".join(paragraph)))
            paragraph.clear()

    def flush_items() -> None:
        if items:
            chunks.append(("list", "\n".join(items)))
            items.clear()

    for raw_line in lines:
        if not raw_line.text.strip():
            continue
        is_bullet, line = _strip_leading_bullet(raw_line)
        plain = _SPACES_RE.sub(" ", line.text).strip()
        if is_bullet and not plain:
            pending_bullet = True
            continue
        if pending_bullet:
            is_bullet, pending_bullet = True, False
        if is_bullet:
            flush_paragraph()
            items.append(f"- {format_line(line)}")
            continue
        if not plain:
            continue
        level = heading_level(line.font_size, body_size, plain, is_ocr=is_ocr)
        if level:
            flush_paragraph()
            flush_items()
            chunks.append(("heading", f"{'#' * level} {plain}"))
            continue
        text = format_line(line)
        normalized = normalize_list_line(text)
        if normalized != text or _is_list_item(normalized):
            flush_paragraph()
            items.append(normalized.strip())
        elif items:
            items[-1] = f"{items[-1]} {text}"  # continuación de un elemento de lista
        else:
            paragraph.append(text)
    flush_paragraph()
    flush_items()
    return chunks


def render_page_markdown(
    blocks: Sequence[MarkdownBlock], body_size: float, *, is_ocr: bool = False
) -> str:
    """Markdown de una página, con los bloques en el orden recibido (el adaptador ya los ordenó)."""
    chunks: list[tuple[str, str]] = []
    for block in blocks:
        if block.table is not None:
            table = format_gfm_table(block.table)
            if table:
                chunks.append(("table", table))
        chunks.extend(_render_lines(block.lines, body_size, is_ocr))
    parts: list[str] = []
    previous = ""
    for kind, text in chunks:
        if kind == "list" and previous == "list":
            parts[-1] = f"{parts[-1]}\n{text}"
        else:
            parts.append(text)
        previous = kind
    return "\n\n".join(parts)


def join_pages_markdown(pages: Sequence[str], options: MarkdownOptions) -> str:
    """Une las páginas con contenido; termina en un único salto de línea (o vacío sin texto)."""
    contents = [page.strip() for page in pages if page.strip()]
    if not contents:
        return ""
    separator = PAGE_BREAK if options.include_page_breaks else "\n\n"
    text = _BLANK_RUN_RE.sub("\n\n", separator.join(contents))
    return text.rstrip("\n") + "\n"
