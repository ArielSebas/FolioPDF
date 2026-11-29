"""Compresión de PDF con el motor real: ahorro verificable, texto/índice/enlaces intactos,
transparencias seguras, PDF mínimo sin daño y cancelación limpia."""
from __future__ import annotations

import io
import os
import random
from pathlib import Path

import pymupdf
import pytest
from PIL import Image, ImageFilter

from application.cancellation import ThreadingCancellationToken
from application.use_cases.compress_pdf import CompressRequest
from domain.compression import CompressionLevel, CompressionResult
from domain.errors import (
    DestinationExistsError,
    DestinationIsSourceError,
    InvalidCompressionLevelError,
    OperationCancelledError,
)
from domain.progress import ProgressUpdate
from tests.integration.conftest import ProgressRecorder, RealEnv, sha256
from tests.support.pdf_factory import make_text_pdf

pytestmark = pytest.mark.integration

PHOTO_SIZE = (1800, 1350)
PHOTO_RECT = pymupdf.Rect(40, 60, 540, 435)  # 500 pt de ancho: ~259 DPI efectivos


def photo_jpeg(seed: int = 1, size: tuple[int, int] = PHOTO_SIZE, quality: int = 95) -> bytes:
    """JPEG de alta calidad con aspecto fotográfico: ruido suavizado y bandas de color."""
    rng = random.Random(seed)
    small = Image.frombytes("RGB", (90, 68), bytes(rng.randrange(256) for _ in range(90 * 68 * 3)))
    image = small.resize(size, Image.Resampling.BICUBIC).filter(ImageFilter.GaussianBlur(1.2))
    noise = Image.frombytes("RGB", size, os.urandom(size[0] * size[1] * 3))
    image = Image.blend(image, noise, 0.08)
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=quality)
    return buffer.getvalue()


