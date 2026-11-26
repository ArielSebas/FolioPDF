"""Límites de tamaño de entradas hostiles: páginas gigantes e imágenes con demasiados píxeles."""
from __future__ import annotations

import time
from pathlib import Path

import pymupdf
import pytest
from PIL import Image

from application.cancellation import ThreadingCancellationToken
from domain.config import DEFAULT_MAX_RENDER_PIXELS
from domain.errors import ImageDecodeError, PageTooLargeError
from domain.progress import ProgressUpdate
from infrastructure.images.pillow_adapter import REASON_TOO_LARGE, PillowAdapter, _decode_problem
from infrastructure.pdf.pymupdf_adapter import PyMuPdfAdapter

pytestmark = pytest.mark.integration


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    path = tmp_path / "Entradas hostiles ñ"
    path.mkdir()
    return path


def make_pdf(path: Path, width: float, height: float, pages: int = 1) -> Path:
    doc = pymupdf.open()
    for _ in range(pages):
        doc.new_page(width=width, height=height)
    doc.save(str(path))
    doc.close()
    return path


# --- Páginas gigantes --------------------------------------------------------------------------


def test_huge_page_is_rejected_before_any_memory_is_reserved(folder: Path) -> None:
    source = make_pdf(folder / "enorme.pdf", 14_400, 14_400)  # 622 MB a 100 %; 10 GB con OCR
    engine = PyMuPdfAdapter()
    with engine.open(source) as handle:
        started = time.monotonic()
        with pytest.raises(PageTooLargeError) as at_viewer_zoom:
            engine.render_page(handle, 0, 10_000)  # 100 %: 207 millones de píxeles
        with pytest.raises(PageTooLargeError):
            engine.render_page(handle, 0, 40_000)  # zoom máximo del visor
        with pytest.raises(PageTooLargeError) as at_ocr:
            engine.render_page_png(handle, 0, 300)
        assert time.monotonic() - started < 2.0  # no llegó a renderizar nada
    assert at_viewer_zoom.value.page == 1 and at_ocr.value.page == 1


def test_huge_page_still_shows_as_a_thumbnail_and_at_a_low_zoom(folder: Path) -> None:
    source = make_pdf(folder / "enorme.pdf", 14_400, 14_400)
    engine = PyMuPdfAdapter()
    with engine.open(source) as handle:
        thumbnail = engine.render_page(handle, 0, 67)  # ~96 px de ancho
        assert thumbnail.width_px < 120
        low = engine.render_page(handle, 0, 2_500)  # 25 %: el zoom mínimo del visor
        assert low.width_px == 3600


def test_error_names_the_offending_page(folder: Path) -> None:
    doc = pymupdf.open()
    doc.new_page(width=612, height=792)
    doc.new_page(width=612, height=792)
    doc.new_page(width=14_400, height=14_400)
    source = folder / "mixto.pdf"
    doc.save(str(source))
    doc.close()
    engine = PyMuPdfAdapter()
    with engine.open(source) as handle:
        assert engine.render_page_png(handle, 1, 300)  # una carta a 300 DPI es normal
        with pytest.raises(PageTooLargeError) as info:
            engine.render_page_png(handle, 2, 300)
    assert info.value.page == 3


def test_a_poster_scanned_at_300_dpi_is_still_allowed_by_default(folder: Path) -> None:
    source = make_pdf(folder / "a0.pdf", 2_384, 3_370)  # A0: unos 139 millones de píxeles
    engine = PyMuPdfAdapter()
    with engine.open(source) as handle:
        width_pt, height_pt = engine.page_size_pt(handle, 0)
        assert (width_pt * 300 / 72) * (height_pt * 300 / 72) < DEFAULT_MAX_RENDER_PIXELS
        engine.render_page(handle, 0, 4_167)  # ≈ 41,7 %: se renderiza sin error


def test_the_cap_comes_from_the_constructor(folder: Path) -> None:
    source = make_pdf(folder / "carta.pdf", 612, 792)
    strict = PyMuPdfAdapter(max_render_pixels=1_000_000)
    with strict.open(source) as handle:
        with pytest.raises(PageTooLargeError):
            strict.render_page_png(handle, 0, 300)  # 2550 x 3300 > 1 millón
        assert strict.render_page_png(handle, 0, 72)  # 612 x 792 sí cabe


# --- Imágenes con demasiados píxeles --------------------------------------------------------------


def png(path: Path, width: int, height: int) -> Path:
    Image.new("L", (width, height), 255).save(path, compress_level=1)
    return path


def noop(update: ProgressUpdate) -> None:
    return None


def test_image_over_the_pixel_cap_is_rejected_from_its_header(folder: Path) -> None:
    adapter = PillowAdapter(PyMuPdfAdapter(), max_pixels=1_000_000)
    ok = png(folder / "justo.png", 1000, 1000)
    big = png(folder / "grande.png", 1001, 1000)
    adapter.validate_images([ok])
    with pytest.raises(ImageDecodeError) as info:
        adapter.validate_images([big])
    assert info.value.params["reason"] == REASON_TOO_LARGE
    assert info.value.params["name"] == "grande.png"


def test_images_to_pdf_also_enforces_the_cap(folder: Path) -> None:
    adapter = PillowAdapter(PyMuPdfAdapter(), max_pixels=1_000_000)
    big = png(folder / "grande.png", 2000, 1000)
    with pytest.raises(ImageDecodeError) as info:
        adapter.images_to_pdf([big], folder / "salida.pdf", noop, ThreadingCancellationToken())
    assert info.value.params["reason"] == REASON_TOO_LARGE
    assert not (folder / "salida.pdf").exists()


def test_default_cap_rejects_the_range_where_pillow_only_warns(folder: Path) -> None:
    """107 millones de píxeles (un PNG de ~1 MB): Pillow solo avisa; FolioPDF lo rechaza."""
    path = png(folder / "bomba.png", 10_000, 10_737)
    assert path.stat().st_size < 5_000_000
    with pytest.warns(Image.DecompressionBombWarning):  # Pillow solo avisa en este rango...
        assert _decode_problem(path) == REASON_TOO_LARGE  # ...y FolioPDF lo rechaza igual


def test_a_large_but_reasonable_scan_is_still_accepted(folder: Path) -> None:
    path = png(folder / "a3.png", 7_016, 9_933)  # A3 a 600 DPI: ~70 millones de píxeles
    assert _decode_problem(path) is None