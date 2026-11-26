"""Integración de ``PyMuPdfAdapter.overlay_text_layer`` (19.7)."""
from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from application.cancellation import ThreadingCancellationToken
from application.ports.ocr_engine import OcrLine, OcrPageResult, OcrWord
from application.ports.pdf_engine import TextLayerStyle
from domain.errors import OperationCancelledError
from domain.ocr_geometry import BoundingBox
from domain.progress import ProgressUpdate
from infrastructure.pdf.pymupdf_adapter import PyMuPdfAdapter
from tests.support import pdf_factory as factory
from tests.support.fakes import CountdownToken

pytestmark = pytest.mark.integration

DPI = 300


def word(text: str, left: float, top: float, right: float, bottom: float) -> OcrWord:
    return OcrWord(text=text, box_px=BoundingBox(left=left, top=top, right=right, bottom=bottom))


def layer(index: int, *words: OcrWord) -> OcrPageResult:
    return OcrPageResult(page_index=index, dpi=DPI, words=words)


HOLA = (word("Hola", 300, 400, 700, 520), word("mundo", 760, 400, 1200, 520), word("niño", 300, 600, 700, 720))


def ignore(update: ProgressUpdate) -> None:
    return None


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    path = tmp_path / "Escaneos áéí ñandú"
    path.mkdir()
    return path


@pytest.fixture
def engine() -> PyMuPdfAdapter:
    return PyMuPdfAdapter()


def page_texts(path: Path) -> list[str]:
    with pymupdf.open(str(path)) as doc:
        return [page.get_text("text") for page in doc]


def apply(engine: PyMuPdfAdapter, source: Path, dest: Path, layers: dict[int, OcrPageResult]) -> None:
    with engine.open(source) as handle:
        engine.overlay_text_layer(handle, layers, dest, ignore, ThreadingCancellationToken())


def test_text_is_extractable_after_overlay(engine: PyMuPdfAdapter, folder: Path) -> None:
    source = factory.make_scanned_pdf(folder / "escaneado.pdf", pages=2)
    dest = folder / "buscable.pdf"
    assert page_texts(source) == ["", ""]
    apply(engine, source, dest, {0: layer(0, *HOLA)})
    texts = page_texts(dest)
    for expected in ("Hola", "mundo", "niño"):
        assert expected in texts[0]
    assert texts[1] == ""
    with pymupdf.open(str(dest)) as doc:
        assert doc.page_count == 2
        assert len(doc[0].get_images()) == 1  # la imagen original se conserva


def test_overlay_text_is_invisible_and_positioned_at_the_word_box(
    engine: PyMuPdfAdapter, folder: Path
) -> None:
    source = factory.make_scanned_pdf(folder / "escaneado.pdf", pages=1)
    dest = folder / "buscable.pdf"
    apply(engine, source, dest, {0: layer(0, word("Hola", 300, 400, 700, 520))})
    with pymupdf.open(str(dest)) as doc:
        page = doc[0]
        assert b" 3 Tr" in page.read_contents()  # render_mode=3: texto invisible
        found = [w for w in page.get_text("words") if w[4] == "Hola"]
        assert len(found) == 1
        x0, y0, x1, y1 = found[0][:4]
        expected_left, expected_right = 300 * 72 / DPI, 700 * 72 / DPI
        assert abs(x0 - expected_left) < 3
        assert abs(x1 - expected_right) < 6
        top, bottom = 400 * 72 / DPI, 520 * 72 / DPI
        assert top <= (y0 + y1) / 2 <= bottom  # el centro de la palabra cae dentro de su caja


def test_second_application_does_not_duplicate_text(engine: PyMuPdfAdapter, folder: Path) -> None:
    source = factory.make_scanned_pdf(folder / "escaneado.pdf", pages=1)
    first = folder / "uno.pdf"
    second = folder / "dos.pdf"
    apply(engine, source, first, {0: layer(0, *HOLA)})
    apply(engine, first, second, {0: layer(0, *HOLA)})
    assert page_texts(first) == page_texts(second)
    assert page_texts(second)[0].count("Hola") == 1


