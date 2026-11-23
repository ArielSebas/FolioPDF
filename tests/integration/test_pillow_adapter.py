"""Integración de ``PillowAdapter`` con PDFs e imágenes sintéticas (22.3)."""
from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest
from PIL import Image

from application.cancellation import ThreadingCancellationToken
from domain.errors import ImageDecodeError, OperationCancelledError
from domain.images import ImageExportOptions, ImageFormat, ImageQuality
from domain.progress import ProgressUpdate
from infrastructure.images.pillow_adapter import PillowAdapter
from infrastructure.pdf.pymupdf_adapter import PyMuPdfAdapter
from tests.support import pdf_factory as factory
from tests.support.fakes import CountdownToken

pytestmark = pytest.mark.integration


class Recorder:
    def __init__(self) -> None:
        self.updates: list[ProgressUpdate] = []

    def __call__(self, update: ProgressUpdate) -> None:
        self.updates.append(update)


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    path = tmp_path / "Imágenes de prueba ñandú"
    path.mkdir()
    return path


@pytest.fixture
def engine() -> PyMuPdfAdapter:
    return PyMuPdfAdapter()


@pytest.fixture
def adapter(engine: PyMuPdfAdapter) -> PillowAdapter:
    return PillowAdapter(engine)


def token() -> ThreadingCancellationToken:
    return ThreadingCancellationToken()


def make_image(path: Path, color: tuple[int, int, int], size: tuple[int, int] = (200, 100), **save: object) -> Path:
    Image.new("RGB", size, color).save(path, **save)
    return path


