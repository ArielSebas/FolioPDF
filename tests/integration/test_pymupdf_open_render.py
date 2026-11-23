"""Integración de ``PyMuPdfAdapter``: apertura, inspección, métricas y render (19.5)."""
from __future__ import annotations

import os
import socket
import subprocess
import threading
from pathlib import Path

import pymupdf
import pytest

from application.ports.pdf_engine import PdfDocumentHandle
from domain.errors import (
    InputUnreadableError,
    NotAPdfError,
    PasswordProtectedError,
    UnexpectedError,
)
from domain.scan_policy import PageClass, ScanDetectionPolicy
from infrastructure.pdf.pymupdf_adapter import PyMuPdfAdapter
from tests.support import pdf_factory as factory

pytestmark = pytest.mark.integration


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    path = tmp_path / "Mis documentos áéí ñandú"
    path.mkdir()
    return path


@pytest.fixture
def engine() -> PyMuPdfAdapter:
    return PyMuPdfAdapter()


def classify(engine: PyMuPdfAdapter, handle: PdfDocumentHandle, index: int) -> PageClass:
    return ScanDetectionPolicy().classify(engine.page_metrics(handle, index))


# --- inspect -------------------------------------------------------------------------------


def test_inspect_valid_pdf(engine: PyMuPdfAdapter, folder: Path) -> None:
    pdf = factory.make_text_pdf(folder / "texto ñ.pdf", pages=4)
    info = engine.inspect(pdf)
    assert (info.page_count, info.is_encrypted, info.needs_password, info.is_structurally_valid) == (
        4,
        False,
        False,
        True,
    )


def test_inspect_encrypted_pdf_needs_password(engine: PyMuPdfAdapter, folder: Path) -> None:
    info = engine.inspect(factory.make_encrypted_pdf(folder / "cifrado.pdf"))
    assert info.is_encrypted and info.needs_password


def test_inspect_damaged_pdf_is_not_structurally_valid(engine: PyMuPdfAdapter, folder: Path) -> None:
    info = engine.inspect(factory.make_damaged_pdf(folder / "dañado.pdf"))
    assert info.is_structurally_valid is False


def test_inspect_truncated_pdf_is_not_structurally_valid(
    engine: PyMuPdfAdapter, folder: Path
) -> None:
    info = engine.inspect(factory.make_truncated_pdf(folder / "cortado.pdf"))
    assert info.is_structurally_valid is False


def test_inspect_empty_file_is_not_structurally_valid(engine: PyMuPdfAdapter, folder: Path) -> None:
    empty = folder / "vacío.pdf"
    empty.write_bytes(b"")
    assert engine.inspect(empty).is_structurally_valid is False


def test_inspect_missing_file_raises_typed_error(engine: PyMuPdfAdapter, folder: Path) -> None:
    with pytest.raises(InputUnreadableError):
        engine.inspect(folder / "no existe.pdf")


# --- open ----------------------------------------------------------------------------------


def test_open_translates_engine_errors(engine: PyMuPdfAdapter, folder: Path) -> None:
    with pytest.raises(NotAPdfError):
        engine.open(factory.make_damaged_pdf(folder / "dañado.pdf"))
    with pytest.raises(NotAPdfError):
        engine.open(factory.make_truncated_pdf(folder / "cortado.pdf"))
    with pytest.raises(PasswordProtectedError):
        engine.open(factory.make_encrypted_pdf(folder / "cifrado.pdf"))
    with pytest.raises(InputUnreadableError):
        engine.open(folder / "nada.pdf")


def test_failed_open_releases_the_file(engine: PyMuPdfAdapter, folder: Path) -> None:
    encrypted = factory.make_encrypted_pdf(folder / "cifrado.pdf")
    with pytest.raises(PasswordProtectedError):
        engine.open(encrypted)
    encrypted.unlink()  # en Windows falla si el archivo quedó abierto
    assert not encrypted.exists()


