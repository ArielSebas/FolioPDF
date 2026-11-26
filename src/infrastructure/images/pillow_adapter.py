"""Conversión PDF <-> imágenes con Pillow.

- ``pdf_to_images`` renderiza cada página con el ``PdfEnginePort`` inyectado (a PNG sin
  pérdida) y Pillow la guarda como PNG o JPG con el DPI y la calidad pedidos.
- ``images_to_pdf`` normaliza cada imagen con Pillow (orientación EXIF, modo de color) y la
  coloca en una página propia con PyMuPDF, una a una, para no cargar todas en memoria.
- ``validate_images`` abre, verifica (``Image.verify``) y decodifica por completo cada imagen.

Los formatos de entrada admitidos son PNG, JPEG, BMP, TIFF, GIF y WEBP. Pillow solo avisa
(``DecompressionBombWarning``) entre su límite y el doble, y rechaza por encima. Para no depender de
eso, ``max_pixels`` se comprueba con el tamaño declarado en la cabecera, antes de decodificar:
una imagen mayor se rechaza como demasiado grande.
"""
from __future__ import annotations

import io
from collections.abc import Sequence
from pathlib import Path

import pymupdf
from PIL import Image, ImageOps, UnidentifiedImageError

from application.cancellation import CancellationToken
from application.ports.pdf_engine import PdfDocumentHandle, PdfEnginePort
from application.progress import ProgressCallback
from domain.config import DEFAULT_MAX_IMAGE_PIXELS
from domain.errors import ImageDecodeError, UnexpectedError
from domain.images import ImageExportOptions, ImageFormat, page_file_name
from domain.progress import ProgressUpdate

STAGE_EXPORT = "Exportando imágenes"
STAGE_IMPORT = "Creando PDF desde imágenes"

SUPPORTED_FORMATS = frozenset({"PNG", "JPEG", "BMP", "TIFF", "GIF", "WEBP"})
DEFAULT_IMAGE_DPI = 96
POINTS_PER_INCH = 72

REASON_UNSUPPORTED = "formato de imagen no reconocido"
REASON_DAMAGED = "la imagen está dañada o incompleta"
REASON_TOO_LARGE = "la imagen es demasiado grande"
REASON_UNREADABLE = "no se puede leer el archivo"


class PillowAdapter:
    """Implementa ``ImageConverterPort``."""

    def __init__(self, engine: PdfEnginePort, max_pixels: int = DEFAULT_MAX_IMAGE_PIXELS) -> None:
        self._engine = engine
        self._max_pixels = max_pixels

    # --- PDF a imágenes ----------------------------------------------------------------

    def pdf_to_images(
        self,
        engine_doc: PdfDocumentHandle,
        indices: Sequence[int],
        options: ImageExportOptions,
        out_dir: Path,
        base_name: str,
        progress: ProgressCallback,
        token: CancellationToken,
    ) -> list[Path]:
        """Un archivo por página en ``out_dir``; el número del nombre es el de la página original."""
        total_pages = engine_doc.info.page_count
        total = len(indices)
        if total < 1 or total_pages < 1:
            raise UnexpectedError
        dpi = options.dpi
        written: list[Path] = []
        for done, index in enumerate(indices, start=1):
            token.raise_if_cancelled()
            name = page_file_name(base_name, index + 1, total_pages, options.format)
            target = out_dir / name
            png = self._engine.render_page_png(engine_doc, index, dpi)
            with Image.open(io.BytesIO(png)) as rendered:
                if options.format is ImageFormat.JPG:
                    rendered.convert("RGB").save(
                        target, "JPEG", quality=options.jpg_quality, dpi=(dpi, dpi)
                    )
                else:
                    rendered.save(target, "PNG", dpi=(dpi, dpi))
            written.append(target)
            progress(ProgressUpdate.of(done, total, STAGE_EXPORT))
        return written

    # --- Validación --------------------------------------------------------------------

    def validate_images(self, paths: Sequence[Path]) -> None:
        for path in paths:
            reason = _decode_problem(path, self._max_pixels)
            if reason is not None:
                raise ImageDecodeError(path.name, reason)

    # --- Imágenes a PDF ----------------------------------------------------------------

    def images_to_pdf(
        self,
        paths: Sequence[Path],
        dest: Path,
        progress: ProgressCallback,
        token: CancellationToken,
    ) -> None:
        """Una página por imagen, en el orden de ``paths``; la página mide lo que la imagen
        a su DPI (96 si no lo indica)."""
        total = len(paths)
        if total < 1:
            raise UnexpectedError
        output = pymupdf.open()
        try:
            for done, path in enumerate(paths, start=1):
                token.raise_if_cancelled()
                stream, width_pt, height_pt = _page_image(path, self._max_pixels)
                page = output.new_page(width=width_pt, height=height_pt)
                page.insert_image(page.rect, stream=stream)
                progress(ProgressUpdate.of(done, total, STAGE_IMPORT))
            output.save(str(dest), garbage=1, deflate=True)
        finally:
            output.close()


