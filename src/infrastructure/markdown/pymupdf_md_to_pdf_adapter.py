"""Adaptador de Markdown a PDF sobre ``markdown-it-py`` y ``pymupdf.Story``.

Todo ocurre sin red y sin acceso libre al disco:

- El HTML crudo está desactivado (``html=False``): ``<script>``, ``<img>``, ``<style>`` y similares
  se escriben como texto literal.
- Antes de renderizar se recorren los tokens. Cada imagen remota (``http:``, ``https:``, ``ftp:``,
  ``//``, ``file:``, ``data:``, UNC), con ``..``, fuera de la carpeta del ``.md`` (también por
  enlace simbólico), inexistente, de formato no permitido o que supera los límites se sustituye
  por su texto alternativo y se cuenta como omitida.
- Las imágenes válidas se leen aquí y se entregan a ``Story`` en un ``Archive`` en memoria con
  nombres propios (``img0.png``...), de modo que ``Story`` no abre ninguna ruta del equipo.

Los registros no incluyen rutas ni nombres de archivo.
"""
from __future__ import annotations

import io
import logging
import textwrap
import time
from pathlib import Path
from typing import Final

import pymupdf
from markdown_it import MarkdownIt
from markdown_it.token import Token
from PIL import Image

from application.cancellation import CancellationToken
from application.ports.markdown_to_pdf_converter import MarkdownToPdfOutput
from application.progress import ProgressCallback
from domain.config import AppConfig
from domain.errors import FolioError, LimitExceededError, UnexpectedError
from domain.file_policy import LIMIT_KIND_PAGES, check_image_limits
from domain.markdown_to_pdf import (
    ALLOWED_IMAGE_FORMATS,
    ALLOWED_IMAGE_SUFFIXES,
    MarkdownToPdfOptions,
    check_markdown_size,
    decode_markdown,
    local_image_reference,
)
from domain.progress import ProgressUpdate

LOGGER = logging.getLogger("foliopdf.markdown_to_pdf")

STAGE_READ: Final = "Leyendo el archivo Markdown"
STAGE_PAGES: Final = "Generando páginas"
STAGE_SAVE: Final = "Guardando el PDF"

_TOTAL_UNITS: Final = 100
_READ_DONE_UNITS: Final = 5
_PAGES_UNITS: Final = 90  # reparto asintótico: el total de páginas no se conoce de antemano
_PX_TO_PT: Final = 0.75
_ALT_MAX_CHARS: Final = 120
_MAX_UNIQUE_IMAGES: Final = 200
_FIT_RATIO: Final = 0.9
# Bloques de código (comprobado con MuPDF real): ``Story`` solo parte las líneas de ``pre`` en
# algunos signos y recorta en el borde derecho el trozo que no cabe, aunque se use
# ``white-space: pre-wrap``. Por eso las líneas se ajustan aquí, a un número de columnas que cabe.
# ``pre`` lleva 1 em (11 pt) de margen por defecto a cada lado más 6 pt de relleno: el texto queda
# 17 pt hacia dentro por ambos lados. La letra es monoespaciada (avance 0,6 em).
_CODE_FONT_PT: Final = 9.5  # debe coincidir con el CSS de ``pre`` y ``pre code``
_MONO_ADVANCE_EM: Final = 0.6
_CODE_INSET_PT: Final = 17
_CODE_SAFETY_PT: Final = 1
_CODE_TAB_SPACES: Final = 4
_MAX_EMPTY_PAGES: Final = 2  # páginas seguidas sin contenido colocado antes de darse por atascado

# Cesión cooperativa del GIL (mismo patrón que la compresión y el Markdown).
_YIELD_BUDGET_S: Final = 0.012
_YIELD_S: Final = 0.004

_CSS: Final = """
body { font-family: sans-serif; font-size: 11pt; line-height: 1.35; color: #1f2328; }
h1, h2, h3, h4, h5, h6 { font-family: sans-serif; font-weight: bold; color: #111418; }
h1 { font-size: 22pt; margin-top: 14pt; margin-bottom: 8pt; }
h2 { font-size: 18pt; margin-top: 12pt; margin-bottom: 6pt; }
h3 { font-size: 15pt; margin-top: 10pt; margin-bottom: 5pt; }
h4 { font-size: 13pt; margin-top: 8pt; margin-bottom: 4pt; }
h5 { font-size: 11.5pt; margin-top: 8pt; margin-bottom: 4pt; }
h6 { font-size: 11pt; margin-top: 8pt; margin-bottom: 4pt; color: #57606a; }
p { margin-top: 0pt; margin-bottom: 7pt; }
ul, ol { margin-top: 0pt; margin-bottom: 7pt; }
li { margin-bottom: 2pt; }
a { color: #0b5cad; }
blockquote { margin-left: 4pt; margin-top: 4pt; margin-bottom: 8pt; padding-left: 10pt;
             border-left: 3pt solid #b8c0cc; color: #4a5260; }
code { font-family: monospace; font-size: 10pt; background-color: #eef0f3; }
pre { font-family: monospace; font-size: 9.5pt; background-color: #eef0f3; padding: 6pt;
      margin-top: 4pt; margin-bottom: 9pt; white-space: pre-wrap; }
pre code { font-size: 9.5pt; background-color: #eef0f3; white-space: pre-wrap; }
table { border-collapse: collapse; margin-top: 4pt; margin-bottom: 9pt; }
th, td { border: 0.6pt solid #b8c0cc; padding: 4pt; }
/* Sin fondo en `th`: MuPDF 1.28 `Story` vuelve a pintar el fondo (y su relleno) de las cabeceras
   en todas las páginas siguientes. La cabecera se distingue con negrita y un borde inferior. */
th { font-weight: bold; border-bottom: 1.5pt solid #8c959f; }
hr { border: 0.6pt solid #b8c0cc; }
img { max-width: 100%; }
"""