def test_same_handle_applied_twice_does_not_duplicate(engine: PyMuPdfAdapter, folder: Path) -> None:
    source = factory.make_scanned_pdf(folder / "escaneado.pdf", pages=1)
    first, second = folder / "uno.pdf", folder / "dos.pdf"
    with engine.open(source) as handle:
        token = ThreadingCancellationToken()
        engine.overlay_text_layer(handle, {0: layer(0, *HOLA)}, first, ignore, token)
        engine.overlay_text_layer(handle, {0: layer(0, *HOLA)}, second, ignore, token)
    assert page_texts(second)[0].count("Hola") == 1


def test_text_and_empty_pages_stay_unchanged(engine: PyMuPdfAdapter, folder: Path) -> None:
    text = factory.make_text_pdf(folder / "t.pdf", pages=1)
    scanned = factory.make_scanned_pdf(folder / "s.pdf", pages=1)
    empty = factory.make_empty_pdf(folder / "e.pdf", pages=1)
    mixed = folder / "mixto.pdf"
    engine.merge([text, scanned, empty], mixed, ignore, ThreadingCancellationToken())
    before = page_texts(mixed)
    result = folder / "buscable.pdf"
    apply(engine, mixed, result, {1: layer(1, *HOLA)})  # solo la página escaneada
    after = page_texts(result)
    assert after[0] == before[0]
    assert after[2] == before[2] == ""
    assert "Hola" in after[1] and before[1] == ""


def test_overlay_on_rotated_page_keeps_text_extractable(engine: PyMuPdfAdapter, folder: Path) -> None:
    source = folder / "girado.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_image(page.rect, stream=factory.scan_image_bytes())
    page.set_rotation(90)
    doc.save(str(source))
    doc.close()
    dest = folder / "buscable.pdf"
    apply(engine, source, dest, {0: layer(0, word("Hola", 300, 400, 700, 520))})
    with pymupdf.open(str(dest)) as result:
        assert result[0].rotation == 90
        assert "Hola" in result[0].get_text("text")


def test_overlay_sanitizes_unsupported_characters_and_skips_blank_words(
    engine: PyMuPdfAdapter, folder: Path
) -> None:
    source = factory.make_scanned_pdf(folder / "escaneado.pdf", pages=1)
    dest = folder / "buscable.pdf"
    words = (word("€uro", 300, 400, 700, 520), word("   ", 800, 400, 900, 520), word("ok", 300, 600, 500, 720))
    apply(engine, source, dest, {0: layer(0, *words)})
    text = page_texts(dest)[0]
    assert "ok" in text and "uro" in text


def _spans(page: pymupdf.Page) -> list[dict[str, object]]:
    blocks = page.get_text("dict")["blocks"]
    return [span for b in blocks if b["type"] == 0 for line in b["lines"] for span in line["spans"]]


def apply_visible(engine: PyMuPdfAdapter, source: Path, dest: Path, layers: dict[int, OcrPageResult]) -> None:
    with engine.open(source) as handle:
        engine.overlay_text_layer(
            handle, layers, dest, ignore, ThreadingCancellationToken(), TextLayerStyle.VISIBLE_REPLACING_IMAGE
        )


def test_visible_style_removes_images_and_writes_visible_black_text(
    engine: PyMuPdfAdapter, folder: Path
) -> None:
    source = factory.make_scanned_pdf(folder / "escaneado.pdf", pages=2)
    dest = folder / "visible.pdf"
    apply_visible(engine, source, dest, {0: layer(0, *HOLA)})
    with pymupdf.open(str(dest)) as doc:
        first, second = doc[0], doc[1]
        content = first.read_contents()
        assert first.get_image_info() == []
        assert b" 3 Tr" not in content  # ya no es texto invisible
        assert {span["color"] for span in _spans(first)} == {0}  # negro
        for expected in ("Hola", "mundo", "niño"):
            assert expected in first.get_text("text")
        # la página sin capa conserva su imagen
        assert len(second.get_image_info()) == 1
        # no hay cajas opacas: la página queda totalmente blanca salvo el texto negro
        pixmap = first.get_pixmap(dpi=36)
        assert min(pixmap.samples) < 128 and max(pixmap.samples) == 255
        assert pixmap.samples.count(255) > len(pixmap.samples) * 0.9