def make_photo_pdf(path: Path, pages: int = 2, *, toc: bool = False, link: bool = False) -> Path:
    doc = pymupdf.open()
    for number in range(1, pages + 1):
        page = doc.new_page(width=595, height=842)
        page.insert_text((72, 40), f"TEXTO-SELECCIONABLE-{number:02d}", fontsize=14)
        page.insert_image(PHOTO_RECT, stream=photo_jpeg(seed=number))
        if link:
            page.insert_link(
                {"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(72, 20, 250, 45), "uri": "https://ejemplo.invalid/"}
            )
    if toc:
        doc.set_toc([[1, "Capítulo uno", 1], [2, "Sección", 2]])
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    doc.close()
    return path


def run(
    env: RealEnv, source: Path, level: CompressionLevel | str, name: str = "salida.pdf", **extra: object
) -> CompressionResult:
    request = CompressRequest(source, env.work / name, level, **extra)  # type: ignore[arg-type]
    return env.compress.execute(request, ProgressRecorder(), env.token())


def render(path: Path, page_index: int = 0, dpi: int = 40) -> pymupdf.Pixmap:
    with pymupdf.open(str(path)) as doc:
        return doc[page_index].get_pixmap(dpi=dpi, colorspace=pymupdf.csRGB, alpha=False)


def mean_abs_diff(a: pymupdf.Pixmap, b: pymupdf.Pixmap) -> float:
    assert (a.width, a.height) == (b.width, b.height)
    first, second = a.samples, b.samples
    return sum(abs(x - y) for x, y in zip(first, second, strict=True)) / len(first)


def image_sizes(path: Path) -> list[tuple[int, int]]:
    with pymupdf.open(str(path)) as doc:
        return [(item[2], item[3]) for page in doc for item in page.get_images(full=True)]


# --- ahorro verificable --------------------------------------------------------------------


def test_balanced_level_shrinks_a_photo_heavy_pdf_and_keeps_the_original(env: RealEnv) -> None:
    source = make_photo_pdf(env.work / "fotos.pdf", pages=2)
    before = sha256(source)
    result = run(env, source, CompressionLevel.MEDIUM)
    assert result.was_reduced
    assert result.original_bytes == source.stat().st_size
    assert result.final_bytes == result.output_path.stat().st_size < result.original_bytes * 0.6
    assert result.bytes_saved == result.original_bytes - result.final_bytes
    assert 40.0 < result.reduction_percent < 100.0
    assert result.pages_processed == 2
    assert sha256(source) == before  # el original no cambia
    with pymupdf.open(str(result.output_path)) as out:
        assert out.page_count == 2
    env.assert_clean()


def test_high_is_not_heavier_than_medium_and_medium_not_heavier_than_the_original(
    env: RealEnv,
) -> None:
    source = make_photo_pdf(env.work / "fotos.pdf", pages=2)
    low = run(env, source, CompressionLevel.LOW, "ligera.pdf")
    medium = run(env, source, CompressionLevel.MEDIUM, "equilibrada.pdf")
    high = run(env, source, CompressionLevel.HIGH, "maxima.pdf")
    assert high.final_bytes <= medium.final_bytes <= low.final_bytes <= source.stat().st_size
    assert high.final_bytes < medium.final_bytes < source.stat().st_size


def test_images_are_scaled_down_to_the_target_dpi_and_never_enlarged(env: RealEnv) -> None:
    source = make_photo_pdf(env.work / "fotos.pdf", pages=1)
    medium = run(env, source, CompressionLevel.MEDIUM, "equilibrada.pdf")
    high = run(env, source, CompressionLevel.HIGH, "maxima.pdf")
    low = run(env, source, CompressionLevel.LOW, "ligera.pdf")
    width_pt = PHOTO_RECT.width
    (mw, mh), (hw, hh), (lw, lh) = (image_sizes(r.output_path)[0] for r in (medium, high, low))
    assert abs(mw * 72 / width_pt - 150) < 5 and mw < PHOTO_SIZE[0]
    assert abs(hw * 72 / width_pt - 100) < 5 and hw < mw
    assert (lw, lh) == PHOTO_SIZE  # ~259 DPI: por debajo de los 300 de «Ligera»: no se reduce
    assert mh * PHOTO_SIZE[0] == pytest.approx(mw * PHOTO_SIZE[1], rel=0.01)  # misma proporción


def test_low_quality_loss_is_small_and_high_loss_is_bounded(env: RealEnv) -> None:
    source = make_photo_pdf(env.work / "fotos.pdf", pages=1)
    original = render(source)
    medium = run(env, source, CompressionLevel.MEDIUM, "equilibrada.pdf")
    high = run(env, source, CompressionLevel.HIGH, "maxima.pdf")
    assert mean_abs_diff(original, render(medium.output_path)) < 6.0
    assert mean_abs_diff(original, render(high.output_path)) < 10.0


def test_a_small_image_is_never_enlarged(env: RealEnv) -> None:
    path = env.work / "pequena.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_image(pymupdf.Rect(0, 0, 595, 842), stream=photo_jpeg(size=(300, 400), quality=95))
    doc.save(str(path))
    doc.close()
    result = run(env, path, CompressionLevel.HIGH)
    assert all(w <= 300 and h <= 400 for w, h in image_sizes(result.output_path))
    with pymupdf.open(str(result.output_path)) as out:
        assert out.page_count == 1


def test_an_image_shared_by_two_pages_is_processed_once(env: RealEnv) -> None:
    path = env.work / "compartida.pdf"
    doc = pymupdf.open()
    first = doc.new_page(width=595, height=842)
    xref = first.insert_image(PHOTO_RECT, stream=photo_jpeg())
    second = doc.new_page(width=595, height=842)
    second.insert_image(PHOTO_RECT, xref=xref)
    doc.save(str(path))
    doc.close()
    result = run(env, path, CompressionLevel.MEDIUM)
    with pymupdf.open(str(result.output_path)) as out:
        xrefs = {item[0] for page in out for item in page.get_images(full=True)}
    assert len(xrefs) == 1
    assert result.final_bytes < result.original_bytes * 0.6


# --- contenido intacto ---------------------------------------------------------------------


@pytest.mark.parametrize("level", list(CompressionLevel))
def test_selectable_text_toc_and_links_survive(env: RealEnv, level: CompressionLevel) -> None:
    source = make_photo_pdf(env.work / "fotos.pdf", pages=2, toc=True, link=True)
    result = run(env, source, level)
    with pymupdf.open(str(source)) as before, pymupdf.open(str(result.output_path)) as after:
        for index in range(2):
            assert after[index].get_text().strip() == before[index].get_text().strip()
            assert f"TEXTO-SELECCIONABLE-{index + 1:02d}" in after[index].get_text()
            links_before = [(k["kind"], k.get("uri")) for k in before[index].get_links()]
            links_after = [(k["kind"], k.get("uri")) for k in after[index].get_links()]
            assert links_after == links_before and len(links_after) == 1
        assert after.get_toc() == before.get_toc() == [[1, "Capítulo uno", 1], [2, "Sección", 2]]
        assert len(after[0].get_images()) == 1  # la página no se rasterizó a una imagen única
        assert after[0].get_text("words")  # y sigue habiendo palabras seleccionables


def test_a_transparent_image_stays_intact_and_the_pdf_is_valid(env: RealEnv) -> None:
    path = env.work / "transparente.pdf"
    base = Image.open(io.BytesIO(photo_jpeg(size=(1200, 900)))).convert("RGBA")
    alpha = Image.new("L", base.size, 0)
    alpha.paste(255, (200, 150, 1000, 750))  # fuera de la ventana todo queda transparente
    base.putalpha(alpha)
    buffer = io.BytesIO()
    base.save(buffer, format="PNG")
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.draw_rect(page.rect, color=None, fill=(1, 1, 0.6))  # fondo amarillo bajo la imagen
    page.insert_image(pymupdf.Rect(40, 60, 340, 285), stream=buffer.getvalue())
    doc.save(str(path))
    doc.close()
    result = run(env, path, CompressionLevel.HIGH)
    with pymupdf.open(str(result.output_path)) as out:
        assert out.page_count == 1
        assert out[0].get_images(full=True)[0][1] != 0  # conserva su máscara de transparencia
    assert mean_abs_diff(render(path), render(result.output_path)) < 2.0  # sin fondos negros
    pixmap = render(result.output_path, dpi=72)
    corner = pixmap.pixel(45, 65)  # esquina transparente de la imagen: se ve el fondo amarillo
    assert corner[0] > 200 and corner[1] > 200 and corner[2] < 200


def test_a_text_only_pdf_stays_valid_and_a_second_pass_cannot_shrink_it(env: RealEnv) -> None:
    source = make_text_pdf(env.work / "texto.pdf", pages=3)
    first = run(env, source, CompressionLevel.HIGH, "primera.pdf")
    with pymupdf.open(str(first.output_path)) as out:
        assert out.page_count == 3 and "PAGINA-01" in out[0].get_text()
    # Ya optimizado: el segundo intento no puede bajar de peso y entrega una copia fiel.
    second = run(env, first.output_path, CompressionLevel.HIGH, "segunda.pdf")
    assert not second.was_reduced
    assert second.bytes_saved == 0 and second.reduction_percent == 0.0
    assert second.final_bytes == second.original_bytes
    assert second.output_path.read_bytes() == first.output_path.read_bytes()
    with pymupdf.open(str(second.output_path)) as out:
        assert out.page_count == 3 and "PAGINA-03" in out[2].get_text()
    env.assert_clean()

def test_the_result_is_never_heavier_than_the_original(env: RealEnv) -> None:
    sources = [
        make_text_pdf(env.work / "a.pdf", pages=1),
        make_photo_pdf(env.work / "b.pdf", pages=1),
    ]
    for source in sources:
        for level in CompressionLevel:
            result = run(env, source, level, f"{source.stem}-{level.value}.pdf")
            assert result.final_bytes <= result.original_bytes


# --- progreso, validación y cancelación ------------------------------------------------------


def test_progress_covers_the_stages_and_never_goes_backwards(env: RealEnv) -> None:
    source = make_photo_pdf(env.work / "fotos.pdf", pages=2)
    recorder = ProgressRecorder()
    env.compress.execute(CompressRequest(source, env.work / "p.pdf"), recorder, env.token())
    percents = [update.percent for update in recorder.updates]
    assert percents == sorted(percents) and percents[-1] == 100
    stages = [update.stage for update in recorder.updates]
    assert any("Analizando" in stage for stage in stages)
    assert any("Optimizando imágenes" in stage for stage in stages)
    assert any("Guardando" in stage for stage in stages)


@pytest.mark.parametrize("stage_word", ["Analizando", "Optimizando", "Guardando"])
def test_cancelling_in_any_stage_leaves_no_output_and_no_temporaries(
    env: RealEnv, stage_word: str
) -> None:
    source = make_photo_pdf(env.work / "fotos.pdf", pages=2)
    before = env.listing()
    token = ThreadingCancellationToken()

    def progress(update: ProgressUpdate) -> None:
        if stage_word in update.stage:
            token.cancel()

    destination = env.work / "cancelado.pdf"
    with pytest.raises(OperationCancelledError):
        env.compress.execute(CompressRequest(source, destination), progress, token)
    assert not destination.exists()
    assert env.listing() == before
    env.assert_clean()


def test_an_already_cancelled_token_stops_before_writing(env: RealEnv) -> None:
    source = make_photo_pdf(env.work / "fotos.pdf", pages=1)
    token = ThreadingCancellationToken()
    token.cancel()
    with pytest.raises(OperationCancelledError):
        env.compress.execute(CompressRequest(source, env.work / "x.pdf"), ProgressRecorder(), token)
    assert not (env.work / "x.pdf").exists()
    env.assert_clean()


def test_destination_rules_protect_the_original_and_existing_files(env: RealEnv) -> None:
    source = make_photo_pdf(env.work / "fotos.pdf", pages=1)
    before = sha256(source)
    with pytest.raises(DestinationIsSourceError):
        env.compress.execute(CompressRequest(source, source), ProgressRecorder(), env.token())
    existing = env.work / "existe.pdf"
    existing.write_bytes(b"x")
    with pytest.raises(DestinationExistsError):
        run(env, source, CompressionLevel.MEDIUM, "existe.pdf")
    assert existing.read_bytes() == b"x" and sha256(source) == before
    result = run(env, source, CompressionLevel.MEDIUM, "existe.pdf", overwrite=True)
    assert result.output_path == existing and existing.read_bytes() != b"x"
    env.assert_clean()


def test_the_level_can_be_given_by_name_and_invalid_levels_are_rejected(env: RealEnv) -> None:
    source = make_photo_pdf(env.work / "fotos.pdf", pages=1)
    assert run(env, source, "HIGH").was_reduced
    with pytest.raises(InvalidCompressionLevelError):
        run(env, source, "ULTRA", "otro.pdf")
    assert not (env.work / "otro.pdf").exists()
    env.assert_clean()


# --- compresión personalizada (forzada) ------------------------------------------------------------


def flat_graphic_png(size: tuple[int, int] = (1600, 1200)) -> bytes:
    """Captura de pantalla sintética: fondo blanco con bloques de color y líneas (gráfico plano)."""
    from PIL import ImageDraw

    rng = random.Random(7)
    image = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(image)
    for _ in range(500):
        x, y = rng.randrange(size[0] - 60), rng.randrange(size[1] - 40)
        color = (rng.randrange(256), rng.randrange(256), rng.randrange(256))
        draw.rectangle((x, y, x + rng.randrange(8, 60), y + rng.randrange(4, 40)), fill=color)
    for line in range(0, size[1], 24):
        draw.line((0, line, size[0], line), fill=(30, 30, 30), width=1)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def make_mixed_pdf(path: Path) -> Path:
    """Foto + captura plana, con texto seleccionable e índice."""
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 40), "TEXTO-SELECCIONABLE-01", fontsize=14)
    page.insert_image(pymupdf.Rect(40, 60, 540, 335), stream=photo_jpeg(seed=3))
    page.insert_image(pymupdf.Rect(40, 360, 540, 735), stream=flat_graphic_png())
    second = doc.new_page(width=595, height=842)
    second.insert_text((72, 40), "TEXTO-SELECCIONABLE-02", fontsize=14)
    doc.set_toc([[1, "Capítulo uno", 1], [1, "Capítulo dos", 2]])
    doc.save(str(path))
    doc.close()
    return path


