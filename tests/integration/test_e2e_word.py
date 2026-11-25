"""Extremo a extremo: conversión a Word en modos DISABLED, AUTO y FORCE_OCR (24.2).

Sin Tesseract, AUTO y FORCE_OCR sobre un PDF escaneado terminan en ``OcrUnavailableError``
sin escribir nada; esa rama se prueba siempre. La rama con OCR real lleva el marcador
``requires_tesseract`` y se omite con motivo si el binario no está instalado.
"""
from __future__ import annotations

import re
import zipfile
from pathlib import Path

import pymupdf
import pytest

from application.use_cases.common import ResultNotice
from application.use_cases.convert_to_word import WordRequest
from domain.errors import OcrUnavailableError
from domain.ocr_selection import OcrMode
from tests.integration.conftest import EnvFactory, ProgressRecorder, RealEnv, sha256
from tests.support import pdf_factory as factory

pytestmark = pytest.mark.integration


def docx_text(path: Path) -> str:
    with zipfile.ZipFile(path) as archive:
        xml = archive.read("word/document.xml").decode("utf-8")
    return " ".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", xml))


def page_markers(path: Path) -> list[str]:
    return sorted(set(re.findall(r"PAGINA-\d\d", docx_text(path))))


def scanned_with_text_pdf(path: Path, pages: int = 2) -> Path:
    """Páginas solo-imagen con un texto grande y legible dibujado (para OCR real)."""
    doc = pymupdf.open()
    for number in range(1, pages + 1):
        drawing = pymupdf.open()
        canvas = drawing.new_page(width=595, height=300)
        canvas.insert_text((40, 150), f"Hola mundo {number}", fontsize=40)
        png = canvas.get_pixmap(dpi=200).tobytes("png")
        drawing.close()
        page = doc.new_page(width=595, height=300)
        page.insert_image(page.rect, stream=png)
    doc.save(str(path))
    doc.close()
    return path


# --- Sin OCR -----------------------------------------------------------------------------------


def test_text_pdf_converts_in_auto_without_needing_ocr(env: RealEnv) -> None:
    source = factory.make_text_pdf(env.work / "informe ñ.pdf", pages=3)
    before = sha256(source)
    dest = env.work / "informe ñ.docx"
    recorder = ProgressRecorder()
    result = env.word.execute(WordRequest(source, dest), recorder, env.token())
    assert result.outputs == (dest,) and result.page_counts == (3,)
    assert page_markers(dest) == ["PAGINA-01", "PAGINA-02", "PAGINA-03"]
    assert result.notices == ()
    assert recorder.updates[-1].percent == 100
    # El 100 % llega solo al final, cuando el .docx ya está guardado y confirmado.
    assert max(u.percent for u in recorder.updates[:-1]) <= 99
    assert sha256(source) == before
    env.assert_clean()


def test_partial_range_contains_only_those_pages(env: RealEnv) -> None:
    source = factory.make_text_pdf(env.work / "diez.pdf", pages=10)
    dest = env.work / "rango.docx"
    result = env.word.execute(WordRequest(source, dest, range_text="3-5, 9"), ProgressRecorder(), env.token())
    assert result.page_counts == (4,)
    assert page_markers(dest) == ["PAGINA-03", "PAGINA-04", "PAGINA-05", "PAGINA-09"]
    env.assert_clean()


def test_scanned_pdf_with_disabled_mode_converts_with_notice(env: RealEnv) -> None:
    source = factory.make_scanned_pdf(env.work / "escaneo.pdf", pages=2)
    dest = env.work / "escaneo.docx"
    result = env.word.execute(WordRequest(source, dest, mode=OcrMode.DISABLED), ProgressRecorder(), env.token())
    assert dest.is_file() and zipfile.is_zipfile(dest)
    assert result.notices == (ResultNotice.SCANNED_PAGES_MAY_BE_IMAGES,)
    env.assert_clean()


