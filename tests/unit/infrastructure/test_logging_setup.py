from __future__ import annotations

import logging
from collections.abc import Iterator
from pathlib import Path

import pytest

from application.use_cases.send_feedback import FeedbackRequest, SendFeedback
from domain.config import AppConfig
from domain.errors import OcrPageError, UnexpectedError
from infrastructure.docx.pdf2docx_adapter import Pdf2DocxAdapter
from infrastructure.feedback.mailto_adapter import MailtoFeedbackAdapter
from infrastructure.files.atomic_file_store import AtomicFileStore
from infrastructure.logging_setup import (
    LOG_FILE_NAME,
    MAX_MESSAGE_CHARS,
    configure_logging,
    shutdown_logging,
)
from infrastructure.ocr.tesseract_adapter import TesseractOcrAdapter
from tests.support.fakes import FakeClock, FakeSleeper, FakeSubprocessRunner, FakeUrlOpener, ProcessScript

DOCUMENT_SECRET = "CONTENIDO-SECRETO-DEL-DOCUMENTO"
FEEDBACK_SECRET = "TEXTO-SECRETO-DE-LA-SUGERENCIA"


@pytest.fixture
def log_dir(tmp_path: Path) -> Iterator[Path]:
    folder = tmp_path / "Registro ñ"
    yield folder
    shutdown_logging()


def read_log(log_dir: Path) -> str:
    shutdown_logging()  # cierra el archivo para leerlo completo
    return "".join(p.read_text(encoding="utf-8") for p in sorted(log_dir.glob(LOG_FILE_NAME + "*")))


def test_creates_local_log_file_in_given_folder(log_dir: Path) -> None:
    path = configure_logging(log_dir)
    logging.getLogger("foliopdf.prueba").info("operación %s en la página %d", "unir", 3)
    assert path == log_dir / LOG_FILE_NAME
    text = read_log(log_dir)
    assert "INFO foliopdf.prueba: operación unir en la página 3" in text


def test_third_party_loggers_do_not_reach_the_file(log_dir: Path) -> None:
    configure_logging(log_dir)
    logging.getLogger("pdf2docx").error("Ignore page 1: %s", DOCUMENT_SECRET)
    logging.getLogger().error(DOCUMENT_SECRET)
    logging.getLogger("foliopdf").info("visible")
    text = read_log(log_dir)
    assert "visible" in text and DOCUMENT_SECRET not in text


def test_exception_messages_are_not_written_but_traceback_is(log_dir: Path) -> None:
    configure_logging(log_dir)
    logger = logging.getLogger("foliopdf.docx")
    try:
        try:
            raise ValueError(f"no se pudo analizar: {DOCUMENT_SECRET}")
        except ValueError as error:
            raise UnexpectedError from error
    except UnexpectedError:
        logger.exception("Falló la conversión a Word (%s)", "ValueError")
    text = read_log(log_dir)
    assert DOCUMENT_SECRET not in text
    assert "builtins.ValueError" in text and "domain.errors.UnexpectedError" in text
    assert "test_logging_setup.py" in text and "causado por:" in text


def test_long_messages_are_truncated(log_dir: Path) -> None:
    configure_logging(log_dir)
    logging.getLogger("foliopdf").warning("x" * (MAX_MESSAGE_CHARS * 3))
    line = next(line for line in read_log(log_dir).splitlines() if "xxx" in line)
    assert line.count("x") == MAX_MESSAGE_CHARS


def test_rotation_keeps_bounded_backups(log_dir: Path) -> None:
    configure_logging(log_dir, max_bytes=2_000, backup_count=2)
    logger = logging.getLogger("foliopdf")
    for i in range(200):
        logger.info("línea de registro número %d", i)
    shutdown_logging()
    files = sorted(p.name for p in log_dir.iterdir())
    assert files == [LOG_FILE_NAME, LOG_FILE_NAME + ".1", LOG_FILE_NAME + ".2"]
    assert all(p.stat().st_size <= 2_500 for p in log_dir.iterdir())


def test_configure_is_idempotent(log_dir: Path) -> None:
    configure_logging(log_dir)
    configure_logging(log_dir)
    logging.getLogger("foliopdf").info("una sola vez")
    assert read_log(log_dir).count("una sola vez") == 1


def test_real_adapters_do_not_log_document_or_feedback_text(log_dir: Path, tmp_path: Path) -> None:
    configure_logging(log_dir, level=logging.DEBUG)

    # OCR que falla con stderr que contiene texto del documento.
    clock = FakeClock()
    sleeper = FakeSleeper(clock)
    exe = tmp_path / "tess" / "tesseract.exe"
    (exe.parent / "tessdata").mkdir(parents=True)
    exe.write_bytes(b"MZ")
    for lang in ("spa", "eng"):
        (exe.parent / "tessdata" / f"{lang}.traineddata").write_bytes(b"d")
    config = AppConfig(tesseract_path=str(exe), developer_email="dev@ejemplo.test")
    files = AtomicFileStore(
        config, clock, sleeper, journal_path=tmp_path / "j.json", tmp_dir=tmp_path / "tmp"
    )
    runner = FakeSubprocessRunner(clock, [ProcessScript(exit_code=1, stderr=DOCUMENT_SECRET.encode())])
    ocr = TesseractOcrAdapter(config, runner, clock, sleeper, files)

    class Never:
        def is_cancelled(self) -> bool:
            return False

        def raise_if_cancelled(self) -> None:
            return None

    with pytest.raises(OcrPageError):
        ocr.recognize_page(DOCUMENT_SECRET.encode(), 0, 300, "spa+eng", 10, Never())

    # Conversión a Word que falla dentro de pdf2docx (PDF válido, índice fuera de rango).
    import pymupdf

    pdf = tmp_path / "doc.pdf"
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), DOCUMENT_SECRET)
    doc.save(str(pdf))
    doc.close()
    with pytest.raises(UnexpectedError):
        Pdf2DocxAdapter().convert(pdf, tmp_path / "x.docx", [5], lambda u: None, Never())

    # Sugerencia enviada por correo.
    SendFeedback(MailtoFeedbackAdapter(config, FakeUrlOpener())).execute(
        FeedbackRequest(category="Idea", text=FEEDBACK_SECRET, app_version="1.0")
    )

    text = read_log(log_dir)
    assert "página 1" in text  # el fallo de OCR sí se registra, con la página y la causa
    assert DOCUMENT_SECRET not in text
    assert FEEDBACK_SECRET not in text