def custom(env: RealEnv, source: Path, strength: int, name: str) -> CompressionResult:
    request = CompressRequest(source, env.work / name, custom_strength=strength)
    return env.compress.execute(request, ProgressRecorder(), env.token())


def test_extreme_custom_also_shrinks_flat_graphics_and_beats_high(env: RealEnv) -> None:
    source = make_mixed_pdf(env.work / "mixto.pdf")
    high = run(env, source, CompressionLevel.HIGH, "maxima.pdf")
    extreme = custom(env, source, 100, "extrema.pdf")
    assert extreme.was_reduced
    assert extreme.final_bytes <= high.final_bytes
    assert extreme.final_bytes < high.final_bytes  # la captura plana solo la toca el modo forzado
    assert (1600, 1200) in image_sizes(high.output_path)  # HIGH deja el gráfico plano como estaba
    assert all(w < 1600 for w, _h in image_sizes(extreme.output_path))
    with pymupdf.open(str(source)) as before, pymupdf.open(str(extreme.output_path)) as after:
        assert after.page_count == 2
        assert after.get_toc() == before.get_toc()
        for index in range(2):
            assert after[index].get_text().strip() == before[index].get_text().strip()
        assert "TEXTO-SELECCIONABLE-01" in after[0].get_text()


def test_a_soft_custom_strength_does_not_force_flat_graphics(env: RealEnv) -> None:
    source = make_mixed_pdf(env.work / "mixto.pdf")
    soft = custom(env, source, 20, "suave.pdf")
    assert (1600, 1200) in image_sizes(soft.output_path)  # por debajo del umbral agresivo