class _GilYield:
    """Cede el GIL (``sleep``) cuando el trabajo continuo supera ``_YIELD_BUDGET_S``."""

    def __init__(self) -> None:
        self._last = time.monotonic()

    def tick(self) -> None:
        if time.monotonic() - self._last >= _YIELD_BUDGET_S:
            time.sleep(_YIELD_S)
            self._last = time.monotonic()


class _LocalImage:
    def __init__(self, name: str, data: bytes, width_px: int, height_px: int) -> None:
        self.name = name
        self.data = data
        self.width_px = width_px
        self.height_px = height_px


class _ImageResolver:
    """Decide qué imágenes del Markdown se incrustan; el resto se omite sin dar detalles."""

    def __init__(self, base_dir: Path, config: AppConfig) -> None:
        self._base = base_dir
        self._config = config
        self._by_path: dict[Path, _LocalImage | None] = {}
        self.images: list[_LocalImage] = []

    def resolve(self, src: str) -> _LocalImage | None:
        relative = local_image_reference(src)
        if relative is None:
            return None
        try:
            resolved = (self._base / relative).resolve(strict=True)
            if not resolved.is_relative_to(self._base) or not resolved.is_file():
                return None
        except (OSError, ValueError, RuntimeError):
            return None
        if resolved in self._by_path:
            return self._by_path[resolved]
        image = self._load(resolved) if len(self.images) < _MAX_UNIQUE_IMAGES else None
        self._by_path[resolved] = image
        if image is not None:
            self.images.append(image)
        return image

    def _load(self, path: Path) -> _LocalImage | None:
        if path.suffix.lower() not in ALLOWED_IMAGE_SUFFIXES:
            return None
        config = self._config
        try:
            size = path.stat().st_size
            if size > config.max_image_bytes:
                return None
            data = path.read_bytes()
            with Image.open(io.BytesIO(data)) as picture:
                image_format = picture.format
                width, height = picture.size
                if image_format not in ALLOWED_IMAGE_FORMATS:
                    return None
                check_image_limits(
                    path.name,
                    size,
                    width,
                    height,
                    max_image_bytes=config.max_image_bytes,
                    max_side_px=config.max_image_side_px,
                    max_pixels=config.max_image_pixels,
                )
                extension = ".jpg" if image_format == "JPEG" else ".png"
                if image_format == "WEBP":  # MuPDF no lee WebP: se entrega como PNG
                    picture.load()
                    buffer = io.BytesIO()
                    picture.convert("RGBA").save(buffer, "PNG")
                    data = buffer.getvalue()
                else:
                    picture.verify()
        except (FolioError, OSError, ValueError, Image.DecompressionBombError):
            return None
        return _LocalImage(f"img{len(self.images)}{extension}", data, width, height)


