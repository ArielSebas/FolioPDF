"""Adaptador de PDF a EPUB 3: Markdown del PDF -> capítulos XHTML -> archivo ZIP.

El texto del PDF no se vuelve a extraer aquí: se reutiliza ``MarkdownConverterPort`` (encabezados,
listas, tablas y OCR ya resueltos) y su Markdown se lleva a un archivo temporal. De ahí:

- ``split_markdown_into_chapters`` lo divide en capítulos;
- cada capítulo se convierte a XHTML con ``markdown-it-py`` y el HTML crudo desactivado
  (``html=False``): ``<script>`` o ``<img>`` escritos en el PDF quedan como texto escapado;
- las imágenes de Markdown se sustituyen por su texto alternativo (el EPUB no lleva imágenes ni
  recursos remotos) y solo se conservan los enlaces web o de correo;
- se empaqueta con ``zipfile`` según el estándar: ``mimetype`` primero y sin comprimir.

Los registros no incluyen rutas ni nombres de archivo.
"""
from __future__ import annotations

import logging
import tempfile
import uuid
import zipfile
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

import pymupdf
from markdown_it import MarkdownIt
from markdown_it.token import Token

from application.cancellation import CancellationToken
from application.ports.epub_converter import epub_progress_units
from application.ports.markdown_converter import MarkdownConverterPort, markdown_progress_units
from application.progress import ProgressCallback
from domain.epub_to_pdf import is_allowed_link_uri
from domain.errors import FolioError, UnexpectedError
from domain.markdown import MarkdownOptions
from domain.pdf_to_epub import (
    CHAPTER_DIR,
    CONTAINER_PATH,
    CONTENT_OPF_PATH,
    CSS_PATH,
    EPUB_CSS,
    EPUB_MIMETYPE,
    NAV_PATH,
    EpubChapter,
    PdfToEpubOptions,
    build_chapter_xhtml,
    build_container_xml,
    build_content_opf,
    build_nav_xhtml,
    sanitize_epub_language,
    sanitize_epub_text,
    split_markdown_into_chapters,
)
from domain.progress import ProgressUpdate
from infrastructure.markdown.pymupdf_markdown_adapter import STAGE_SAVE as MARKDOWN_STAGE_SAVE
from infrastructure.pdf.session_passwords import SessionPasswords, try_unlock

LOGGER = logging.getLogger("foliopdf.pdf_to_epub")

STAGE_CHAPTERS: Final = "Preparando los capítulos"
STAGE_PACKAGE: Final = "Creando el libro EPUB"

_FALLBACK_TITLE: Final = "Documento"
_MARKDOWN_FILE: Final = "libro.md"
_ALT_MAX_CHARS: Final = 200