def test_custom_quality_gets_lower_as_strength_goes_up(env: RealEnv) -> None:
    source = make_photo_pdf(env.work / "fotos.pdf", pages=1)
    sizes = [custom(env, source, s, f"c{s}.pdf").final_bytes for s in (10, 50, 100)]
    assert sizes[0] >= sizes[1] >= sizes[2] and sizes[0] > sizes[2]


def test_custom_never_makes_a_text_only_pdf_heavier(env: RealEnv) -> None:
    source = make_text_pdf(env.work / "texto.pdf", pages=2)
    first = custom(env, source, 100, "primera.pdf")
    second = custom(env, first.output_path, 100, "segunda.pdf")
    assert first.final_bytes <= first.original_bytes
    assert not second.was_reduced and second.output_path.read_bytes() == first.output_path.read_bytes()
    with pymupdf.open(str(second.output_path)) as out:
        assert "PAGINA-01" in out[0].get_text()
    env.assert_clean()


def test_forced_mode_converts_cmyk_images_to_rgb_and_normal_levels_leave_them(env: RealEnv) -> None:
    path = env.work / "cmyk.pdf"
    buffer = io.BytesIO()
    Image.open(io.BytesIO(photo_jpeg())).convert("CMYK").save(buffer, format="JPEG", quality=95)
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_image(PHOTO_RECT, stream=buffer.getvalue())
    doc.save(str(path))
    doc.close()
    forced = custom(env, path, 100, "forzada.pdf")
    assert forced.was_reduced
    with pymupdf.open(str(forced.output_path)) as out:
        xref = out[0].get_images(full=True)[0][0]
        assert pymupdf.Pixmap(out, xref).n == 3  # ahora es RGB
        assert out[0].get_images(full=True)[0][5] == "DeviceRGB"
    assert mean_abs_diff(render(path), render(forced.output_path)) < 40.0
    normal = run(env, path, CompressionLevel.HIGH, "normal.pdf")
    with pymupdf.open(str(normal.output_path)) as out:
        assert pymupdf.Pixmap(out, out[0].get_images(full=True)[0][0]).n == 4  # CMYK intacto


