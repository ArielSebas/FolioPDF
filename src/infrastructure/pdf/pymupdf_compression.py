"""Compresión segura de PDF con PyMuPDF y Pillow (100 % offline).

Nunca se rasterizan páginas: el texto, los enlaces y el índice no se tocan. El trabajo tiene
tres pasos:

1. Recorrer las páginas y reunir las imágenes únicas (por ``xref``) con su DPI efectivo más
   exigente.
2. Recomprimir cada imagen elegible a JPEG (reduciéndola solo si supera el DPI objetivo del
   nivel) y reemplazarla únicamente si la nueva versión pesa menos.
3. Guardar con limpieza estructural (``garbage=4``, flujos comprimidos, objetos en flujos).

No se tocan las imágenes con máscara o transparencia, con ``/Decode``, de 1 bit, de otro
espacio de color que gris o RGB, ni los gráficos planos (capturas, logotipos) que ya
comprimen muy bien sin pérdida: convertirlos a JPEG dejaría rastros visibles.

En el modo agresivo de la opción personalizada se relajan esas exclusiones: también se
recomprimen gráficos planos, se pasan a RGB las imágenes indexadas y CMYK, y se recodifica el
color de las imágenes con máscara suave sin tocar la máscara ni sus dimensiones.

Si el archivo final no pesa menos que el original (o no se puede abrir), se entrega una copia
fiel del original. Los registros no incluyen rutas ni nombres de archivo.
"""
from __future__ import annotations

import io
import logging
import shutil
import time
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import pymupdf
from PIL import Image

from application.cancellation import CancellationToken
from application.progress import ProgressCallback
from domain.compression import (
    CompressionLevel,
    CompressionProfile,
    plan_image_scale,
    resolve_profile,
)
from domain.progress import ProgressUpdate
from infrastructure.pdf.session_passwords import SessionPasswords, open_unlocked

LOGGER = logging.getLogger("foliopdf.compress")

STAGE_ANALYZE: Final = "Analizando imágenes"
STAGE_IMAGES: Final = "Optimizando imágenes ({done} de {total})"
STAGE_SAVE: Final = "Guardando el PDF optimizado"

# Reparto del avance total (100 unidades): análisis, imágenes y guardado.
# Cesión cooperativa del GIL: PyMuPDF no lo suelta en sus bucles largos y la interfaz se congela.
# Se cede por tiempo: en PDFs livianos casi no duerme y en los pesados cede cada ~12 ms desde el 0 %.
_YIELD_BUDGET_S: Final = 0.012  # trabajo continuo máximo antes de ceder
_YIELD_S: Final = 0.004  # duración de cada cesión
_TOTAL_UNITS: Final = 100
_ANALYZE_UNITS: Final = 10
_IMAGES_UNITS: Final = 80

MIN_IMAGE_BYTES: Final = 8 * 1024
"""Las imágenes más livianas no valen el esfuerzo de recomprimirlas."""
MAX_IMAGE_PIXELS: Final = 120_000_000
"""Tope defensivo: una imagen mayor no se decodifica (evita agotar la memoria)."""
MIN_GAIN_RATIO: Final = 0.95
"""La nueva imagen debe pesar menos del 95 % de la original: sin ahorro real no se pierde calidad."""
GRAPHIC_RATIO: Final = 0.35
"""Una imagen sin pérdida cuya versión comprimida pesa menos de esta fracción de sus píxeles
sin comprimir es un gráfico plano (capturas, logotipos): no se pasa a JPEG."""
MIN_SIDE_PX: Final = 32

_LOSSY_OK_FILTERS: Final = frozenset({"DCTDecode", "JPXDecode"})
_LOSSLESS_OK_FILTERS: Final = frozenset({"", "FlateDecode", "LZWDecode"})
_OK_COLORSPACES: Final = frozenset({"DeviceRGB", "DeviceGray", "ICCBased", "CalRGB", "CalGray"})
_SKIPPABLE_ERRORS: Final = (
    RuntimeError,
    ValueError,
    TypeError,
    OSError,
    MemoryError,
    Image.DecompressionBombError,
)


