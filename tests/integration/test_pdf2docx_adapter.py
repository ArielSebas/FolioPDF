"""Integración de ``Pdf2DocxAdapter`` con PDFs sintéticos (21.2)."""
from __future__ import annotations

import re
import zipfile
from pathlib import Path

import pytest

from application.cancellation import ThreadingCancellationToken
from domain.errors import (
    InputUnreadableError,
    NotAPdfError,
    OperationCancelledError,
    PasswordProtectedError,
    UnexpectedError,
)
from domain.progress import ProgressUpdate
from application.ports.docx_converter import docx_progress_units
from infrastructure.docx.pdf2docx_adapter import (
    DEFAULT_BATCH_SIZE,
    STAGE_ANALYZE,
    STAGE_BUILD,
    STAGE_CONVERT,
    STAGE_SAVE,
    Pdf2DocxAdapter,
)
from infrastructure.files.atomic_file_store import AtomicFileStore
from domain.config import AppConfig
from infrastructure.system.clock import SystemClock, SystemSleeper
from tests.support import pdf_factory as factory

pytestmark = pytest.mark.integration


class Recorder:
    def __init__(self, on_update: object = None) -> None:
        self.updates: list[ProgressUpdate] = []
        self._on_update = on_update

    def __call__(self, update: ProgressUpdate) -> None:
        self.updates.append(update)
        if callable(self._on_update):
            self._on_update(update)

    def steps(self, stage: str) -> list[tuple[int | None, int | None]]:
        return [(u.step_done, u.step_total) for u in self.updates if u.stage == stage]