class PyMuPdfEpubAdapter:
    """Implementa ``EpubConverterPort`` sobre un ``MarkdownConverterPort``."""

    def __init__(
        self,
        markdown_converter: MarkdownConverterPort,
        passwords: SessionPasswords | None = None,
    ) -> None:
        self._markdown = markdown_converter
        self._passwords = passwords if passwords is not None else SessionPasswords()

    def convert(
        self,
        source_pdf: Path,
        dest: Path,
        page_indices: Sequence[int],
        options: PdfToEpubOptions,
        progress: ProgressCallback,
        token: CancellationToken,
        ocr_pages: frozenset[int] = frozenset(),
    ) -> None:
        token.raise_if_cancelled()
        pages = list(dict.fromkeys(page_indices))
        if not pages:
            raise UnexpectedError
        total = epub_progress_units(len(pages))
        markdown_units = markdown_progress_units(len(pages))
        try:
            title, author = self._book_info(source_pdf, options)
            language = sanitize_epub_language(options.language)
            with tempfile.TemporaryDirectory(prefix="foliopdf-epub-") as folder:
                markdown_file = Path(folder) / _MARKDOWN_FILE

                def translate(update: ProgressUpdate) -> None:
                    # Guardar el .md temporal es, para quien mira, preparar los capítulos.
                    stage = STAGE_CHAPTERS if update.stage == MARKDOWN_STAGE_SAVE else update.stage
                    progress(
                        ProgressUpdate.of(
                            min(update.done_units, markdown_units),
                            total,
                            stage,
                            update.step_done,
                            update.step_total,
                        )
                    )

                self._markdown.convert(
                    source_pdf,
                    markdown_file,
                    pages,
                    MarkdownOptions(),
                    translate,
                    token,
                    ocr_pages,
                )
                token.raise_if_cancelled()
                markdown = markdown_file.read_text(encoding="utf-8")
            chapters = split_markdown_into_chapters(
                markdown, default_title=title, split_chapters=options.split_chapters
            )
            bodies = _render_chapters(chapters)
            token.raise_if_cancelled()
            progress(ProgressUpdate.of(markdown_units + 1, total, STAGE_CHAPTERS))
            _write_epub(dest, title, author, language, chapters, bodies)
            progress(ProgressUpdate.of(total, total, STAGE_PACKAGE))
        except FolioError:
            raise
        except Exception as error:
            # La traza queda solo en el registro local; al usuario le llega un error controlado.
            LOGGER.exception("Falló la conversión de PDF a EPUB (%s)", type(error).__name__)
            raise UnexpectedError from error

    def _book_info(self, source_pdf: Path, options: PdfToEpubOptions) -> tuple[str, str | None]:
        """Título y autor: primero lo que pide la persona, luego los metadatos del PDF y, para el
        título, el nombre de respaldo (``fallback_title`` o el nombre del archivo)."""
        pdf_title, pdf_author = self._pdf_metadata(source_pdf)
        fallback = options.fallback_title or source_pdf.stem
        title = sanitize_epub_text(
            options.title, sanitize_epub_text(pdf_title, fallback or _FALLBACK_TITLE)
        )
        author = sanitize_epub_text(options.author, sanitize_epub_text(pdf_author, ""))
        return title, author or None

    def _pdf_metadata(self, source_pdf: Path) -> tuple[str, str]:
        """``(título, autor)`` del PDF; ``("", "")`` si no se pueden leer. Solo lectura."""
        try:
            document = pymupdf.open(str(source_pdf))
        except Exception as error:
            LOGGER.info("No se leyeron los metadatos del PDF (%s)", type(error).__name__)
            return "", ""
        try:
            if not try_unlock(document, self._passwords, source_pdf, None):
                return "", ""
            metadata: Any = document.metadata or {}
            return str(metadata.get("title") or ""), str(metadata.get("author") or "")
        except Exception as error:
            LOGGER.info("No se leyeron los metadatos del PDF (%s)", type(error).__name__)
            return "", ""
        finally:
            document.close()


# --- Markdown a XHTML ---------------------------------------------------------------------------


def _render_chapters(chapters: Sequence[EpubChapter]) -> list[str]:
    parser = MarkdownIt("commonmark", {"html": False, "xhtmlOut": True}).enable("table")
    bodies: list[str] = []
    for chapter in chapters:
        tokens = parser.parse(chapter.markdown)
        _neutralize_inline(tokens)
        bodies.append(parser.renderer.render(tokens, parser.options, {}))
    return bodies


def _neutralize_inline(tokens: list[Token]) -> None:
    """Sin imágenes (texto alternativo) y sin enlaces que no sean web o de correo."""
    for token in tokens:
        if token.type != "inline" or not token.children:
            continue
        open_links: list[bool] = []
        for child in token.children:
            if child.type == "image":
                alt = "".join(
                    part.content
                    for part in child.children or []
                    if part.type in ("text", "code_inline")
                )
                child.type = "text"
                child.tag = ""
                child.attrs = {}
                child.children = None
                child.content = " ".join(alt.split())[:_ALT_MAX_CHARS]
            elif child.type == "link_open":
                allowed = is_allowed_link_uri(child.attrGet("href"))
                open_links.append(allowed)
                child.hidden = not allowed
            elif child.type == "link_close":
                allowed = open_links.pop() if open_links else True
                child.hidden = not allowed


# --- Empaquetado --------------------------------------------------------------------------------


def _write_epub(
    dest: Path,
    title: str,
    author: str | None,
    language: str,
    chapters: Sequence[EpubChapter],
    bodies: Sequence[str],
) -> None:
    identifier = f"urn:uuid:{uuid.uuid4()}"
    modified = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    with zipfile.ZipFile(dest, "w") as archive:
        # El estándar exige ``mimetype`` como primera entrada y sin comprimir.
        archive.writestr(zipfile.ZipInfo("mimetype"), EPUB_MIMETYPE, zipfile.ZIP_STORED)
        _add(archive, CONTAINER_PATH, build_container_xml())
        _add(
            archive,
            CONTENT_OPF_PATH,
            build_content_opf(identifier, title, language, modified, chapters, author),
        )
        _add(archive, NAV_PATH, build_nav_xhtml(title, language, chapters))
        _add(archive, CSS_PATH, EPUB_CSS)
        for chapter, body in zip(chapters, bodies, strict=True):
            _add(
                archive,
                f"{CHAPTER_DIR}/{chapter.filename}",
                build_chapter_xhtml(chapter.title, language, body),
            )


def _add(archive: zipfile.ZipFile, name: str, content: str) -> None:
    info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    archive.writestr(info, content.encode("utf-8"))