@dataclass
class _ImageUse:
    """Lo que se sabe de una imagen única del documento."""

    xref: int
    width: int
    height: int
    bpc: int
    colorspace: str
    filter_name: str
    has_smask: bool
    smask_xref: int
    components: int
    effective_dpi: float | None = None


def compress_document(
    source: Path,
    dest: Path,
    level: CompressionLevel,
    progress: ProgressCallback,
    token: CancellationToken,
    custom_strength: int | None = None,
    passwords: SessionPasswords | None = None,
) -> None:
    """Escribe en ``dest`` el PDF optimizado, o una copia del original si no baja de peso.

    Con ``custom_strength`` se usa el perfil personalizado (y ``level`` se ignora).

    Un PDF cifrado se abre con la contraseña de la sesión (``passwords``) y el resultado se
    escribe SIN cifrado: la protección no se conserva en la copia."""
    store = passwords if passwords is not None else SessionPasswords()
    profile = resolve_profile(level, custom_strength)
    original_bytes = source.stat().st_size
    doc, was_encrypted = open_unlocked(source, store)
    with doc:
        images = _collect_images(doc, progress, token)
        replaced = _optimize_images(doc, images, profile, progress, token)
        token.raise_if_cancelled()
        progress(ProgressUpdate.of(_ANALYZE_UNITS + _IMAGES_UNITS, _TOTAL_UNITS, STAGE_SAVE))
        # ``clean=False`` es deliberado: ``clean=True`` vuelve a analizar los flujos de contenido de
        # todas las páginas sin soltar el GIL, y en PDFs grandes congela la interfaz durante
        # segundos (también la barra de progreso de la estimación) para ahorrar casi nada, porque
        # ``garbage=4`` y la compresión de flujos ya hacen el trabajo que importa.
        # ``no_new_id=True``: sin él, MuPDF genera un ``/ID`` aleatorio en cada guardado y, según
        # sus bytes, lo escribe como ``<hex>`` (34 B) o ``(literal)`` (18-33 B). Esa diferencia de
        # hasta 16 B entre pasadas se tomaría por compresión real (falso ``was_reduced``) en un PDF
        # ya optimizado.
        doc.save(
            str(dest),
            garbage=4,
            clean=False,
            deflate=True,
            deflate_images=True,
            deflate_fonts=True,
            use_objstms=1,
            no_new_id=True,
        )
        pages = int(doc.page_count)
    token.raise_if_cancelled()
    optimized_bytes = dest.stat().st_size
    keep_original = optimized_bytes >= original_bytes or not _is_valid_copy(dest, pages)
    if keep_original:
        if was_encrypted:
            _write_plain_copy(source, dest, store)
        else:
            shutil.copyfile(source, dest)
    LOGGER.info(
        "compresión nivel=%s imágenes=%d reemplazadas=%d se_conserva_original=%s",
        profile.level.value if profile.level is not None else f"personalizada-{custom_strength}",
        len(images),
        replaced,
        keep_original,
    )
    progress(ProgressUpdate.of(_TOTAL_UNITS, _TOTAL_UNITS, STAGE_SAVE))


def _write_plain_copy(source: Path, dest: Path, store: SessionPasswords) -> None:
    """Copia sin optimizar de un PDF cifrado, sin cifrado (igual que el resultado normal)."""
    doc, _encrypted = open_unlocked(source, store)
    with doc:
        doc.save(str(dest), garbage=1, deflate=True)


def _is_valid_copy(path: Path, expected_pages: int) -> bool:
    """El archivo optimizado se abre y conserva el número de páginas."""
    try:
        with pymupdf.open(str(path)) as check:
            return bool(not check.needs_pass and check.page_count == expected_pages)
    except (RuntimeError, ValueError, OSError):
        return False


# --- Paso 1: imágenes únicas y su DPI efectivo ---------------------------------------------


class _GilYield:
    """Cede el GIL (``sleep``) cuando el trabajo continuo supera ``_YIELD_BUDGET_S``."""

    def __init__(self) -> None:
        self._last = time.monotonic()

    def tick(self) -> None:
        if time.monotonic() - self._last >= _YIELD_BUDGET_S:
            time.sleep(_YIELD_S)
            self._last = time.monotonic()