def test_visible_style_does_not_paint_opaque_boxes_over_vector_content(
    engine: PyMuPdfAdapter, folder: Path
) -> None:
    source = folder / "fondo.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=200, height=200)
    page.draw_rect(pymupdf.Rect(0, 0, 200, 200), color=None, fill=(0.5, 0.5, 0.5))
    page.insert_image(pymupdf.Rect(0, 0, 200, 200), stream=factory.scan_image_bytes())
    doc.save(str(source))
    doc.close()
    dest = folder / "visible.pdf"
    apply_visible(engine, source, dest, {0: layer(0, word("Hola", 10, 10, 60, 40))})
    with pymupdf.open(str(dest)) as result:
        assert result[0].get_image_info() == []
        pixmap = result[0].get_pixmap(dpi=36, clip=pymupdf.Rect(150, 150, 190, 190))
        assert set(pixmap.samples) == {127}  # el fondo gris vectorial sigue ahí, sin caja blanca


def test_visible_style_second_application_does_not_duplicate(engine: PyMuPdfAdapter, folder: Path) -> None:
    source = factory.make_scanned_pdf(folder / "escaneado.pdf", pages=1)
    first, second = folder / "uno.pdf", folder / "dos.pdf"
    apply_visible(engine, source, first, {0: layer(0, *HOLA)})
    apply_visible(engine, first, second, {0: layer(0, *HOLA)})
    assert page_texts(second)[0].count("Hola") == 1


@pytest.mark.parametrize("rotation", [90, 180, 270])
def test_visible_style_on_rotated_page_removes_image_and_keeps_text(
    engine: PyMuPdfAdapter, folder: Path, rotation: int
) -> None:
    source = folder / "girado.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_image(page.rect, stream=factory.scan_image_bytes())
    page.set_rotation(rotation)
    doc.save(str(source))
    doc.close()
    dest = folder / "visible.pdf"
    apply_visible(engine, source, dest, {0: layer(0, word("Hola", 300, 400, 700, 520))})
    with pymupdf.open(str(dest)) as result:
        assert result[0].rotation == rotation
        assert result[0].get_image_info() == []
        assert "Hola" in result[0].get_text("text")


def test_visible_style_leaves_other_pages_untouched(engine: PyMuPdfAdapter, folder: Path) -> None:
    text = factory.make_text_pdf(folder / "t.pdf", pages=1)
    scanned = factory.make_scanned_pdf(folder / "s.pdf", pages=1)
    mixed = folder / "mixto.pdf"
    engine.merge([text, scanned], mixed, ignore, ThreadingCancellationToken())
    before = page_texts(mixed)
    dest = folder / "visible.pdf"
    apply_visible(engine, mixed, dest, {1: layer(1, *HOLA)})
    after = page_texts(dest)
    assert after[0] == before[0]
    assert "Hola" in after[1]


def test_overlay_cancelled_writes_nothing(engine: PyMuPdfAdapter, folder: Path) -> None:
    source = factory.make_scanned_pdf(folder / "escaneado.pdf", pages=2)
    dest = folder / "buscable.pdf"
    with engine.open(source) as handle:
        with pytest.raises(OperationCancelledError):
            engine.overlay_text_layer(
                handle, {0: layer(0, *HOLA), 1: layer(1, *HOLA)}, dest, ignore, CountdownToken(1)
            )
    assert not dest.exists()


# --- Capa por líneas y páginas giradas -------------------------------------------------------

LINE_TEXT = "Ministerio de Educacion Nacional"
LINE_BOX = BoundingBox(left=300, top=400, right=1700, bottom=520)  # 72-408 pt de ancho, 96-124,8 pt de alto
LINE_EXPECTED_PT = (300 * 72 / DPI, 400 * 72 / DPI, 1700 * 72 / DPI, 520 * 72 / DPI)