def _decode_problem(path: Path, max_pixels: int = DEFAULT_MAX_IMAGE_PIXELS) -> str | None:
    """Motivo por el que ``path`` no es una imagen utilizable, o ``None`` si lo es."""
    try:
        with Image.open(path) as image:
            if image.format not in SUPPORTED_FORMATS:
                return REASON_UNSUPPORTED
            if image.width * image.height > max_pixels:
                return REASON_TOO_LARGE  # tamaño de la cabecera: aún no se decodificó nada
            image.verify()
        with Image.open(path) as image:  # verify() deja la imagen inutilizable: se reabre
            image.load()
    except Image.DecompressionBombError:
        return REASON_TOO_LARGE
    except UnidentifiedImageError:
        return REASON_UNSUPPORTED
    except FileNotFoundError:
        return REASON_UNREADABLE
    except PermissionError:
        return REASON_UNREADABLE
    except (OSError, SyntaxError, ValueError, EOFError):
        return REASON_DAMAGED
    return None


def _image_dpi(image: Image.Image) -> float:
    raw = image.info.get("dpi")
    if isinstance(raw, tuple) and raw:
        try:
            value = float(raw[0])
        except (TypeError, ValueError):
            return DEFAULT_IMAGE_DPI
        if 1 <= value <= 10_000:
            return value
    return DEFAULT_IMAGE_DPI


def _page_image(
    path: Path, max_pixels: int = DEFAULT_MAX_IMAGE_PIXELS
) -> tuple[bytes, float, float]:
    """Imagen lista para el PDF (PNG sin pérdida, o el JPEG original) y su tamaño en puntos."""
    try:
        with Image.open(path) as source:
            if source.width * source.height > max_pixels:
                raise ImageDecodeError(path.name, REASON_TOO_LARGE)
            dpi = _image_dpi(source)
            is_plain_jpeg = source.format == "JPEG" and source.mode in ("RGB", "L")
            orientation = source.getexif().get(0x0112, 1)
            image = ImageOps.exif_transpose(source)
            width_pt = image.width * POINTS_PER_INCH / dpi
            height_pt = image.height * POINTS_PER_INCH / dpi
            if is_plain_jpeg and orientation == 1:
                return path.read_bytes(), width_pt, height_pt  # sin recomprimir
            if image.mode not in ("RGB", "L"):
                image = _flatten(image)
            buffer = io.BytesIO()
            image.save(buffer, "PNG")
            return buffer.getvalue(), width_pt, height_pt
    except ImageDecodeError:
        raise
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as error:
        raise ImageDecodeError(path.name, _decode_problem(path, max_pixels) or REASON_DAMAGED) from error


def _flatten(image: Image.Image) -> Image.Image:
    """Convierte a RGB; la transparencia se compone sobre fondo blanco."""
    rgba = image.convert("RGBA")
    background = Image.new("RGB", rgba.size, (255, 255, 255))
    background.paste(rgba, mask=rgba.getchannel("A"))
    return background