def _collect_images(
    doc: pymupdf.Document, progress: ProgressCallback, token: CancellationToken
) -> dict[int, _ImageUse]:
    found: dict[int, _ImageUse] = {}
    total = max(int(doc.page_count), 1)
    gil = _GilYield()
    for index in range(int(doc.page_count)):
        token.raise_if_cancelled()
        page = doc[index]
        for item in page.get_images(full=True):
            xref = int(item[0])
            if xref not in found:
                found[xref] = _ImageUse(
                    xref=xref,
                    width=int(item[2]),
                    height=int(item[3]),
                    bpc=int(item[4]),
                    colorspace=str(item[5]),
                    filter_name=str(item[8]),
                    has_smask=int(item[1]) != 0,
                    smask_xref=int(item[1]),
                    components=1 if "Gray" in str(item[5]) else 3,
                )
        for info in page.get_image_info(xrefs=True):
            use = found.get(int(info.get("xref", 0)))
            if use is not None:
                _merge_info(use, info)
        done = _ANALYZE_UNITS * (index + 1) // total
        progress(ProgressUpdate.of(done, _TOTAL_UNITS, STAGE_ANALYZE, index + 1, total))
        gil.tick()  # ``get_images`` y ``get_image_info`` no sueltan el GIL
    return found


def _merge_info(use: _ImageUse, info: dict[str, object]) -> None:
    """Anota los componentes de color y el DPI efectivo más exigente entre todas las veces que
    se dibuja la imagen."""
    components = info.get("colorspace")
    if isinstance(components, int) and components in (1, 3):
        use.components = components
    bbox = info.get("bbox")
    if not isinstance(bbox, tuple) or len(bbox) != 4:
        return
    width_pt, height_pt = float(bbox[2]) - float(bbox[0]), float(bbox[3]) - float(bbox[1])
    if width_pt < 1.0 or height_pt < 1.0:
        return
    # El menor de los dos ejes: reducir hasta ese DPI nunca deja un eje por debajo del objetivo.
    dpi = min(use.width * 72.0 / width_pt, use.height * 72.0 / height_pt)
    if use.effective_dpi is None or dpi > use.effective_dpi:
        use.effective_dpi = dpi


# --- Paso 2: recompresión de imágenes ------------------------------------------------------


def _optimize_images(
    doc: pymupdf.Document,
    images: dict[int, _ImageUse],
    profile: CompressionProfile,
    progress: ProgressCallback,
    token: CancellationToken,
) -> int:
    ordered = [images[xref] for xref in sorted(images)]
    total = len(ordered)
    replaced = 0
    gil = _GilYield()
    for number, use in enumerate(ordered, start=1):
        token.raise_if_cancelled()
        if _is_candidate(use, profile):
            try:
                if _recompress(doc, use, profile):
                    replaced += 1
            except _SKIPPABLE_ERRORS:
                LOGGER.debug("imagen omitida: no se pudo recomprimir")
        gil.tick()
        done = _ANALYZE_UNITS + _IMAGES_UNITS * number // max(total, 1)
        stage = STAGE_IMAGES.format(done=number, total=total)
        progress(ProgressUpdate.of(done, _TOTAL_UNITS, stage))
    return replaced


def _is_candidate(use: _ImageUse, profile: CompressionProfile) -> bool:
    """Los niveles normales solo tocan gris/RGB de 8 bits sin máscara. El modo agresivo
    admite además imágenes indexadas o CMYK (se pasan a RGB) y imágenes con máscara suave
    (la máscara no se toca; ver ``_recompress``)."""
    aggressive = profile.aggressive_images
    if use.has_smask and not aggressive:
        return False
    bits_ok = use.bpc == 8 or (aggressive and use.colorspace == "Indexed" and use.bpc in (2, 4, 8))
    if not bits_ok:
        return False
    if not aggressive and use.colorspace not in _OK_COLORSPACES:
        return False
    if use.filter_name not in _LOSSY_OK_FILTERS | _LOSSLESS_OK_FILTERS:
        return False
    return 0 < use.width * use.height <= MAX_IMAGE_PIXELS


