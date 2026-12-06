"""Impresión por hojas: N-up, 100 % y dúplex, sobre un ``QPrinter`` a PDF temporal."""
from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest
from PySide6.QtPrintSupport import QPrinter

from application.ports.pdf_engine import PdfDocumentHandle, RenderedPage
from domain.printing import (
    PagesPerSheet,
    PrintDuplex,
    PrintOrientation,
    PrintScale,
    PrintSettings,
)
from ui.printing.print_job import PrintJob

from .test_print_flow import PORTRAIT, SpyEngine, SpyPrinter, make_pdf, printed_sizes


class DuplexSpyPrinter(SpyPrinter):
    """El motor de PDF de Qt ignora el d?plex; se registra lo que el trabajo le pide."""

    def __init__(self, output: Path) -> None:
        super().__init__(output)
        self.duplex_calls: list[QPrinter.DuplexMode] = []

    def setDuplex(self, duplex: QPrinter.DuplexMode) -> None:  # noqa: N802 - firma de Qt
        self.duplex_calls.append(duplex)
        super().setDuplex(duplex)


def run_job(job: PrintJob) -> list[tuple[int, int]]:
    progress: list[tuple[int, int]] = []
    job.progress.connect(lambda done, total: progress.append((done, total)))
    job.start()
    guard = 0
    while not job.is_finished and guard < 200:
        job.step()
        guard += 1
    return progress


def expected_sheets(printer: QPrinter, base: int, copies: int) -> int:
    return base if printer.supportsMultipleCopies() else base * copies


@pytest.mark.parametrize(
    ("per_sheet", "pages", "sheets"),
    [
        (PagesPerSheet.TWO, 5, 3),
        (PagesPerSheet.FOUR, 5, 2),
        (PagesPerSheet.SIX, 13, 3),
        (PagesPerSheet.SIX, 6, 1),
    ],
)
def test_nup_prints_one_physical_sheet_per_group_including_the_partial_one(
    tmp_path: Path, qapp: object, per_sheet: PagesPerSheet, pages: int, sheets: int
) -> None:
    out = tmp_path / "out.pdf"
    printer = SpyPrinter(out)
    source = make_pdf(tmp_path / "a.pdf", [PORTRAIT] * pages)
    settings = PrintSettings(pages=tuple(range(pages)), pages_per_sheet=per_sheet)
    job = PrintJob(SpyEngine(), source, printer, settings)
    completed: list[bool] = []
    job.completed.connect(lambda: completed.append(True))
    progress = run_job(job)
    assert completed == [True]
    assert len(printed_sizes(out)) == sheets
    assert progress == [(n, sheets) for n in range(1, sheets + 1)]


def test_nup_repeats_whole_sheets_when_the_printer_cannot_make_copies(
    tmp_path: Path, qapp: object
) -> None:
    out = tmp_path / "out.pdf"
    printer = SpyPrinter(out)
    source = make_pdf(tmp_path / "a.pdf", [PORTRAIT] * 5)
    settings = PrintSettings(pages=tuple(range(5)), copies=2, pages_per_sheet=PagesPerSheet.TWO)
    job = PrintJob(SpyEngine(), source, printer, settings)
    run_job(job)
    assert len(printed_sizes(out)) == expected_sheets(printer, 3, 2)
    assert job.total == expected_sheets(printer, 3, 2)


def test_nup_auto_orientation_turns_the_sheet_for_two_vertical_pages(
    tmp_path: Path, qapp: object
) -> None:
    out = tmp_path / "out.pdf"
    printer = SpyPrinter(out)
    source = make_pdf(tmp_path / "a.pdf", [PORTRAIT] * 2)
    run_job(PrintJob(SpyEngine(), source, printer, PrintSettings(pages=(0, 1), pages_per_sheet=PagesPerSheet.TWO)))
    (width, height), = printed_sizes(out)
    assert width > height


def test_nup_draws_every_page_of_the_sheet_inside_its_own_cell(
    tmp_path: Path, qapp: object
) -> None:
    out = tmp_path / "out.pdf"
    printer = SpyPrinter(out)
    source = make_pdf(tmp_path / "a.pdf", [PORTRAIT] * 4)
    settings = PrintSettings(pages=(0, 1, 2, 3), pages_per_sheet=PagesPerSheet.FOUR)
    run_job(PrintJob(SpyEngine(), source, printer, settings))
    with pymupdf.open(str(out)) as doc:
        pix = doc[0].get_pixmap(dpi=36)
        half_w, half_h = pix.width // 2, pix.height // 2

        def has_red(x0: int, y0: int, x1: int, y1: int) -> bool:
            return any(
                pix.pixel(x, y)[0] > 200 and pix.pixel(x, y)[1] < 60
                for x in range(x0, x1)
                for y in range(y0, y1)
            )

        assert has_red(0, 0, half_w, half_h) and has_red(half_w, 0, pix.width, half_h)
        assert has_red(0, half_h, half_w, pix.height) and has_red(half_w, half_h, pix.width, pix.height)