class PyMuPdfMarkdownToPdfAdapter:
    """Implementa ``MarkdownToPdfConverter``."""

    def __init__(self, config: AppConfig) -> None:
        self._config = config

    def convert(
        self,
        source_md: Path,
        output_pdf: Path,
        options: MarkdownToPdfOptions,
        token: CancellationToken,
        on_progress: ProgressCallback,
    ) -> MarkdownToPdfOutput:
        token.raise_if_cancelled()
        try:
            on_progress(ProgressUpdate.of(0, _TOTAL_UNITS, STAGE_READ))
            text = self._read(source_md)
            base_dir = source_md.parent.resolve()
            html, images, skipped = self._to_html(text, base_dir, options)
            on_progress(ProgressUpdate.of(_READ_DONE_UNITS, _TOTAL_UNITS, STAGE_PAGES))
            pages = self._paginate(html, images, output_pdf, options, token, on_progress)
            on_progress(ProgressUpdate.of(_TOTAL_UNITS - 1, _TOTAL_UNITS, STAGE_SAVE))
        except FolioError:
            raise
        except Exception as error:
            # La traza queda solo en el registro local; al usuario le llega un error controlado.
            LOGGER.exception("Falló la conversión de Markdown a PDF (%s)", type(error).__name__)
            raise UnexpectedError from error
        return MarkdownToPdfOutput(page_count=pages, skipped_images=skipped)

    # --- Lectura y HTML ------------------------------------------------------------------
    @staticmethod
    def _read(source_md: Path) -> str:
        check_markdown_size(source_md.name, source_md.stat().st_size)
        return decode_markdown(source_md.name, source_md.read_bytes())

    def _to_html(
        self, text: str, base_dir: Path, options: MarkdownToPdfOptions
    ) -> tuple[str, list[_LocalImage], int]:
        parser = MarkdownIt("commonmark", {"html": False}).enable(["table", "strikethrough"])
        tokens = parser.parse(text)
        resolver = _ImageResolver(base_dir, self._config)
        skipped = 0
        columns = _code_columns(options)
        for token in tokens:
            if token.type in ("fence", "code_block"):
                token.content = _wrap_code(token.content, columns)
                continue
            if token.type != "inline" or not token.children:
                continue
            for child in token.children:
                if child.type != "image":
                    continue
                image = resolver.resolve(str(child.attrGet("src") or ""))
                if image is None:
                    skipped += 1
                    _replace_with_alt_text(child)
                else:
                    _fit_image(child, image, options)
        return parser.renderer.render(tokens, parser.options, {}), resolver.images, skipped

    # --- Paginación ----------------------------------------------------------------------
    def _paginate(
        self,
        html: str,
        images: list[_LocalImage],
        output_pdf: Path,
        options: MarkdownToPdfOptions,
        token: CancellationToken,
        on_progress: ProgressCallback,
    ) -> int:
        archive = pymupdf.Archive()
        for image in images:
            archive.add(image.data, image.name)
        story = pymupdf.Story(html=html, user_css=_CSS, em=11, archive=archive)
        width, height = options.page_size.width_pt, options.page_size.height_pt
        margin = options.margins.points
        media = pymupdf.Rect(0, 0, width, height)
        content = pymupdf.Rect(margin, margin, width - margin, height - margin)
        # En memoria: cerrar un escritor a medias (cancelación) dejaría el archivo bloqueado.
        buffer = io.BytesIO()
        writer = pymupdf.DocumentWriter(buffer)
        gil = _GilYield()
        pages = 0
        empty_pages = 0
        more = 1
        while more:
            token.raise_if_cancelled()
            gil.tick()
            if pages >= self._config.max_pages:
                raise LimitExceededError(output_pdf.name, LIMIT_KIND_PAGES, self._config.max_pages)
            device = writer.begin_page(media)
            more, filled = story.place(content)
            story.draw(device)
            writer.end_page()
            pages += 1
            empty_pages = empty_pages + 1 if more and pymupdf.Rect(filled).height < 1 else 0
            if empty_pages >= _MAX_EMPTY_PAGES:
                raise UnexpectedError  # contenido que no cabe en ninguna página
            done = _READ_DONE_UNITS + _PAGES_UNITS * pages // (pages + 1)
            on_progress(ProgressUpdate.of(done, _TOTAL_UNITS, STAGE_PAGES, pages, pages + 1))
        writer.close()
        output_pdf.write_bytes(buffer.getvalue())
        return pages


def _code_columns(options: MarkdownToPdfOptions) -> int:
    """Caracteres de un bloque de código que caben en una línea sin pasar del margen derecho."""
    usable = options.content_width_pt - 2 * _CODE_INSET_PT - _CODE_SAFETY_PT
    return max(10, int(usable / (_CODE_FONT_PT * _MONO_ADVANCE_EM)))


def _wrap_code(code: str, columns: int) -> str:
    """Ajusta cada línea a ``columns``: rompe en espacios y, si no hay, parte el trozo largo."""
    wrapped: list[str] = []
    for line in code.expandtabs(_CODE_TAB_SPACES).split("\n"):
        pieces = textwrap.wrap(
            line,
            width=columns,
            drop_whitespace=False,
            replace_whitespace=False,
            break_long_words=True,
            break_on_hyphens=False,
        )
        wrapped.extend(pieces or [""])
    return "\n".join(wrapped)


def _replace_with_alt_text(image: Token) -> None:
    """Convierte la imagen en texto plano (se escapa al renderizar) sin ruta ni URL."""
    alt = " ".join(image.content.split())[:_ALT_MAX_CHARS]
    image.type = "text"
    image.tag = ""
    image.attrs = {}
    image.children = None
    image.content = f"[Imagen omitida: {alt}]" if alt else "[Imagen omitida]"


def _fit_image(image: Token, local: _LocalImage, options: MarkdownToPdfOptions) -> None:
    """Apunta al nombre interno del archivo y ajusta el tamaño para que quepa en la página."""
    width = local.width_px * _PX_TO_PT
    height = local.height_px * _PX_TO_PT
    # Holgura: una imagen que ocupa justo toda la altura no cabe junto con el interlineado y
    # ``Story`` dejaría de avanzar.
    scale = min(
        1.0,
        options.content_width_pt / width,
        _FIT_RATIO * options.content_height_pt / height,
    )
    image.attrSet("src", local.name)
    image.attrSet("style", f"width:{width * scale:.1f}pt;height:{height * scale:.1f}pt")
