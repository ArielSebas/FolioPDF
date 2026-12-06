"""Integración de ``PyMuPdfAdapter``: extraer, unir y rotar (19.6)."""
from __future__ import annotations

import hashlib
from pathlib import Path

import pymupdf
import pytest

from application.cancellation import ThreadingCancellationToken
from domain.errors import (
    EncryptedMergeNotAllowedError,
    OperationCancelledError,
)
from domain.progress import ProgressUpdate
from infrastructure.pdf.pymupdf_adapter import PyMuPdfAdapter
from tests.support import pdf_factory as factory
from tests.support.fakes import CountdownToken

pytestmark = pytest.mark.integration


class Recorder:
    def __init__(self) -> None:
        self.updates: list[ProgressUpdate] = []

    def __call__(self, update: ProgressUpdate) -> None:
        self.updates.append(update)


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    path = tmp_path / "Mis documentos áéí ñandú"
    path.mkdir()
    return path


@pytest.fixture
def engine() -> PyMuPdfAdapter:
    return PyMuPdfAdapter()


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def markers(path: Path) -> list[str]:
    """Primera palabra ``PAGINA-nn`` (con prefijo opcional) de cada página."""
    with pymupdf.open(str(path)) as doc:
        result: list[str] = []
        for page in doc:
            words = [w for w in page.get_text("text").split() if "PAGINA-" in w]
            result.append(words[0] if words else "")
        return result


def layout(path: Path) -> list[tuple[float, float, int]]:
    with pymupdf.open(str(path)) as doc:
        return [(p.rect.width, p.rect.height, p.rotation) for p in doc]


def token() -> ThreadingCancellationToken:
    return ThreadingCancellationToken()


# --- extraer ---------------------------------------------------------------------------------


def test_extract_pages_keeps_order_content_size_and_rotation(
    engine: PyMuPdfAdapter, folder: Path
) -> None:
    source = factory.make_rotated_pdf(folder / "giros ñ.pdf", (0, 90, 180, 270))
    dest = folder / "extraído.pdf"
    before = digest(source)
    recorder = Recorder()
    with engine.open(source) as handle:
        engine.extract_pages(handle, [3, 1], dest, recorder, token())
    assert markers(dest) == ["PAGINA-04", "PAGINA-02"]
    assert layout(dest) == [
        (layout(source)[3][0], layout(source)[3][1], 270),
        (layout(source)[1][0], layout(source)[1][1], 90),
    ]
    assert [u.done_units for u in recorder.updates] == [1, 2]
    assert all(u.total_units == 2 for u in recorder.updates)
    assert recorder.updates[-1].percent == 100
    assert digest(source) == before


def test_extract_pages_keeps_mixed_sizes(engine: PyMuPdfAdapter, folder: Path) -> None:
    source = factory.make_mixed_size_pdf(folder / "mixto.pdf")
    dest = folder / "dos.pdf"
    with engine.open(source) as handle:
        engine.extract_pages(handle, [2, 1], dest, Recorder(), token())
    assert layout(dest) == [(300.0, 400.0, 0), (842.0, 595.0, 0)]
    assert markers(dest) == ["PAGINA-3", "PAGINA-2"] or markers(dest) == ["PAGINA-03", "PAGINA-02"]


def test_extract_writes_into_existing_temp_file(engine: PyMuPdfAdapter, folder: Path) -> None:
    source = factory.make_text_pdf(folder / "t.pdf", pages=3)
    temp = folder / ".foliopdf-abc.tmp"
    temp.write_bytes(b"")  # como lo entrega AtomicFileStore.begin_write
    with engine.open(source) as handle:
        engine.extract_pages(handle, [0], temp, Recorder(), token())
    assert markers(temp) == ["PAGINA-01"]


def test_extract_cancelled_stops_early_and_writes_nothing(
    engine: PyMuPdfAdapter, folder: Path
) -> None:
    source = factory.make_text_pdf(folder / "t.pdf", pages=4)
    dest = folder / "no debe existir.pdf"
    recorder = Recorder()
    with engine.open(source) as handle:
        with pytest.raises(OperationCancelledError):
            engine.extract_pages(handle, [0, 1, 2, 3], dest, recorder, CountdownToken(2))
    assert len(recorder.updates) == 2
    assert not dest.exists()


# --- unir ------------------------------------------------------------------------------------