@pytest.mark.parametrize(
    ("duplex", "mode"),
    [
        (PrintDuplex.NONE, QPrinter.DuplexMode.DuplexNone),
        (PrintDuplex.LONG_EDGE, QPrinter.DuplexMode.DuplexLongSide),
        (PrintDuplex.SHORT_EDGE, QPrinter.DuplexMode.DuplexShortSide),
    ],
)
def test_duplex_mode_is_applied_to_the_printer(
    tmp_path: Path, qapp: object, duplex: PrintDuplex, mode: QPrinter.DuplexMode
) -> None:
    printer = DuplexSpyPrinter(tmp_path / "out.pdf")
    source = make_pdf(tmp_path / "a.pdf", [PORTRAIT])
    job = PrintJob(SpyEngine(), source, printer, PrintSettings(pages=(0,), duplex=duplex))
    job.start()
    assert printer.duplex_calls == [mode]
    job.cancel()


def red_extent(path: Path) -> tuple[int, int, int]:
    """Ancho y alto (en puntos) del rectángulo rojo y su columna izquierda en la primera hoja."""
    with pymupdf.open(str(path)) as doc:
        pix = doc[0].get_pixmap(dpi=72)
        cols = [x for x in range(pix.width) if any(pix.pixel(x, y)[0] > 200 and pix.pixel(x, y)[1] < 60 for y in range(0, pix.height, 2))]
        rows = [y for y in range(pix.height) if any(pix.pixel(x, y)[0] > 200 and pix.pixel(x, y)[1] < 60 for x in range(0, pix.width, 2))]
        return cols[-1] - cols[0] + 1, rows[-1] - rows[0] + 1, cols[0]


def test_actual_size_does_not_enlarge_a_small_page(tmp_path: Path, qapp: object) -> None:
    source = make_pdf(tmp_path / "a.pdf", [(200.0, 300.0)])
    fit_out, real_out = tmp_path / "fit.pdf", tmp_path / "real.pdf"
    run_job(PrintJob(SpyEngine(), source, SpyPrinter(fit_out), PrintSettings(pages=(0,))))
    settings = PrintSettings(pages=(0,), scale=PrintScale.ACTUAL_SIZE)
    run_job(PrintJob(SpyEngine(), source, SpyPrinter(real_out), settings))
    real_w, real_h, _ = red_extent(real_out)
    fit_w, _, _ = red_extent(fit_out)
    assert abs(real_w - 80) <= 3 and abs(real_h - 120) <= 3  # 40 % del tamaño físico
    assert fit_w > real_w * 1.5  # ajustar sí la agranda


def test_actual_size_crops_a_page_larger_than_the_printable_area(
    tmp_path: Path, qapp: object
) -> None:
    source = make_pdf(tmp_path / "a.pdf", [(1500.0, 2000.0)])
    out = tmp_path / "out.pdf"
    settings = PrintSettings(
        pages=(0,), scale=PrintScale.ACTUAL_SIZE, orientation=PrintOrientation.PORTRAIT
    )
    printer = SpyPrinter(out)
    run_job(PrintJob(SpyEngine(), source, printer, settings))
    with pymupdf.open(str(out)) as doc:
        pix = doc[0].get_pixmap(dpi=72)
        assert pix.pixel(0, pix.height // 2) == (255, 255, 255)  # el margen queda en blanco
        assert pix.pixel(pix.width // 2, pix.height // 2)[0] > 200  # y el centro está pintado


def test_nup_ignores_the_actual_size_request(tmp_path: Path, qapp: object) -> None:
    source = make_pdf(tmp_path / "a.pdf", [(200.0, 300.0)] * 2)
    out = tmp_path / "out.pdf"
    settings = PrintSettings(
        pages=(0, 1), pages_per_sheet=PagesPerSheet.TWO, scale=PrintScale.ACTUAL_SIZE
    )
    run_job(PrintJob(SpyEngine(), source, SpyPrinter(out), settings))
    width, _, _ = red_extent(out)
    assert width > 40  # ajustada a la celda, no a 80 pt por página ni diminuta


class CancelAtRender(SpyEngine):
    """Motor que pide cancelar cuando se renderiza la página número ``at`` del trabajo."""

    def __init__(self, at: int) -> None:
        super().__init__()
        self.at = at
        self.count = 0
        self.job: PrintJob | None = None

    def render_page(self, doc: PdfDocumentHandle, page_index: int, zoom_key: int) -> RenderedPage:
        rendered = super().render_page(doc, page_index, zoom_key)
        self.count += 1
        if self.count == self.at and self.job is not None:
            self.job.cancel()
        return rendered


@pytest.mark.parametrize("cancel_at", [2, 5])
def test_cancel_in_the_middle_of_an_nup_sheet_leaves_no_output(
    tmp_path: Path, qapp: object, cancel_at: int
) -> None:
    engine = CancelAtRender(cancel_at)
    source = make_pdf(tmp_path / "a.pdf", [PORTRAIT] * 6)
    out = tmp_path / "out.pdf"
    printer = SpyPrinter(out)
    settings = PrintSettings(pages=tuple(range(6)), pages_per_sheet=PagesPerSheet.FOUR)
    job = PrintJob(engine, source, printer, settings)
    engine.job = job
    events: list[str] = []
    job.completed.connect(lambda: events.append("completed"))
    job.cancelled.connect(lambda: events.append("cancelled"))
    run_job(job)
    assert events == ["cancelled"]
    assert printer.aborts == 1 and engine.closed == 1
    assert engine.count == cancel_at  # no se renderizó nada más
    assert not out.exists()