def test_handle_close_is_idempotent_and_releases_file(
    engine: PyMuPdfAdapter, folder: Path
) -> None:
    pdf = factory.make_text_pdf(folder / "a.pdf", pages=2)
    handle = engine.open(pdf)
    assert handle.info.page_count == 2
    handle.close()
    handle.close()
    pdf.unlink()
    assert not pdf.exists()


def test_closed_handle_raises_typed_error(engine: PyMuPdfAdapter, folder: Path) -> None:
    handle = engine.open(factory.make_text_pdf(folder / "a.pdf"))
    handle.close()
    with pytest.raises(UnexpectedError):
        engine.page_rotation(handle, 0)


def test_context_manager_closes_on_exit_and_on_error(
    engine: PyMuPdfAdapter, folder: Path
) -> None:
    pdf = factory.make_text_pdf(folder / "a.pdf")
    with pytest.raises(RuntimeError):
        with engine.open(pdf) as handle:
            raise RuntimeError("fallo del trabajo")
    with pytest.raises(UnexpectedError):
        engine.page_rotation(handle, 0)
    pdf.unlink()


def test_page_index_out_of_range_is_typed_error(engine: PyMuPdfAdapter, folder: Path) -> None:
    with engine.open(factory.make_text_pdf(folder / "a.pdf", pages=2)) as handle:
        with pytest.raises(UnexpectedError):
            engine.page_metrics(handle, 2)
        with pytest.raises(UnexpectedError):
            engine.page_metrics(handle, -1)


# --- métricas y clasificación ----------------------------------------------------------------


def test_metrics_classify_text_scanned_and_empty_pages(
    engine: PyMuPdfAdapter, folder: Path
) -> None:
    with engine.open(factory.make_text_pdf(folder / "t.pdf", pages=1)) as handle:
        metrics = engine.page_metrics(handle, 0)
        assert metrics.non_blank_chars > 100 and metrics.raster_images == 0
        assert classify(engine, handle, 0) is PageClass.TEXT
    with engine.open(factory.make_scanned_pdf(folder / "s.pdf", pages=1)) as handle:
        metrics = engine.page_metrics(handle, 0)
        assert metrics.non_blank_chars == 0 and metrics.raster_images == 1
        assert classify(engine, handle, 0) is PageClass.SCANNED
    with engine.open(factory.make_empty_pdf(folder / "e.pdf", pages=1)) as handle:
        metrics = engine.page_metrics(handle, 0)
        assert (metrics.non_blank_chars, metrics.raster_images) == (0, 0)
        assert classify(engine, handle, 0) is PageClass.EMPTY


# --- tamaño, rotación y render ----------------------------------------------------------------


def test_page_size_and_rotation_of_mixed_and_rotated_pdfs(
    engine: PyMuPdfAdapter, folder: Path
) -> None:
    with engine.open(factory.make_mixed_size_pdf(folder / "mixto.pdf")) as handle:
        assert [engine.page_size_pt(handle, i) for i in range(3)] == [
            (595.0, 842.0),
            (842.0, 595.0),
            (300.0, 400.0),
        ]
    with engine.open(factory.make_rotated_pdf(folder / "giros.pdf")) as handle:
        assert [engine.page_rotation(handle, i) for i in range(4)] == [0, 90, 180, 270]
        assert engine.page_size_pt(handle, 1) == (842.0, 595.0)  # tamaño ya girado


