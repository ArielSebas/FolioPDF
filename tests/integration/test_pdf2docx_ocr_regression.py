"""Regresión: una captura de pantalla con ~500 palabras sueltas de OCR no debe colgar la conversión.

Medido en pdf2docx 0.5.13 con una página así (texto visible escrito palabra por palabra por
``overlay_text_layer``): con la detección de tablas sin bordes activa ``make_docx`` tardaba 69,5 s
por página; con ``parse_stream_table=False`` tarda 0,2 s. El umbral de la prueba es muy holgado
(15 s para dos páginas) para no fallar en equipos lentos; el ajuste concreto lo confirma
``tests/unit/infrastructure/test_pdf2docx_page_settings.py``.
"""
from __future__ import annotations

import random
import re
import time
import zipfile
from pathlib import Path

import pytest

from application.cancellation import ThreadingCancellationToken
from application.ports.ocr_engine import OcrPageResult, OcrWord
from application.ports.pdf_engine import TextLayerStyle
from domain.ocr_geometry import BoundingBox
from domain.progress import ProgressUpdate
from infrastructure.docx.pdf2docx_adapter import Pdf2DocxAdapter
from infrastructure.pdf.pymupdf_adapter import PyMuPdfAdapter
from tests.support import pdf_factory as factory

pytestmark = pytest.mark.integration

PAGES = 2
LINE_STEP_PX = 120  # a 300 ppp: da ~520 palabras por página, como una captura de escritorio
MAX_SECONDS = 15.0
COLUMNS_PX = ((60, 560), (620, 1700), (1760, 2420))  # lateral, centro y panel derecho


def _screenshot_like_layer(page_index: int, first_id: int) -> OcrPageResult:
    rnd = random.Random(7 + page_index)
    words: list[OcrWord] = []
    next_id = first_id
    y = 80
    while y < 3400:
        height = rnd.randint(14, 26)
        for left_edge, right_edge in COLUMNS_PX:
            x = left_edge
            while x < right_edge - 120:
                width = rnd.randint(40, 150)
                if x + width > right_edge:
                    break
                box = BoundingBox(left=x, top=y, right=x + width, bottom=y + height)
                words.append(OcrWord(f"w{next_id:05d}", box))
                next_id += 1
                x += width + rnd.randint(10, 22)
        y += LINE_STEP_PX
    return OcrPageResult(page_index=page_index, dpi=300, words=tuple(words))


def test_pages_with_hundreds_of_loose_ocr_words_convert_in_seconds(tmp_path: Path) -> None:
    scanned = factory.make_scanned_pdf(tmp_path / "capturas.pdf", pages=PAGES)
    layers: dict[int, OcrPageResult] = {}
    first_id = 0
    for index in range(PAGES):
        layers[index] = _screenshot_like_layer(index, first_id)
        first_id += len(layers[index].words)
    words_per_page = [len(layer.words) for layer in layers.values()]
    assert all(400 <= count <= 700 for count in words_per_page)  # el caso que colgaba

    token = ThreadingCancellationToken()
    engine = PyMuPdfAdapter()
    overlay = tmp_path / "con_ocr.pdf"
    with engine.open(scanned) as doc:
        engine.overlay_text_layer(
            doc, layers, overlay, lambda update: None, token, TextLayerStyle.VISIBLE_REPLACING_IMAGE
        )

    dest = tmp_path / "salida.docx"
    updates: list[ProgressUpdate] = []
    started = time.perf_counter()
    Pdf2DocxAdapter().convert(
        overlay, dest, list(range(PAGES)), updates.append, token, frozenset(layers)
    )
    elapsed = time.perf_counter() - started

    assert elapsed < MAX_SECONDS, f"la conversión tardó {elapsed:.1f} s"
    with zipfile.ZipFile(dest) as archive:
        xml = archive.read("word/document.xml").decode("utf-8")
    found = set(re.findall(r"w\d{5}", " ".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", xml))))
    expected = {word.text for layer in layers.values() for word in layer.words}
    assert found == expected  # no se pierde ni una palabra reconocida
    assert updates[-1].done_units == updates[-1].total_units
