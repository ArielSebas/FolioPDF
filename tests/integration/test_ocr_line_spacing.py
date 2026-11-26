"""OCR real: el .docx conserva espacios normales entre palabras y el PDF buscable sigue igual.

Antes de agrupar por líneas, ``pdf2docx`` unía las palabras del OCR ("MinisteriodeEducación").
"""
from __future__ import annotations

import pymupdf
import pytest
from docx import Document

from application.use_cases.convert_to_word import WordRequest
from application.use_cases.make_searchable import SearchableRequest
from tests.integration.conftest import EnvFactory, ProgressRecorder
from pathlib import Path

pytestmark = [pytest.mark.integration, pytest.mark.requires_tesseract]

LINES = (
    "Ministerio de Educación Nacional",
    "República de Colombia secretaría de educación municipal",
    "Certificado de estudios número 12345 expedido en Bogotá",
)
GLUED = ("Ministeriode", "deEducación", "Colombiasecretaría", "estudiosnúmero", "expedidoen")


def scanned_lines_pdf(path: Path) -> Path:
    """Una página solo-imagen con varias líneas de varias palabras (para OCR real)."""
    drawing = pymupdf.open()
    canvas = drawing.new_page(width=595, height=842)
    for number, text in enumerate(LINES):
        canvas.insert_text((60, 120 + number * 60), text, fontsize=22)
    png = canvas.get_pixmap(dpi=300).tobytes("png")
    drawing.close()
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_image(page.rect, stream=png)
    doc.save(str(path))
    doc.close()
    return path


def docx_paragraph_text(path: Path) -> str:
    document = Document(str(path))
    return "\n".join(paragraph.text for paragraph in document.paragraphs)


def squeeze(text: str) -> str:
    return " ".join(text.split())


def test_docx_keeps_normal_spaces_between_ocr_words(make_env: EnvFactory) -> None:
    env = make_env(with_tesseract=True)
    source = scanned_lines_pdf(env.work / "escaneo con líneas.pdf")
    dest = env.work / "lineas.docx"
    env.word.execute(WordRequest(source, dest), ProgressRecorder(), env.token())
    raw = docx_paragraph_text(dest)
    text = squeeze(raw)
    assert "\t" not in raw
    for glued in GLUED:
        assert glued.lower() not in text.lower()
    # Cada frase conserva sus espacios (se comparan sin mayúsculas: el OCR puede variarlas).
    lowered = text.lower()
    for phrase in ("ministerio de educación", "república de colombia", "certificado de estudios"):
        assert phrase in lowered
    env.assert_clean()


def test_searchable_pdf_stays_invisible_and_searchable(make_env: EnvFactory) -> None:
    env = make_env(with_tesseract=True)
    source = scanned_lines_pdf(env.work / "escaneo con líneas.pdf")
    dest = env.work / "buscable.pdf"
    env.searchable.execute(SearchableRequest(source, dest), ProgressRecorder(), env.token())
    with pymupdf.open(str(dest)) as result:
        page = result[0]
        assert len(page.get_images()) == 1  # la imagen del escaneo se conserva
        assert b" 3 Tr" in page.read_contents()  # texto invisible
        assert page.search_for("Ministerio")
        assert page.search_for("Educación")
        assert page.search_for("12345")
    env.assert_clean()