def docx_markers(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as archive:
        xml = archive.read("word/document.xml").decode("utf-8")
    text = " ".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", xml))
    return sorted(set(re.findall(r"PAGINA-\d\d", text)))


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    path = tmp_path / "Documentos de Word áéí ñandú"
    path.mkdir()
    return path


@pytest.fixture
def token() -> ThreadingCancellationToken:
    return ThreadingCancellationToken()


def test_default_batch_size_is_one_page() -> None:
    assert DEFAULT_BATCH_SIZE == 1
    assert Pdf2DocxAdapter().batch_size == 1


@pytest.mark.parametrize("value", [0, -1, 1.5, True, "1"])
def test_invalid_batch_size_is_rejected(value: object) -> None:
    with pytest.raises(ValueError):
        Pdf2DocxAdapter(value)  # type: ignore[arg-type]


def test_full_conversion_contains_every_page_in_a_single_docx(folder: Path, token) -> None:  # type: ignore[no-untyped-def]
    pdf = factory.make_text_pdf(folder / "informe ñ.pdf", pages=4)
    dest = folder / "informe.docx"
    recorder = Recorder()
    Pdf2DocxAdapter().convert(pdf, dest, [0, 1, 2, 3], recorder, token)
    assert docx_markers(dest) == ["PAGINA-01", "PAGINA-02", "PAGINA-03", "PAGINA-04"]
    units = docx_progress_units(4)
    assert all(u.total_units == units for u in recorder.updates)
    assert recorder.updates[-1].done_units == units
    assert recorder.updates[-1].percent == 100
    # Las etapas van en orden: analizar documento, analizar páginas, crear Word y guardar.
    stages = [u.stage for u in recorder.updates]
    assert [s for i, s in enumerate(stages) if i == 0 or s != stages[i - 1]] == [
        STAGE_ANALYZE, STAGE_CONVERT, STAGE_BUILD, STAGE_SAVE,
    ]
    assert recorder.steps(STAGE_CONVERT) == [(0, 4), (1, 4), (2, 4), (3, 4), (4, 4)]
    assert recorder.steps(STAGE_BUILD) == [(0, 4), (1, 4), (2, 4), (3, 4), (4, 4)]
    assert recorder.steps(STAGE_SAVE) == [(0, 1), (1, 1)]
    done = [u.done_units for u in recorder.updates]
    assert done == sorted(done)


def test_range_conversion_contains_only_requested_pages(folder: Path, token) -> None:  # type: ignore[no-untyped-def]
    pdf = factory.make_text_pdf(folder / "informe.pdf", pages=6)
    dest = folder / "rango.docx"
    Pdf2DocxAdapter().convert(pdf, dest, [2, 3, 4], Recorder(), token)
    assert docx_markers(dest) == ["PAGINA-03", "PAGINA-04", "PAGINA-05"]


def test_non_contiguous_pages_and_duplicates(folder: Path, token) -> None:  # type: ignore[no-untyped-def]
    pdf = factory.make_text_pdf(folder / "informe.pdf", pages=6)
    dest = folder / "salteado.docx"
    recorder = Recorder()
    Pdf2DocxAdapter().convert(pdf, dest, [4, 0, 4], recorder, token)
    assert docx_markers(dest) == ["PAGINA-01", "PAGINA-05"]
    assert recorder.updates[-1].total_units == docx_progress_units(2)


def test_input_of_ten_pages_converts_with_progress_per_page(folder: Path, token) -> None:  # type: ignore[no-untyped-def]
    pdf = factory.make_text_pdf(folder / "diez.pdf", pages=10)
    dest = folder / "diez.docx"
    recorder = Recorder()
    Pdf2DocxAdapter().convert(pdf, dest, list(range(10)), recorder, token)
    assert len(docx_markers(dest)) == 10
    assert [step for step, _ in recorder.steps(STAGE_CONVERT)] == list(range(11))
    assert [step for step, _ in recorder.steps(STAGE_BUILD)] == list(range(11))
    percents = [u.percent for u in recorder.updates]
    assert percents == sorted(percents) and percents[-1] == 100
    # El 100 % solo llega con la última unidad: guardar el archivo.
    assert [u.percent for u in recorder.updates if u.stage != STAGE_SAVE or u.step_done == 0][-1] < 100


def test_custom_batch_size_reports_progress_per_batch(folder: Path, token) -> None:  # type: ignore[no-untyped-def]
    pdf = factory.make_text_pdf(folder / "diez.pdf", pages=10)
    recorder = Recorder()
    Pdf2DocxAdapter(batch_size=4).convert(pdf, folder / "lotes.docx", list(range(10)), recorder, token)
    assert [step for step, _ in recorder.steps(STAGE_CONVERT)] == [0, 4, 8, 10]


def test_cancellation_between_batches_leaves_no_partial_file(folder: Path) -> None:
    pdf = factory.make_text_pdf(folder / "informe.pdf", pages=5)
    dest = folder / "cancelado.docx"
    token = ThreadingCancellationToken()
    recorder = Recorder(
        on_update=lambda u: token.cancel() if (u.stage, u.step_done) == (STAGE_CONVERT, 2) else None
    )
    store = AtomicFileStore(
        AppConfig(),
        SystemClock(),
        SystemSleeper(),
        journal_path=folder / "datos" / "journal.json",
        tmp_dir=folder / "datos" / "tmp",
    )
    with pytest.raises(OperationCancelledError):
        with store.begin_write(dest, 1000) as pending:
            Pdf2DocxAdapter().convert(pdf, pending.temp_path, [0, 1, 2, 3, 4], recorder, token)
            pending.commit(token)
    assert [step for step, _ in recorder.steps(STAGE_CONVERT)] == [0, 1, 2]  # no procesó más
    assert recorder.steps(STAGE_BUILD) == []
    assert not dest.exists()
    assert sorted(p.name for p in folder.iterdir() if p.is_file()) == ["informe.pdf"]


def test_cancellation_while_building_the_word_stops_before_saving(folder: Path) -> None:
    """Antes la generación del ``.docx`` era una sola llamada sin puntos de cancelación."""
    pdf = factory.make_text_pdf(folder / "informe.pdf", pages=6)
    dest = folder / "cancelado.docx"
    token = ThreadingCancellationToken()
    recorder = Recorder(
        on_update=lambda u: token.cancel() if (u.stage, u.step_done) == (STAGE_BUILD, 2) else None
    )
    with pytest.raises(OperationCancelledError):
        Pdf2DocxAdapter().convert(pdf, dest, list(range(6)), recorder, token)
    assert recorder.steps(STAGE_BUILD) == [(0, 6), (1, 6), (2, 6)]
    assert recorder.steps(STAGE_SAVE) == []
    assert not dest.exists()


def test_cancelled_before_start_does_nothing(folder: Path) -> None:
    pdf = factory.make_text_pdf(folder / "informe.pdf", pages=2)
    token = ThreadingCancellationToken()
    token.cancel()
    recorder = Recorder()
    with pytest.raises(OperationCancelledError):
        Pdf2DocxAdapter().convert(pdf, folder / "x.docx", [0, 1], recorder, token)
    assert recorder.updates == []
    assert not (folder / "x.docx").exists()


def test_converter_is_closed_so_source_can_be_deleted(folder: Path, token) -> None:  # type: ignore[no-untyped-def]
    pdf = factory.make_text_pdf(folder / "informe.pdf", pages=2)
    Pdf2DocxAdapter().convert(pdf, folder / "ok.docx", [0, 1], Recorder(), token)
    pdf.unlink()  # en Windows falla si el documento quedó abierto
    assert not pdf.exists()


def test_converter_is_closed_after_failure_and_after_cancellation(folder: Path) -> None:
    pdf = factory.make_text_pdf(folder / "informe.pdf", pages=3)
    cancelling = ThreadingCancellationToken()
    recorder = Recorder(on_update=lambda update: cancelling.cancel())
    with pytest.raises(OperationCancelledError):
        Pdf2DocxAdapter().convert(pdf, folder / "a.docx", [0, 1, 2], recorder, cancelling)
    with pytest.raises(UnexpectedError):
        Pdf2DocxAdapter().convert(pdf, folder / "b.docx", [0, 7], Recorder(), ThreadingCancellationToken())
    pdf.unlink()
    assert not pdf.exists()


def test_encrypted_source_raises_password_error_and_releases_file(folder: Path, token) -> None:  # type: ignore[no-untyped-def]
    pdf = factory.make_encrypted_pdf(folder / "cifrado.pdf")
    with pytest.raises(PasswordProtectedError):
        Pdf2DocxAdapter().convert(pdf, folder / "x.docx", [0], Recorder(), token)
    pdf.unlink()
    assert not (folder / "x.docx").exists()


def test_missing_source_raises_typed_error(folder: Path, token) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(InputUnreadableError):
        Pdf2DocxAdapter().convert(folder / "nada.pdf", folder / "x.docx", [0], Recorder(), token)


@pytest.mark.parametrize("indices", [[], [-1], [3], [0, 99]])
def test_invalid_page_indices_raise_typed_error(folder: Path, token, indices: list[int]) -> None:  # type: ignore[no-untyped-def]
    pdf = factory.make_text_pdf(folder / "informe.pdf", pages=3)
    with pytest.raises(UnexpectedError):
        Pdf2DocxAdapter().convert(pdf, folder / "x.docx", indices, Recorder(), token)
    assert not (folder / "x.docx").exists()


def test_damaged_source_raises_not_a_pdf_and_releases_file(folder: Path, token) -> None:  # type: ignore[no-untyped-def]
    pdf = factory.make_damaged_pdf(folder / "roto.pdf")
    with pytest.raises(NotAPdfError):
        Pdf2DocxAdapter().convert(pdf, folder / "x.docx", [0], Recorder(), token)
    pdf.unlink()  # en Windows falla si el documento quedó abierto
    assert not (folder / "x.docx").exists()