def test_merge_sums_pages_in_order_and_keeps_sources(engine: PyMuPdfAdapter, folder: Path) -> None:
    a = factory.make_text_pdf(folder / "a.pdf", pages=2, prefix="A")
    b = factory.make_mixed_size_pdf(folder / "b ñ.pdf")
    c = factory.make_rotated_pdf(folder / "c.pdf", (90, 180))
    dest = folder / "unido.pdf"
    hashes = [digest(p) for p in (a, b, c)]
    recorder = Recorder()
    engine.merge([a, b, c], dest, recorder, token())
    assert len(layout(dest)) == 2 + 3 + 2
    assert layout(dest) == layout(a) + layout(b) + layout(c)
    assert markers(dest) == [
        "APAGINA-01",
        "APAGINA-02",
        "PAGINA-01",
        "PAGINA-02",
        "PAGINA-03",
        "PAGINA-01",
        "PAGINA-02",
    ]
    assert [u.done_units for u in recorder.updates] == [1, 2, 3]
    assert [digest(p) for p in (a, b, c)] == hashes


def test_merge_allows_same_file_twice(engine: PyMuPdfAdapter, folder: Path) -> None:
    a = factory.make_text_pdf(folder / "a.pdf", pages=2)
    dest = folder / "doble.pdf"
    engine.merge([a, a], dest, Recorder(), token())
    assert len(layout(dest)) == 4


def test_merge_cancelled_writes_nothing(engine: PyMuPdfAdapter, folder: Path) -> None:
    a = factory.make_text_pdf(folder / "a.pdf")
    b = factory.make_text_pdf(folder / "b.pdf")
    dest = folder / "unido.pdf"
    with pytest.raises(OperationCancelledError):
        engine.merge([a, b], dest, Recorder(), CountdownToken(1))
    assert not dest.exists()


def test_merge_with_encrypted_source_raises_typed_error(
    engine: PyMuPdfAdapter, folder: Path
) -> None:
    a = factory.make_text_pdf(folder / "a.pdf")
    locked = factory.make_encrypted_pdf(folder / "c.pdf")
    dest = folder / "unido.pdf"
    with pytest.raises(EncryptedMergeNotAllowedError):  # Unir rechaza todo PDF cifrado
        engine.merge([a, locked], dest, Recorder(), token())
    assert not dest.exists()
    locked.unlink()  # el archivo no queda abierto


# --- rotar -----------------------------------------------------------------------------------


def test_set_rotations_applies_only_requested_pages(engine: PyMuPdfAdapter, folder: Path) -> None:
    source = factory.make_rotated_pdf(folder / "giros.pdf", (0, 90, 0))
    dest = folder / "girado.pdf"
    before = digest(source)
    recorder = Recorder()
    with engine.open(source) as handle:
        engine.set_rotations(handle, {0: 270, 1: 0}, dest, recorder, token())
    rotations = [rotation for _, _, rotation in layout(dest)]
    assert rotations == [270, 0, 0]
    assert markers(dest) == ["PAGINA-01", "PAGINA-02", "PAGINA-03"]
    assert [u.done_units for u in recorder.updates] == [1, 2, 3]
    assert digest(source) == before


def test_set_rotations_keeps_page_content_and_count(engine: PyMuPdfAdapter, folder: Path) -> None:
    source = factory.make_mixed_size_pdf(folder / "mixto.pdf")
    dest = folder / "girado.pdf"
    with engine.open(source) as handle:
        engine.set_rotations(handle, {i: 180 for i in range(3)}, dest, Recorder(), token())
    assert [r for _, _, r in layout(dest)] == [180, 180, 180]
    assert len(markers(dest)) == 3 and all(markers(dest))


def test_set_rotations_cancelled_writes_nothing(engine: PyMuPdfAdapter, folder: Path) -> None:
    source = factory.make_text_pdf(folder / "t.pdf", pages=3)
    dest = folder / "girado.pdf"
    with engine.open(source) as handle:
        with pytest.raises(OperationCancelledError):
            engine.set_rotations(handle, {0: 90}, dest, Recorder(), CountdownToken(1))
    assert not dest.exists()


def test_rotation_never_overwrites_the_original(engine: PyMuPdfAdapter, folder: Path) -> None:
    source = factory.make_text_pdf(folder / "t.pdf", pages=2)
    before = digest(source)
    with engine.open(source) as handle:
        with pytest.raises(Exception):  # noqa: B017 - PyMuPDF rechaza guardar sobre el original
            engine.set_rotations(handle, {0: 90}, source, Recorder(), token())
    assert digest(source) == before