def test_continue_without_ocr_marks_the_result(env: RealEnv) -> None:
    source = factory.make_scanned_pdf(env.work / "escaneo.pdf", pages=1)
    dest = env.work / "escaneo.docx"
    request = WordRequest(source, dest, mode=OcrMode.AUTO, completed_without_ocr=True)
    result = env.word.execute(request, ProgressRecorder(), env.token())
    assert dest.is_file()
    assert result.notices == (ResultNotice.COMPLETED_WITHOUT_OCR,)
    env.assert_clean()


@pytest.mark.parametrize("mode", [OcrMode.AUTO, OcrMode.FORCE_OCR])
def test_ocr_modes_without_tesseract_write_nothing(env: RealEnv, mode: OcrMode) -> None:
    source = factory.make_scanned_pdf(env.work / "escaneo.pdf", pages=2)
    before = env.listing()
    with pytest.raises(OcrUnavailableError):
        env.word.execute(WordRequest(source, env.work / "escaneo.docx", mode=mode), ProgressRecorder(), env.token())
    assert env.listing() == before
    env.assert_clean()


def test_force_ocr_on_text_pdf_without_tesseract_also_fails_cleanly(env: RealEnv) -> None:
    source = factory.make_text_pdf(env.work / "texto.pdf", pages=2)
    with pytest.raises(OcrUnavailableError):
        env.word.execute(
            WordRequest(source, env.work / "texto.docx", mode=OcrMode.FORCE_OCR), ProgressRecorder(), env.token()
        )
    assert not (env.work / "texto.docx").exists()
    env.assert_clean()


# --- Con OCR real ------------------------------------------------------------------------------


@pytest.mark.requires_tesseract
@pytest.mark.parametrize("mode", [OcrMode.AUTO, OcrMode.FORCE_OCR])
def test_scanned_pdf_with_real_ocr_has_recognized_text(make_env: EnvFactory, mode: OcrMode) -> None:
    env = make_env(with_tesseract=True)
    source = scanned_with_text_pdf(env.work / "escaneo ñ.pdf", pages=2)
    before = sha256(source)
    dest = env.work / "reconocido.docx"
    result = env.word.execute(WordRequest(source, dest, mode=mode), ProgressRecorder(), env.token())
    assert result.notices == ()
    text = docx_text(dest)
    assert "Hola" in text and "mundo" in text
    assert sha256(source) == before
    env.assert_clean()  # el PDF temporal de OCR y el PNG temporal se eliminaron


def media_files(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as archive:
        return [name for name in archive.namelist() if name.startswith("word/media/")]


@pytest.mark.requires_tesseract
def test_mixed_native_and_scanned_pdf_keeps_both_pages(make_env: EnvFactory) -> None:
    env = make_env(with_tesseract=True)
    native = env.work / "nativa.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 100), "PAGINA-01 texto nativo", fontsize=18)
    page.insert_image(pymupdf.Rect(72, 150, 272, 350), stream=factory.scan_image_bytes())
    doc.save(str(native))
    doc.close()
    scanned = scanned_with_text_pdf(env.work / "escaneada.pdf", pages=1)
    source = env.work / "mixto.pdf"
    with pymupdf.open() as merged:
        for part in (native, scanned):
            with pymupdf.open(str(part)) as piece:
                merged.insert_pdf(piece)
        merged.save(str(source))
    dest = env.work / "mixto.docx"
    result = env.word.execute(WordRequest(source, dest), ProgressRecorder(), env.token())
    assert result.page_counts == (2,)
    text = docx_text(dest)
    assert "PAGINA-01" in text and "texto nativo" in text  # la página nativa conserva su texto
    assert "Hola" in text and "mundo" in text  # la escaneada llega por OCR
    assert len(media_files(dest)) == 1  # solo la imagen de la página nativa; la del escaneo se quitó
    env.assert_clean()


@pytest.mark.requires_tesseract
def test_real_ocr_with_partial_range(make_env: EnvFactory) -> None:
    env = make_env(with_tesseract=True)
    source = scanned_with_text_pdf(env.work / "escaneo.pdf", pages=3)
    dest = env.work / "rango.docx"
    result = env.word.execute(WordRequest(source, dest, range_text="2"), ProgressRecorder(), env.token())
    assert result.page_counts == (1,)
    text = docx_text(dest)
    assert "2" in text and "Hola" in text
    env.assert_clean()