def page_colors(pdf: Path) -> list[tuple[int, int, int]]:
    """Color del centro de cada página del PDF."""
    colors: list[tuple[int, int, int]] = []
    with pymupdf.open(str(pdf)) as doc:
        for page in doc:
            pix = page.get_pixmap(dpi=36)
            r, g, b = pix.pixel(pix.width // 2, pix.height // 2)[:3]
            colors.append((r, g, b))
    return colors


def close_to(a: tuple[int, int, int], b: tuple[int, int, int], tolerance: int = 12) -> bool:
    return all(abs(x - y) <= tolerance for x, y in zip(a, b, strict=True))


# --- PDF a imágenes ----------------------------------------------------------------------------


def test_pdf_to_png_count_extension_sortable_names_and_dpi(
    adapter: PillowAdapter, engine: PyMuPdfAdapter, folder: Path
) -> None:
    pdf = factory.make_text_pdf(folder / "informe ñ.pdf", pages=4)
    out = folder / "salida"
    out.mkdir()
    recorder = Recorder()
    options = ImageExportOptions(format=ImageFormat.PNG, quality=ImageQuality.SCREEN_96)
    with engine.open(pdf) as doc:
        paths = adapter.pdf_to_images(doc, [0, 1, 2, 3], options, out, "informe ñ", recorder, token())
    names = [p.name for p in paths]
    assert names == ["informe ñ_001.png", "informe ñ_002.png", "informe ñ_003.png", "informe ñ_004.png"]
    assert sorted(p.name for p in out.iterdir()) == names
    with Image.open(paths[0]) as image:
        assert image.format == "PNG"
        assert abs(image.width - 595 * 96 / 72) <= 1 and abs(image.height - 842 * 96 / 72) <= 1
        assert round(image.info["dpi"][0]) == 96
    assert [u.done_units for u in recorder.updates] == [1, 2, 3, 4]
    assert recorder.updates[-1].percent == 100


def test_pdf_to_images_range_keeps_original_page_numbers(
    adapter: PillowAdapter, engine: PyMuPdfAdapter, folder: Path
) -> None:
    pdf = factory.make_text_pdf(folder / "doc.pdf", pages=10)
    with engine.open(pdf) as doc:
        paths = adapter.pdf_to_images(doc, [8, 9], ImageExportOptions(), folder, "doc", Recorder(), token())
    assert [p.name for p in paths] == ["doc_009.png", "doc_010.png"]


@pytest.mark.parametrize("quality", [ImageQuality.SCREEN_96, ImageQuality.STANDARD_150, ImageQuality.HIGH_300])
def test_pixel_size_follows_quality_dpi(
    adapter: PillowAdapter, engine: PyMuPdfAdapter, folder: Path, quality: ImageQuality
) -> None:
    pdf = factory.make_mixed_size_pdf(folder / "mixto.pdf")
    with engine.open(pdf) as doc:
        [path] = adapter.pdf_to_images(doc, [2], ImageExportOptions(quality=quality), folder, "m", Recorder(), token())
    with Image.open(path) as image:
        assert abs(image.width - 300 * quality.dpi / 72) <= 1
        assert abs(image.height - 400 * quality.dpi / 72) <= 1


def test_jpg_export_applies_quality(adapter: PillowAdapter, engine: PyMuPdfAdapter, folder: Path) -> None:
    pdf = factory.make_scanned_pdf(folder / "escaneo.pdf", pages=1)
    low_dir, high_dir = folder / "baja", folder / "alta"
    low_dir.mkdir()
    high_dir.mkdir()
    with engine.open(pdf) as doc:
        [low] = adapter.pdf_to_images(
            doc, [0], ImageExportOptions(format=ImageFormat.JPG, jpg_quality=10), low_dir, "e", Recorder(), token()
        )
        [high] = adapter.pdf_to_images(
            doc, [0], ImageExportOptions(format=ImageFormat.JPG, jpg_quality=95), high_dir, "e", Recorder(), token()
        )
    assert low.name == high.name == "e_001.jpg"
    for path in (low, high):
        with Image.open(path) as image:
            assert image.format == "JPEG" and image.mode == "RGB"
    assert low.stat().st_size < high.stat().st_size


def test_pdf_to_images_cancelled_stops_before_next_page(
    adapter: PillowAdapter, engine: PyMuPdfAdapter, folder: Path
) -> None:
    pdf = factory.make_text_pdf(folder / "doc.pdf", pages=4)
    out = folder / "salida"
    out.mkdir()
    recorder = Recorder()
    with engine.open(pdf) as doc:
        with pytest.raises(OperationCancelledError):
            adapter.pdf_to_images(doc, [0, 1, 2, 3], ImageExportOptions(), out, "doc", recorder, CountdownToken(2))
    assert len(recorder.updates) == 2
    assert len(list(out.iterdir())) == 2  # la carpeta temporal la descarta AtomicFileStore


# --- Imágenes a PDF ----------------------------------------------------------------------------


def test_images_to_pdf_one_page_per_image_in_list_order(adapter: PillowAdapter, folder: Path) -> None:
    red = make_image(folder / "1 rojo.png", (255, 0, 0))
    green = make_image(folder / "2 verde ñ.jpg", (0, 255, 0), quality=95)
    blue = make_image(folder / "3 azul.bmp", (0, 0, 255))
    dest = folder / "álbum.pdf"
    recorder = Recorder()
    adapter.images_to_pdf([blue, red, green], dest, recorder, token())
    colors = page_colors(dest)
    assert len(colors) == 3
    assert close_to(colors[0], (0, 0, 255))
    assert close_to(colors[1], (255, 0, 0))
    assert close_to(colors[2], (0, 255, 0), tolerance=20)
    assert [u.done_units for u in recorder.updates] == [1, 2, 3]


def test_images_to_pdf_page_size_follows_image_dpi(adapter: PillowAdapter, folder: Path) -> None:
    at_300 = make_image(folder / "a.png", (10, 10, 10), size=(600, 300), dpi=(300, 300))
    no_dpi = make_image(folder / "b.png", (10, 10, 10), size=(96, 192))
    dest = folder / "tamaños.pdf"
    adapter.images_to_pdf([at_300, no_dpi], dest, Recorder(), token())
    with pymupdf.open(str(dest)) as doc:
        assert doc[0].rect.width == pytest.approx(144, abs=0.5)
        assert doc[0].rect.height == pytest.approx(72, abs=0.5)
        assert doc[1].rect.width == pytest.approx(72, abs=0.5)  # 96 DPI por defecto
        assert doc[1].rect.height == pytest.approx(144, abs=0.5)


def test_images_to_pdf_handles_transparency_and_exif_rotation(adapter: PillowAdapter, folder: Path) -> None:
    transparent = folder / "transparente.png"
    Image.new("RGBA", (100, 100), (0, 0, 0, 0)).save(transparent)
    rotated = folder / "girada.jpg"
    exif = Image.Exif()
    exif[0x0112] = 6  # girar 90° al mostrar
    Image.new("RGB", (200, 100), (200, 50, 50)).save(rotated, exif=exif.tobytes())
    dest = folder / "especiales.pdf"
    adapter.images_to_pdf([transparent, rotated], dest, Recorder(), token())
    assert close_to(page_colors(dest)[0], (255, 255, 255))  # transparencia sobre blanco
    with pymupdf.open(str(dest)) as doc:
        assert doc[1].rect.width < doc[1].rect.height  # orientación EXIF aplicada


def test_images_to_pdf_writes_into_existing_temp_file(adapter: PillowAdapter, folder: Path) -> None:
    image = make_image(folder / "a.png", (1, 2, 3))
    temp = folder / ".foliopdf-abc.tmp"
    temp.write_bytes(b"")
    adapter.images_to_pdf([image], temp, Recorder(), token())
    with pymupdf.open(str(temp)) as doc:
        assert doc.page_count == 1


def test_images_to_pdf_cancelled_writes_nothing(adapter: PillowAdapter, folder: Path) -> None:
    images = [make_image(folder / f"{i}.png", (i, i, i)) for i in range(3)]
    dest = folder / "cancelado.pdf"
    recorder = Recorder()
    with pytest.raises(OperationCancelledError):
        adapter.images_to_pdf(images, dest, recorder, CountdownToken(1))
    assert len(recorder.updates) == 1
    assert not dest.exists()


def test_images_to_pdf_with_corrupt_image_names_it(adapter: PillowAdapter, folder: Path) -> None:
    good = make_image(folder / "buena.png", (1, 2, 3))
    bad = folder / "rota ñ.png"
    bad.write_bytes(good.read_bytes()[:60])
    dest = folder / "x.pdf"
    with pytest.raises(ImageDecodeError) as info:
        adapter.images_to_pdf([good, bad], dest, Recorder(), token())
    assert info.value.name == "rota ñ.png"
    assert not dest.exists()


# --- Validación --------------------------------------------------------------------------------


def test_validate_accepts_supported_formats(adapter: PillowAdapter, folder: Path) -> None:
    paths = [
        make_image(folder / "a.png", (1, 1, 1)),
        make_image(folder / "b.jpg", (1, 1, 1)),
        make_image(folder / "c.bmp", (1, 1, 1)),
        make_image(folder / "d.tif", (1, 1, 1)),
        make_image(folder / "e.gif", (1, 1, 1)),
        make_image(folder / "f.webp", (1, 1, 1)),
    ]
    adapter.validate_images(paths)


def test_validate_reports_first_corrupt_image_by_name(adapter: PillowAdapter, folder: Path) -> None:
    good = make_image(folder / "buena.png", (1, 2, 3))
    truncated = folder / "cortada ñ.png"
    truncated.write_bytes(good.read_bytes()[:60])
    garbage = folder / "basura.jpg"
    garbage.write_bytes(b"esto no es una imagen")
    with pytest.raises(ImageDecodeError) as info:
        adapter.validate_images([good, truncated, garbage])
    assert info.value.name == "cortada ñ.png"
    assert info.value.reason == "la imagen está dañada o incompleta"


def test_validate_reports_unrecognized_format(adapter: PillowAdapter, folder: Path) -> None:
    garbage = folder / "basura.jpg"
    garbage.write_bytes(b"esto no es una imagen")
    with pytest.raises(ImageDecodeError) as info:
        adapter.validate_images([garbage])
    assert info.value.name == "basura.jpg"
    assert info.value.reason == "formato de imagen no reconocido"


def test_validate_rejects_unsupported_format_even_if_decodable(adapter: PillowAdapter, folder: Path) -> None:
    ico = folder / "icono.ico"
    Image.new("RGB", (16, 16), (1, 1, 1)).save(ico)
    with pytest.raises(ImageDecodeError) as info:
        adapter.validate_images([ico])
    assert info.value.reason == "formato de imagen no reconocido"


def test_validate_reports_missing_file(adapter: PillowAdapter, folder: Path) -> None:
    with pytest.raises(ImageDecodeError) as info:
        adapter.validate_images([folder / "no existe.png"])
    assert info.value.reason == "no se puede leer el archivo"


def test_validate_rejects_decompression_bomb(
    adapter: PillowAdapter, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    big = make_image(folder / "enorme.png", (1, 1, 1), size=(400, 400))
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 1_000)
    with pytest.raises(ImageDecodeError) as info:
        adapter.validate_images([big])
    assert info.value.reason == "la imagen es demasiado grande"


def test_validate_releases_files(adapter: PillowAdapter, folder: Path) -> None:
    path = make_image(folder / "a.png", (1, 1, 1))
    adapter.validate_images([path])
    path.unlink()  # en Windows falla si quedó abierto
    assert not path.exists()
