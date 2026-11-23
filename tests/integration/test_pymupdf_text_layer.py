"""Integración de ``PyMuPdfAdapter.overlay_text_layer`` (19.7)."""
from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from application.cancellation import ThreadingCancellationToken
from application.ports.ocr_engine import OcrPageResult, OcrWord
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


def test_overlay_cancelled_writes_nothing(engine: PyMuPdfAdapter, folder: Path) -> None:
    source = factory.make_scanned_pdf(folder / "escaneado.pdf", pages=2)
    dest = folder / "buscable.pdf"
    with engine.open(source) as handle:
        with pytest.raises(OperationCancelledError):
            engine.overlay_text_layer(
                handle, {0: layer(0, *HOLA), 1: layer(1, *HOLA)}, dest, ignore, CountdownToken(1)
            )
    assert not dest.exists()