def line_layer(lines: bool = True) -> OcrPageResult:
    words = tuple(
        OcrWord(text=part, box_px=LINE_BOX) for part in ("Ministerio", "de", "Educacion", "Nacional")
    )
    return OcrPageResult(
        page_index=0,
        dpi=DPI,
        words=words,
        lines=(OcrLine(text=LINE_TEXT, box_px=LINE_BOX),) if lines else (),
    )


def rotated_scan(path: Path, rotation: int) -> Path:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_image(page.rect, stream=factory.scan_image_bytes())
    page.set_rotation(rotation)
    doc.save(str(path))
    doc.close()
    return path


def ink_box(page: pymupdf.Page) -> tuple[int, int, int, int]:
    """Caja de los píxeles oscuros (x0, y0, x1, y1) de la página tal como se ve."""
    pixmap = page.get_pixmap(dpi=72)
    width, channels, samples = pixmap.width, pixmap.n, pixmap.samples
    xs: list[int] = []
    ys: list[int] = []
    for y in range(pixmap.height):
        for x in range(width):
            if samples[(y * width + x) * channels] < 128:
                xs.append(x)
                ys.append(y)
    assert xs, "la página no tiene tinta"
    return min(xs), min(ys), max(xs), max(ys)


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_visible_line_text_is_inside_its_box_and_not_clipped(
    engine: PyMuPdfAdapter, folder: Path, rotation: int
) -> None:
    source = rotated_scan(folder / "girado.pdf", rotation)
    dest = folder / "visible.pdf"
    apply_visible(engine, source, dest, {0: line_layer()})
    with pymupdf.open(str(dest)) as result:
        page = result[0]
        assert page.rotation == rotation and page.get_image_info() == []
        assert LINE_TEXT in " ".join(page.get_text("text").split())  # línea completa, con espacios
        left, top, right, bottom = LINE_EXPECTED_PT
        x0, y0, x1, y1 = ink_box(page)
        assert x0 >= left - 4 and x1 <= right + 4  # la tinta cabe en la caja (en horizontal)
        assert y0 >= top - 4 and y1 <= bottom + 4  # y en vertical
        assert (x1 - x0) >= 0.7 * (right - left)  # y ocupa la caja, no queda encogida
        assert x1 <= page.rect.width and y1 <= page.rect.height


def test_visible_style_writes_one_fragment_per_line_not_per_word(
    engine: PyMuPdfAdapter, folder: Path
) -> None:
    source = factory.make_scanned_pdf(folder / "escaneado.pdf", pages=1)
    dest = folder / "visible.pdf"
    apply_visible(engine, source, dest, {0: line_layer()})
    with pymupdf.open(str(dest)) as result:
        assert [span["text"] for span in _spans(result[0])] == [LINE_TEXT]


def test_visible_style_without_lines_falls_back_to_words(engine: PyMuPdfAdapter, folder: Path) -> None:
    source = factory.make_scanned_pdf(folder / "escaneado.pdf", pages=1)
    dest = folder / "visible.pdf"
    apply_visible(engine, source, dest, {0: line_layer(lines=False)})
    with pymupdf.open(str(dest)) as result:
        assert len(_spans(result[0])) == 4
        assert result[0].get_image_info() == []


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_invisible_style_stays_per_word_and_searchable(
    engine: PyMuPdfAdapter, folder: Path, rotation: int
) -> None:
    source = rotated_scan(folder / "girado.pdf", rotation)
    dest = folder / "buscable.pdf"
    apply(engine, source, dest, {0: line_layer()})
    with pymupdf.open(str(dest)) as result:
        page = result[0]
        assert len(page.get_images()) == 1  # la imagen se conserva
        assert b" 3 Tr" in page.read_contents()  # texto invisible
        assert page.search_for("Educacion")
        assert len(_spans(page)) == 4  # una escritura por palabra, no por línea