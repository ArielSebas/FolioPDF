"""PDF a Word con una página escaneada conservada como imagen (Tesseract real).

PDF mixto: 1 página nativa, 1 escaneada con OCR y 1 escaneada marcada ``keep_as_image``
(por ejemplo, una cédula). La tercera no pasa por Tesseract y llega al .docx como imagen.
"""
from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pymupdf
import pytest
from docx import Document
from PIL import Image

from application.use_cases.common import ResultNotice
from application.use_cases.convert_to_word import WordRequest
from tests.integration.conftest import EnvFactory, ProgressRecorder, sha256

pytestmark = [pytest.mark.integration, pytest.mark.requires_tesseract]

OCR_LINES = (
    "Ministerio de Educación Nacional",
    "Certificado de estudios número 12345 expedido en Bogotá",
)
ID_CARD_TEXT = "CEDULA SECRETA 99887766"


def render_png(lines: tuple[str, ...], fontsize: float, dpi: int = 300) -> bytes:
    drawing = pymupdf.open()
    canvas = drawing.new_page(width=595, height=842)
    for number, text in enumerate(lines):
        canvas.insert_text((60, 120 + number * 70), text, fontsize=fontsize)
    png = bytes(canvas.get_pixmap(dpi=dpi).tobytes("png"))
    drawing.close()
    return png


def mixed_pdf(path: Path) -> tuple[Path, bytes]:
    """Devuelve el PDF y los bytes PNG de la imagen de la página 3."""
    card_png = render_png((ID_CARD_TEXT,), 30)
    doc = pymupdf.open()
    native = doc.new_page(width=595, height=842)
    native.insert_text((72, 100), "PAGINA-01 texto nativo", fontsize=18)
    scanned = doc.new_page(width=595, height=842)
    scanned.insert_image(scanned.rect, stream=render_png(OCR_LINES, 22))
    card = doc.new_page(width=595, height=842)
    card.insert_image(card.rect, stream=card_png)
    doc.save(str(path))
    doc.close()
    return path, card_png


def paragraphs(path: Path) -> str:
    return "\n".join(paragraph.text for paragraph in Document(str(path)).paragraphs)


def media(path: Path) -> list[bytes]:
    with zipfile.ZipFile(path) as archive:
        return [archive.read(name) for name in archive.namelist() if name.startswith("word/media/")]


def test_mixed_pdf_ocr_page_is_text_and_kept_page_stays_as_embedded_image(
    make_env: EnvFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = make_env(with_tesseract=True)
    source, card_png = mixed_pdf(env.work / "mixto cédula ñ.pdf")
    before = sha256(source)
    recognized: list[int] = []
    original = env.ocr.recognize_page

    def spy(png: bytes, page_index: int, *args: object, **kwargs: object):  # type: ignore[no-untyped-def]
        recognized.append(page_index)
        return original(png, page_index, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(env.ocr, "recognize_page", spy)
    dest = env.work / "mixto.docx"
    result = env.word.execute(
        WordRequest(source, dest, keep_as_image=frozenset({2})), ProgressRecorder(), env.token()
    )
    assert result.page_counts == (3,)
    assert result.notices == ()  # decisión explícita: sin aviso de "páginas sin texto"
    assert recognized == [1]  # Tesseract solo vio la página 2

    text = paragraphs(dest)
    squeezed = " ".join(text.split())
    assert "PAGINA-01 texto nativo" in squeezed  # la nativa conserva su texto
    lowered = squeezed.lower()
    assert "ministerio de educación nacional" in lowered  # la OCR conserva espacios normales
    assert "certificado de estudios" in lowered
    for glued in ("Ministeriode", "deEducación", "estudiosnúmero"):
        assert glued.lower() not in lowered
    assert "cedula" not in lowered and "99887766" not in lowered  # la cédula no se reconoció

    images = media(dest)
    assert len(images) == 1  # solo la imagen de la página conservada
    embedded = Image.open(io.BytesIO(images[0]))
    original_image = Image.open(io.BytesIO(card_png))
    assert embedded.size == original_image.size  # es la imagen real, sin reducir ni reconstruir
    gray = embedded.convert("L")
    assert gray.getextrema()[0] < 100  # tiene tinta: no es una página en blanco
    assert sha256(source) == before
    env.assert_clean()


def test_keeping_every_scanned_page_as_image_needs_no_tesseract(make_env: EnvFactory) -> None:
    env = make_env()  # sin Tesseract configurado
    source, _ = mixed_pdf(env.work / "mixto.pdf")
    dest = env.work / "mixto.docx"
    result = env.word.execute(
        WordRequest(source, dest, keep_as_image=frozenset({1, 2})), ProgressRecorder(), env.token()
    )
    assert result.notices == () and result.page_counts == (3,)
    assert ResultNotice.SCANNED_PAGES_MAY_BE_IMAGES not in result.notices
    assert "PAGINA-01 texto nativo" in " ".join(paragraphs(dest).split())
    assert len(media(dest)) == 2  # las dos escaneadas quedan como imagen
    env.assert_clean()