@pytest.mark.parametrize("zoom_key", [5_000, 10_000, 15_000, 40_000])
def test_render_page_has_expected_size_and_rgb_buffer(
    engine: PyMuPdfAdapter, folder: Path, zoom_key: int
) -> None:
    with engine.open(factory.make_text_pdf(folder / "t.pdf", pages=1)) as handle:
        rendered = engine.render_page(handle, 0, zoom_key)
    scale = zoom_key / 10_000
    assert rendered.page_index == 0 and rendered.zoom_key == zoom_key
    assert abs(rendered.width_px - 595 * scale) <= 1
    assert abs(rendered.height_px - 842 * scale) <= 1
    assert len(rendered.pixels) == rendered.width_px * rendered.height_px * 3
    assert any(byte != 255 for byte in rendered.pixels[:: max(1, len(rendered.pixels) // 5000)])


def test_render_page_of_rotated_page_swaps_dimensions(engine: PyMuPdfAdapter, folder: Path) -> None:
    with engine.open(factory.make_rotated_pdf(folder / "giros.pdf", (0, 90))) as handle:
        upright = engine.render_page(handle, 0, 10_000)
        sideways = engine.render_page(handle, 1, 10_000)
    assert abs(upright.width_px - sideways.height_px) <= 1
    assert abs(upright.height_px - sideways.width_px) <= 1


def test_render_page_png_size_follows_dpi(engine: PyMuPdfAdapter, folder: Path) -> None:
    with engine.open(factory.make_scanned_pdf(folder / "s.pdf", pages=1)) as handle:
        png = engine.render_page_png(handle, 0, 150)
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    pixmap = pymupdf.Pixmap(png)
    assert abs(pixmap.width - 595 * 150 / 72) <= 1
    assert abs(pixmap.height - 842 * 150 / 72) <= 1


def test_render_with_invalid_zoom_or_dpi_raises_typed_error(
    engine: PyMuPdfAdapter, folder: Path
) -> None:
    with engine.open(factory.make_text_pdf(folder / "t.pdf", pages=1)) as handle:
        with pytest.raises(UnexpectedError):
            engine.render_page(handle, 0, 0)
        with pytest.raises(UnexpectedError):
            engine.render_page_png(handle, 0, 0)


# --- JavaScript y contenido activo ------------------------------------------------------------


def test_javascript_pdf_is_treated_as_data(
    engine: PyMuPdfAdapter, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pdf = factory.make_javascript_pdf(folder / "con js.pdf")
    calls: list[str] = []

    def forbidden(name: str):  # type: ignore[no-untyped-def]
        def trap(*args: object, **kwargs: object) -> None:
            calls.append(name)
            raise AssertionError(f"{name} no debe llamarse")

        return trap

    monkeypatch.setattr(socket.socket, "connect", forbidden("socket.connect"))
    monkeypatch.setattr(socket, "create_connection", forbidden("create_connection"))
    monkeypatch.setattr(subprocess, "Popen", forbidden("Popen"))
    monkeypatch.setattr(os, "system", forbidden("os.system"))
    monkeypatch.setattr(os, "startfile", forbidden("os.startfile"), raising=False)

    info = engine.inspect(pdf)
    assert info.page_count == 1 and info.is_structurally_valid
    with engine.open(pdf) as handle:
        assert engine.page_metrics(handle, 0).non_blank_chars > 0
        assert engine.render_page(handle, 0, 10_000).width_px > 0
        assert engine.render_page_png(handle, 0, 96).startswith(b"\x89PNG")
    assert calls == []


# --- Concurrencia de manejadores ---------------------------------------------------------------


def test_separate_handles_work_in_parallel_threads(engine: PyMuPdfAdapter, folder: Path) -> None:
    pdf = factory.make_text_pdf(folder / "t.pdf", pages=5)
    errors: list[BaseException] = []
    sizes: list[tuple[int, int]] = []

    def worker() -> None:
        try:
            with engine.open(pdf) as handle:  # cada hilo abre su propio documento
                for page in range(5):
                    rendered = engine.render_page(handle, page, 10_000)
                    sizes.append((rendered.width_px, rendered.height_px))
        except BaseException as error:  # noqa: BLE001
            errors.append(error)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    assert len(sizes) == 20 and len(set(sizes)) == 1


def test_shared_handle_is_serialized_not_concurrent(engine: PyMuPdfAdapter, folder: Path) -> None:
    pdf = factory.make_text_pdf(folder / "t.pdf", pages=3)
    errors: list[BaseException] = []
    with engine.open(pdf) as handle:

        def worker() -> None:
            try:
                for page in range(3):
                    engine.render_page(handle, page, 10_000)
                    engine.page_metrics(handle, page)
            except BaseException as error:  # noqa: BLE001
                errors.append(error)

        threads = [threading.Thread(target=worker) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
    assert errors == []
