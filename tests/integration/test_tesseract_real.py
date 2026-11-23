"""OCR con el binario real de Tesseract (20.6).

Se omite con un motivo claro si no hay binario o faltan los datos ``spa``/``eng``. Busca el
binario en ``FOLIO_TESSERACT``/``FOLIO_TESSDATA``, en ``third_party/tesseract`` y en el ``PATH``.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

import pymupdf
import pytest

from application.cancellation import ThreadingCancellationToken
from application.ports.ocr_engine import OcrUnavailableReason
from domain.config import AppConfig
from infrastructure.files.atomic_file_store import AtomicFileStore
from infrastructure.ocr.tesseract_adapter import TesseractOcrAdapter
from infrastructure.process.subprocess_runner import SubprocessRunner
from infrastructure.system.clock import SystemClock, SystemSleeper

pytestmark = [pytest.mark.integration, pytest.mark.requires_tesseract]

REPO_ROOT = Path(__file__).resolve().parents[2]
DPI = 300


def locate() -> tuple[Path, Path] | str:
    """Devuelve ``(binario, tessdata)`` o el motivo por el que no se puede ejecutar."""
    candidates: list[Path] = []
    if os.environ.get("FOLIO_TESSERACT"):
        candidates.append(Path(os.environ["FOLIO_TESSERACT"]))
    candidates.extend((REPO_ROOT / "third_party" / "tesseract").glob("tesseract*.exe"))
    found = shutil.which("tesseract")
    if found:
        candidates.append(Path(found))
    exe = next((c for c in candidates if c.is_file()), None)
    if exe is None:
        return "Tesseract no está instalado (FOLIO_TESSERACT, third_party/tesseract o PATH)"
    options = [os.environ.get("FOLIO_TESSDATA"), exe.parent / "tessdata", REPO_ROOT / "third_party" / "tesseract" / "tessdata"]
    for option in options:
        if option and Path(option).is_dir():
            tessdata = Path(option)
            missing = [
                lang
                for lang in ("spa", "eng")
                if not (tessdata / f"{lang}.traineddata").is_file()
                or (tessdata / f"{lang}.traineddata").stat().st_size == 0
            ]
            if not missing:
                return exe, tessdata
            return f"faltan los datos de idioma {missing} en {tessdata}"
    return f"no se encontró la carpeta tessdata junto a {exe}"


def sample_png() -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=200)
    page.insert_text((40, 100), "Hola mundo FolioPDF", fontsize=28)
    png = bytes(page.get_pixmap(dpi=DPI).tobytes("png"))
    doc.close()
    return png


def test_recognizes_known_text_with_boxes_in_tolerance(tmp_path: Path) -> None:
    located = locate()
    if isinstance(located, str):
        pytest.skip(located)
    exe, tessdata = located
    work = tmp_path / "Datos de la app ñ"
    clock = SystemClock()
    config = AppConfig(tesseract_path=str(exe), tessdata_dir=str(tessdata))
    files = AtomicFileStore(
        config, clock, SystemSleeper(), journal_path=work / "journal.json", tmp_dir=work / "tmp"
    )
    adapter = TesseractOcrAdapter(config, SubprocessRunner(), clock, SystemSleeper(), files)

    availability = adapter.check_availability(30.0)
    if not availability.available:
        assert availability.reason is not OcrUnavailableReason.NOT_INSTALLED
        pytest.skip(f"Tesseract no disponible: {availability.reason}")

    result = adapter.recognize_page(
        sample_png(), 2, DPI, "spa+eng", 60.0, ThreadingCancellationToken()
    )
    assert result.page_index == 2 and result.dpi == DPI
    by_text = {w.text: w for w in result.words}
    assert {"Hola", "mundo"} <= set(by_text)

    scale = DPI / 72
    hola, mundo = by_text["Hola"], by_text["mundo"]
    # El texto empieza en x = 40 pt y su línea base está en y = 100 pt (tolerancia de 12 pt).
    assert abs(hola.box_px.left - 40 * scale) <= 12 * scale
    assert 60 * scale <= (hola.box_px.top + hola.box_px.bottom) / 2 <= 110 * scale
    assert hola.box_px.right <= mundo.box_px.left  # orden de lectura
    assert hola.box_px.right - hola.box_px.left > 10
    assert list((work / "tmp").glob("ocr-*")) == []  # el PNG temporal se elimina