def _has_key(doc: pymupdf.Document, xref: int, key: str) -> bool:
    kind, _value = doc.xref_get_key(xref, key)
    return bool(kind != "null")


def _baseline_size(raw: bytes, use: _ImageUse) -> int:
    """Peso con el que la imagen quedaría en el archivo final sin cambios."""
    if use.filter_name:
        return len(raw)
    return min(len(raw), len(zlib.compress(raw, 6)))  # sin filtro: el guardado la deflata


def _recompress(doc: pymupdf.Document, use: _ImageUse, profile: CompressionProfile) -> bool:
    """Reemplaza la imagen por una versión JPEG más liviana. ``True`` si la reemplazó."""
    xref = use.xref
    aggressive = profile.aggressive_images
    blocking = ("Mask", "ImageMask") if aggressive else ("Mask", "SMask", "Decode", "ImageMask")
    if any(_has_key(doc, xref, key) for key in blocking):
        return False
    # /Decode (p. ej. CMYK de Adobe invertido) solo se admite en el modo agresivo y solo en
    # CMYK: MuPDF ya lo aplica al decodificar y, al pasar a RGB, se elimina.
    has_decode = _has_key(doc, xref, "Decode")
    if use.has_smask and _has_key(doc, use.smask_xref, "Matte"):
        return False  # máscara con color premultiplicado: recodificar el color la dañaría
    scale = plan_image_scale(profile, use.effective_dpi)
    if use.has_smask:
        scale = 1.0  # con máscara solo cambia la calidad: las dimensiones quedan como estaban
    if scale >= 1.0 and not profile.recompress_within_dpi:
        return False
    raw = doc.xref_stream_raw(xref)
    if len(raw) < MIN_IMAGE_BYTES:
        return False
    baseline = _baseline_size(raw, use)
    lossless = use.filter_name not in _LOSSY_OK_FILTERS
    if (
        lossless
        and not aggressive
        and baseline < GRAPHIC_RATIO * use.width * use.height * use.components
    ):
        return False  # gráfico plano: ya comprime muy bien sin pérdida
    pixmap = pymupdf.Pixmap(doc, xref)
    if pixmap.alpha or pixmap.colorspace is None or pixmap.colorspace.n != pixmap.n:
        return False
    retag = use.colorspace not in _OK_COLORSPACES  # p. ej. indexada: el color pasa a ser directo
    was_cmyk = pixmap.n == 4
    if was_cmyk:
        if not aggressive:
            return False
        pixmap = pymupdf.Pixmap(pymupdf.csRGB, pixmap)  # CMYK -> RGB
        retag = True
    if pixmap.n not in (1, 3) or (has_decode and not was_cmyk):
        return False
    mode = "L" if pixmap.n == 1 else "RGB"
    image = _to_pillow(pixmap, mode)
    new_width = max(min(use.width, MIN_SIDE_PX), round(use.width * scale))
    new_height = max(min(use.height, MIN_SIDE_PX), round(use.height * scale))
    if (new_width, new_height) != (use.width, use.height):
        image = image.resize((new_width, new_height), Image.Resampling.LANCZOS, reducing_gap=2.0)
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=profile.jpeg_quality, optimize=True)
    data = buffer.getvalue()
    if len(data) >= baseline * MIN_GAIN_RATIO:
        return False
    doc.update_stream(xref, data, new=False, compress=False)
    doc.xref_set_key(xref, "Width", str(image.width))
    doc.xref_set_key(xref, "Height", str(image.height))
    doc.xref_set_key(xref, "BitsPerComponent", "8")
    doc.xref_set_key(xref, "Filter", "/DCTDecode")
    doc.xref_set_key(xref, "DecodeParms", "null")
    if has_decode:
        doc.xref_set_key(xref, "Decode", "null")
    if retag:
        doc.xref_set_key(xref, "ColorSpace", "/DeviceGray" if mode == "L" else "/DeviceRGB")
    return True


def _to_pillow(pixmap: pymupdf.Pixmap, mode: str) -> Image.Image:
    return Image.frombuffer(
        mode, (pixmap.width, pixmap.height), pixmap.samples, "raw", mode, pixmap.stride, 1
    )