def test_forced_mode_keeps_the_mask_and_never_paints_black_backgrounds(env: RealEnv) -> None:
    path = env.work / "sello.pdf"
    base = Image.open(io.BytesIO(photo_jpeg(size=(1200, 900)))).convert("RGBA")
    alpha = Image.new("L", base.size, 0)
    alpha.paste(255, (200, 150, 1000, 750))
    base.putalpha(alpha)
    buffer = io.BytesIO()
    base.save(buffer, format="PNG")
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.draw_rect(page.rect, color=None, fill=(1, 1, 0.6))
    page.insert_image(pymupdf.Rect(40, 60, 340, 285), stream=buffer.getvalue())
    doc.save(str(path))
    doc.close()
    result = custom(env, path, 100, "sello-comprimido.pdf")
    with pymupdf.open(str(result.output_path)) as out:
        item = out[0].get_images(full=True)[0]
        assert item[1] != 0  # la máscara sigue ahí
        assert (item[2], item[3]) == (1200, 900)  # y las dimensiones no cambian
    corner = render(result.output_path, dpi=72).pixel(45, 65)
    assert corner[0] > 200 and corner[1] > 200 and corner[2] < 200  # se ve el fondo amarillo
    assert mean_abs_diff(render(path), render(result.output_path)) < 12.0
    assert result.final_bytes <= result.original_bytes


