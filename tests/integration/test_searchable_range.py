"""OCR real con rango: solo las páginas elegidas ganan texto; las demás pasan intactas."""
from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from application.use_cases.make_searchable import SearchableRequest
from tests.integration.conftest import EnvFactory, ProgressRecorder

pytestmark = [pytest.mark.integration, pytest.mark.requires_tesseract]

WORDS = ("Alfa", "Bravo", "Charlie")


def scanned_pdf(path: Path) -> Path:
    """Tres páginas solo-imagen, cada una con una palabra distinta grande."""
    doc = pymupdf.open()
    for word in WORDS:
        drawing = pymupdf.open()
        canvas = drawing.new_page(width=595, height=842)
        canvas.insert_text((80, 200), word, fontsize=60)
        png = canvas.get_pixmap(dpi=200).tobytes("png")
        drawing.close()
        page = doc.new_page(width=595, height=842)
        page.insert_image(page.rect, stream=png)
    doc.save(str(path))
    doc.close()
    return path


def test_range_applies_ocr_only_to_the_chosen_pages(make_env: EnvFactory) -> None:
    env = make_env(with_tesseract=True)
    source = scanned_pdf(env.work / "tres.pdf")
    dest = env.work / "tres (copiable).pdf"
    env.searchable.execute(
        SearchableRequest(source, dest, range_text="2"), ProgressRecorder(), env.token()
    )
    with pymupdf.open(str(dest)) as result, pymupdf.open(str(source)) as original:
        assert result.page_count == original.page_count == 3  # se conservan todas, en orden
        texts = [page.get_text().strip() for page in result]
        assert texts[0] == "" and texts[2] == ""  # fuera del rango: sin texto nuevo
        assert "Bravo" in texts[1]
        for index in (0, 2):  # y con la misma imagen que el original
            assert len(result[index].get_images()) == len(original[index].get_images()) == 1
    env.assert_clean()