def test_custom_strength_is_validated_before_writing(env: RealEnv) -> None:
    from domain.errors import InvalidCompressionStrengthError

    source = make_photo_pdf(env.work / "fotos.pdf", pages=1)
    for bad in (0, 101, "50"):
        with pytest.raises(InvalidCompressionStrengthError):
            env.compress.execute(
                CompressRequest(source, env.work / "x.pdf", custom_strength=bad),
                ProgressRecorder(),
                env.token(),
            )
    assert not (env.work / "x.pdf").exists()
    env.assert_clean()


# --- estimación real (sin temporales) -----------------------------------------------------------


def test_the_estimate_matches_the_real_compression_and_leaves_no_temporaries(env: RealEnv) -> None:
    from application.use_cases.estimate_compression import EstimateRequest

    source = make_mixed_pdf(env.work / "mixto.pdf")
    listing = env.listing()
    for level in CompressionLevel:
        estimate = env.estimate.execute(EstimateRequest(source, level), env.token())
        real = run(env, source, level, f"real-{level.value}.pdf")
        assert estimate.original_bytes == real.original_bytes == source.stat().st_size
        assert abs(estimate.estimated_bytes - real.final_bytes) <= 64  # mismo trabajo, mismo peso
        assert estimate.reduced == real.was_reduced
        env.assert_clean()
    forced = env.estimate.execute(EstimateRequest(source, custom_strength=100), env.token())
    assert abs(forced.estimated_bytes - custom(env, source, 100, "real-c.pdf").final_bytes) <= 64
    assert sha256(source) == listing["mixto.pdf"]
    env.assert_clean()


def test_estimates_after_cancel_and_after_error_leave_nothing(
    env: RealEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    from application.use_cases.estimate_compression import EstimateRequest
    from domain.errors import UnexpectedError
    from tests.support.fakes import CountdownToken

    source = make_photo_pdf(env.work / "fotos.pdf", pages=2)
    for k in (1, 3, 6):
        with pytest.raises(OperationCancelledError):
            env.estimate.execute(EstimateRequest(source), CountdownToken(k))
        env.assert_clean()

    def boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError("fallo")

    monkeypatch.setattr(env.engine, "compress", boom)
    with pytest.raises(UnexpectedError):
        env.estimate.execute(EstimateRequest(source), env.token())
    env.assert_clean()


def test_many_slider_positions_accumulate_no_files(env: RealEnv) -> None:
    from application.use_cases.estimate_compression import EstimateRequest

    source = make_photo_pdf(env.work / "fotos.pdf", pages=1)
    sizes = [
        env.estimate.execute(EstimateRequest(source, custom_strength=s), env.token()).estimated_bytes
        for s in range(10, 101, 15)
    ]
    assert sizes == sorted(sizes, reverse=True)
    env.assert_clean()


def test_target_search_with_the_real_engine_finds_the_smallest_fitting_strength(env: RealEnv) -> None:
    from application.use_cases.estimate_compression import EstimateRequest, TargetRequest
    from domain.compression import TargetSearchStatus

    source = make_photo_pdf(env.work / "fotos.pdf", pages=2)

    def size(strength: int) -> int:
        return env.estimate.execute(
            EstimateRequest(source, custom_strength=strength), env.token()
        ).estimated_bytes

    minimum, soft = size(100), size(1)
    target = (minimum + soft) // 2
    result = env.find_target.execute(TargetRequest(source, target), env.token())
    assert result.status is TargetSearchStatus.FOUND and result.strength is not None
    assert result.estimate.estimated_bytes <= target
    if result.strength > 1:
        assert size(result.strength - 1) > target
    env.assert_clean()
    tiny = env.find_target.execute(TargetRequest(source, 1024), env.token())
    assert tiny.status is TargetSearchStatus.UNREACHABLE
    assert tiny.estimate.estimated_bytes == minimum
    fits = env.find_target.execute(TargetRequest(source, source.stat().st_size), env.token())
    assert fits.status is TargetSearchStatus.ALREADY_FITS
    env.assert_clean()
