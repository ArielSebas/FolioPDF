"""Impresión (Ctrl+P): botón, atajo, trabajo de impresión, cancelación y errores.

Se imprime en un ``QPrinter`` con salida a un PDF temporal: no hace falta impresora física.
El diálogo «Imprimir» con vista previa se prueba en ``test_print_dialog.py``.
"""
from __future__ import annotations

import logging
import sys
import threading
import time
from pathlib import Path

import pymupdf
import pytest
from PySide6.QtGui import QShortcut
from PySide6.QtPrintSupport import QPrinter, QPrinterInfo
from pytestqt.qtbot import QtBot

from application.ports.pdf_engine import PdfDocumentHandle, PdfEnginePort, RenderedPage
from domain.printing import (
    MAX_PRINT_DPI,
    PrintColor,
    PrintOrientation,
    PrintScope,
    PrintSettings,
    resolve_print_pages,
    zoom_key_for_dpi,
)
from infrastructure.cache.lru_page_cache import LruPageCache
from infrastructure.pdf.pymupdf_adapter import PyMuPdfAdapter
from ui import strings_es
from ui.main_window import MainWindow
from ui.printing.print_dialog import PrintContext, PrintRequest
from ui.printing.print_job import PrintJob

from tests.support.printers import fast_printer_info

TIMEOUT_MS = 15_000
PORTRAIT = (595.0, 842.0)
LANDSCAPE = (842.0, 595.0)
LANDSCAPE_ROUNDED = (842, 595)
PORTRAIT_ROUNDED = (595, 842)


def make_pdf(path: Path, sizes: list[tuple[float, float]]) -> Path:
    doc = pymupdf.open()
    for number, (width, height) in enumerate(sizes, start=1):
        page = doc.new_page(width=width, height=height)
        page.insert_text((72, 100), f"Pagina {number}", fontsize=24)
        page.draw_rect(
            pymupdf.Rect(width * 0.3, height * 0.3, width * 0.7, height * 0.7), fill=(1, 0, 0)
        )
    doc.save(str(path))
    doc.close()
    return path


class SpyEngine(PyMuPdfAdapter):
    """Motor real que registra los renders y los documentos que abre el hilo de la interfaz
    (los de impresión; el visor y las miniaturas abren los suyos en hilos de trabajo)."""

    def __init__(self) -> None:
        super().__init__()
        self.render_keys: list[int] = []
        self.opened: list[PdfDocumentHandle] = []
        self.closed = 0
        self.closed_ids: set[int] = set()

    def render_page(self, doc: PdfDocumentHandle, page_index: int, zoom_key: int) -> RenderedPage:
        if threading.current_thread() is threading.main_thread():
            self.render_keys.append(zoom_key)
        return super().render_page(doc, page_index, zoom_key)

    def open(self, path: Path) -> PdfDocumentHandle:
        handle = super().open(path)
        if threading.current_thread() is not threading.main_thread():
            return handle  # visor y miniaturas abren los suyos en hilos de trabajo
        self.opened.append(handle)
        original = handle.close

        def counted() -> None:
            self.closed += 1
            self.closed_ids.add(id(handle))
            original()

        handle.close = counted  # type: ignore[method-assign]
        return handle


class SpyPrinter(QPrinter):
    """``QPrinter`` a un PDF que cuenta las llamadas a ``abort()``."""

    def __init__(self, output: Path | None) -> None:
        super().__init__(fast_printer_info(), QPrinter.PrinterMode.HighResolution)
        self.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        if output is not None:
            self.setOutputFileName(str(output))
        self.aborts = 0

    def abort(self) -> bool:
        self.aborts += 1
        return super().abort()


class Runner:
    """Doble del diálogo: devuelve lo que elegiría la persona (o ``None`` si cancela)."""

    def __init__(
        self,
        output: Path | None,
        *,
        accept: bool = True,
        scope: PrintScope = PrintScope.ALL,
        text: str = "",
        copies: int = 1,
        orientation: PrintOrientation = PrintOrientation.AUTO,
        color: PrintColor = PrintColor.COLOR,
    ) -> None:
        self.output = output
        self.accept = accept
        self.scope = scope
        self.text = text
        self.copies = copies
        self.orientation = orientation
        self.color = color
        self.contexts: list[PrintContext] = []
        self.printer: SpyPrinter | None = None

    @property
    def calls(self) -> int:
        return len(self.contexts)

    def __call__(self, context: PrintContext) -> PrintRequest | None:
        self.contexts.append(context)
        if not self.accept:
            return None
        pages = resolve_print_pages(
            self.scope, context.total_pages, context.current_page, self.text
        )
        self.printer = SpyPrinter(self.output)
        settings = PrintSettings(
            pages=pages, copies=self.copies, orientation=self.orientation, color=self.color
        )
        return PrintRequest(self.printer, settings)


def make_window(
    qtbot: QtBot,
    runner: Runner,
    engine: PdfEnginePort | None = None,
    messages: list[str] | None = None,
) -> MainWindow:
    adapter = engine if engine is not None else PyMuPdfAdapter()
    sink = messages if messages is not None else []
    window = MainWindow(
        validate_pdf=PyMuPdfAdapter().inspect,
        pdf_engine=adapter,
        page_cache=LruPageCache(20),
        show_message=sink.append,
        print_dialog=runner,
    )
    qtbot.addWidget(window)
    window.resize(1000, 700)
    window.show()
    return window


def open_document(qtbot: QtBot, window: MainWindow, path: Path, pages: int) -> None:
    assert window.open_pdf(path)
    assert window.viewer is not None
    viewer = window.viewer
    qtbot.waitUntil(lambda: viewer.total_pages == pages, timeout=TIMEOUT_MS)


def wait_idle(qtbot: QtBot, window: MainWindow) -> None:
    qtbot.waitUntil(lambda: not window.print_controller.is_printing, timeout=TIMEOUT_MS)
    assert not window.operation_running


def printed_sizes(path: Path) -> list[tuple[float, float]]:
    with pymupdf.open(str(path)) as doc:
        return [(round(p.rect.width), round(p.rect.height)) for p in doc]


# -- botón y atajo ------------------------------------------------------------------------


def test_print_button_is_enabled_only_with_a_document_and_without_a_running_operation(
    qtbot: QtBot, tmp_path: Path
) -> None:
    window = make_window(qtbot, Runner(None))
    button = window.home_tab.print_button
    assert button.text() == "Imprimir"
    assert not button.isEnabled()
    assert button.toolTip() == strings_es.Ribbon.NEEDS_DOCUMENT_TOOLTIP
    assert not window.shortcut_print.isEnabled()
    open_document(qtbot, window, make_pdf(tmp_path / "a.pdf", [PORTRAIT]), 1)
    assert button.isEnabled()
    assert window.shortcut_print.isEnabled()
    assert button.toolTip() == strings_es.Ribbon.PRINT.tooltip_with_shortcut()
    window.set_operation_running(True)
    assert not button.isEnabled()
    assert not window.shortcut_print.isEnabled()
    window.set_operation_running(False)
    assert button.isEnabled() and window.shortcut_print.isEnabled()
    window.set_document_open(None)
    assert not button.isEnabled() and not window.shortcut_print.isEnabled()


def test_print_button_matches_size_and_alignment_of_its_neighbours(
    qtbot: QtBot, tmp_path: Path
) -> None:
    window = make_window(qtbot, Runner(None))
    open_document(qtbot, window, make_pdf(tmp_path / "a.pdf", [PORTRAIT]), 1)
    tab = window.home_tab
    qtbot.waitUntil(lambda: tab.print_button.isVisible(), timeout=TIMEOUT_MS)
    others = (tab.recent_button, tab.search_button)
    assert tab.print_button.height() == tab.search_button.height()
    assert all(tab.print_button.iconSize() == other.iconSize() for other in others)
    centers = {b.mapTo(tab, b.rect().center()).y() for b in (*others, tab.print_button)}
    assert max(centers) - min(centers) <= 1
    assert tab.search_button.geometry().right() < tab.print_button.geometry().left()
    assert not tab.print_button.icon().isNull()


def test_print_tooltips_fit_the_ribbon_limit() -> None:
    for tool in (strings_es.Ribbon.PRINT, *strings_es.Print.TOOLS):
        assert len(tool.tooltip) <= strings_es.RIBBON_TOOLTIP_MAX_CHARS
        assert len(tool.tooltip_with_shortcut()) <= strings_es.RIBBON_TOOLTIP_MAX_CHARS
    assert strings_es.Ribbon.PRINT in strings_es.Ribbon.TOOLS


def test_ctrl_p_is_registered_and_documented(qtbot: QtBot) -> None:
    window = make_window(qtbot, Runner(None))
    keys = {s.key().toString() for s in window.findChildren(QShortcut)}
    assert "Ctrl+P" in keys
    viewer_group = dict(strings_es.Shortcuts.GROUPS)[strings_es.Shortcuts.GROUP_VIEWER]
    assert ("Ctrl+P", "Imprimir documento") in viewer_group


def test_shortcut_without_document_or_during_an_operation_does_not_open_the_dialog(
    qtbot: QtBot, tmp_path: Path
) -> None:
    runner = Runner(tmp_path / "out.pdf")
    window = make_window(qtbot, runner)
    window.shortcut_print.activated.emit()
    assert runner.calls == 0
    open_document(qtbot, window, make_pdf(tmp_path / "a.pdf", [PORTRAIT]), 1)
    window.set_operation_running(True)
    window.shortcut_print.activated.emit()
    window.home_tab.print_button.click()
    window.print_document()
    assert runner.calls == 0


def test_button_and_shortcut_open_the_dialog_and_name_the_job_with_the_file_name_only(
    qtbot: QtBot, tmp_path: Path
) -> None:
    runner = Runner(tmp_path / "out.pdf", accept=False)
    window = make_window(qtbot, runner)
    open_document(qtbot, window, make_pdf(tmp_path / "informe.pdf", [PORTRAIT] * 3), 3)
    window.home_tab.print_button.click()
    window.shortcut_print.activated.emit()
    assert runner.calls == 2
    assert runner.contexts[0].total_pages == 3 and runner.contexts[0].current_page == 1
    runner.accept = True
    assert window.print_document()
    wait_idle(qtbot, window)
    assert runner.printer is not None
    assert runner.printer.docName() == "informe.pdf"  # sin carpeta


# -- páginas, copias, orientación y color -------------------------------------------------------


def test_cancelling_the_dialog_does_nothing_and_shows_no_error(
    qtbot: QtBot, tmp_path: Path
) -> None:
    out = tmp_path / "out.pdf"
    messages: list[str] = []
    window = make_window(qtbot, Runner(out, accept=False), messages=messages)
    open_document(qtbot, window, make_pdf(tmp_path / "a.pdf", [PORTRAIT] * 2), 2)
    assert window.print_document() is False
    assert messages == []
    assert not window.print_controller.is_printing and not window.operation_running
    assert not out.exists()


def test_prints_all_pages(qtbot: QtBot, tmp_path: Path) -> None:
    out = tmp_path / "out.pdf"
    window = make_window(qtbot, Runner(out))
    open_document(qtbot, window, make_pdf(tmp_path / "a.pdf", [PORTRAIT] * 3), 3)
    assert window.print_document()
    assert window.operation_running  # bloqueado mientras imprime
    wait_idle(qtbot, window)
    assert len(printed_sizes(out)) == 3


def test_prints_the_current_page(qtbot: QtBot, tmp_path: Path) -> None:
    out = tmp_path / "out.pdf"
    window = make_window(qtbot, Runner(out, scope=PrintScope.CURRENT))
    open_document(qtbot, window, make_pdf(tmp_path / "a.pdf", [PORTRAIT, LANDSCAPE, PORTRAIT]), 3)
    assert window.viewer is not None
    window.viewer.go_to_page(2)
    assert window.viewer.current_page == 2
    assert window.print_document()
    wait_idle(qtbot, window)
    assert printed_sizes(out) == [LANDSCAPE_ROUNDED]


def test_prints_a_custom_sequence_of_pages_in_order(qtbot: QtBot, tmp_path: Path) -> None:
    out = tmp_path / "out.pdf"
    runner = Runner(out, scope=PrintScope.CUSTOM, text="1-2, 4")
    window = make_window(qtbot, runner)
    sizes = [PORTRAIT, LANDSCAPE, PORTRAIT, LANDSCAPE, PORTRAIT]
    open_document(qtbot, window, make_pdf(tmp_path / "a.pdf", sizes), 5)
    assert window.print_document()
    wait_idle(qtbot, window)
    assert printed_sizes(out) == [PORTRAIT_ROUNDED, LANDSCAPE_ROUNDED, LANDSCAPE_ROUNDED]


def test_copies_are_printed_by_the_app_when_the_printer_cannot_make_them(
    qtbot: QtBot, tmp_path: Path
) -> None:
    out = tmp_path / "out.pdf"
    runner = Runner(out, copies=3)
    window = make_window(qtbot, runner)
    open_document(qtbot, window, make_pdf(tmp_path / "a.pdf", [PORTRAIT] * 2), 2)
    assert window.print_document()
    wait_idle(qtbot, window)
    assert runner.printer is not None
    expected = 2 if runner.printer.supportsMultipleCopies() else 6
    assert len(printed_sizes(out)) == expected
    assert runner.printer.copyCount() == (3 if expected == 2 else 1)


def test_range_outside_the_document_is_rejected_by_the_domain() -> None:
    from domain.errors import FolioError

    with pytest.raises(FolioError):
        resolve_print_pages(PrintScope.CUSTOM, 3, 1, "9-12")


@pytest.mark.parametrize(
    ("orientation", "expected"),
    [
        (PrintOrientation.AUTO, [True, False, True]),  # True = vertical
        (PrintOrientation.PORTRAIT, [True, True, True]),
        (PrintOrientation.LANDSCAPE, [False, False, False]),
    ],
)
def test_orientation_auto_follows_each_page_and_forced_applies_to_all(
    qtbot: QtBot, tmp_path: Path, orientation: PrintOrientation, expected: list[bool]
) -> None:
    out = tmp_path / "out.pdf"
    window = make_window(qtbot, Runner(out, orientation=orientation))
    open_document(
        qtbot, window, make_pdf(tmp_path / "a.pdf", [PORTRAIT, LANDSCAPE, PORTRAIT]), 3
    )
    assert window.print_document()
    wait_idle(qtbot, window)
    assert [w < h for w, h in printed_sizes(out)] == expected


def test_page_is_centered_and_never_cropped_even_when_orientation_is_forced(
    qtbot: QtBot, tmp_path: Path
) -> None:
    out = tmp_path / "out.pdf"
    runner = Runner(out, orientation=PrintOrientation.PORTRAIT)
    window = make_window(qtbot, runner)
    open_document(qtbot, window, make_pdf(tmp_path / "a.pdf", [LANDSCAPE, PORTRAIT]), 2)
    assert window.print_document()
    wait_idle(qtbot, window)
    with pymupdf.open(str(out)) as doc:
        for page in doc:
            pix = page.get_pixmap(dpi=36)
            assert set(pix.samples[: pix.width * pix.n]) == {255}  # borde superior en blanco
            assert set(pix.samples[-pix.width * pix.n :]) == {255}  # y el inferior


def test_grayscale_prints_every_pixel_without_color(qtbot: QtBot, tmp_path: Path) -> None:
    out = tmp_path / "out.pdf"
    runner = Runner(out, color=PrintColor.GRAYSCALE)
    window = make_window(qtbot, runner)
    open_document(qtbot, window, make_pdf(tmp_path / "a.pdf", [PORTRAIT]), 1)
    assert window.print_document()
    wait_idle(qtbot, window)
    assert runner.printer is not None
    assert runner.printer.colorMode() == QPrinter.ColorMode.GrayScale
    with pymupdf.open(str(out)) as doc:
        pix = doc[0].get_pixmap(dpi=36)
        samples = pix.samples
        triples = {tuple(samples[i : i + 3]) for i in range(0, len(samples), 3)}
    assert triples and all(r == g == b for r, g, b in triples)


def test_color_mode_keeps_the_colors(qtbot: QtBot, tmp_path: Path) -> None:
    out = tmp_path / "out.pdf"
    window = make_window(qtbot, Runner(out))
    open_document(qtbot, window, make_pdf(tmp_path / "a.pdf", [PORTRAIT]), 1)
    assert window.print_document()
    wait_idle(qtbot, window)
    with pymupdf.open(str(out)) as doc:
        samples = doc[0].get_pixmap(dpi=36).samples
    assert any(not samples[i] == samples[i + 1] == samples[i + 2] for i in range(0, len(samples), 3))


def test_pending_preview_rotation_is_printed_as_seen_on_screen(
    qtbot: QtBot, tmp_path: Path
) -> None:
    out = tmp_path / "out.pdf"
    runner = Runner(out)
    window = make_window(qtbot, runner)
    open_document(qtbot, window, make_pdf(tmp_path / "a.pdf", [PORTRAIT]), 1)
    assert window.preview_rotation("", 90)
    assert window.print_document()
    wait_idle(qtbot, window)
    assert runner.contexts[0].rotations == {0: 90}  # el diálogo también lo ve
    (width, height), = printed_sizes(out)
    assert width > height  # la vertical girada 90° sale en hoja horizontal
    with pymupdf.open(str(tmp_path / "a.pdf")) as original:  # el original no se toca
        assert original[0].rotation == 0


def test_render_resolution_is_capped_even_on_high_resolution_printers(
    qtbot: QtBot, tmp_path: Path
) -> None:
    engine = SpyEngine()
    window = make_window(qtbot, Runner(tmp_path / "out.pdf"), engine)
    open_document(qtbot, window, make_pdf(tmp_path / "a.pdf", [PORTRAIT] * 2), 2)
    engine.render_keys.clear()
    assert window.print_document()
    wait_idle(qtbot, window)
    assert len(engine.render_keys) == 2
    assert max(engine.render_keys) <= zoom_key_for_dpi(MAX_PRINT_DPI)


# -- errores ---------------------------------------------------------------------------------


def test_unavailable_printer_shows_a_clear_message_and_releases_everything(
    qtbot: QtBot, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    engine = SpyEngine()
    messages: list[str] = []
    bad_output = tmp_path / "no_existe" / "carpeta" / "out.pdf"
    window = make_window(qtbot, Runner(bad_output), engine, messages)
    open_document(qtbot, window, make_pdf(tmp_path / "a.pdf", [PORTRAIT]), 1)
    opened_before = len(engine.opened)
    closed_before = engine.closed
    with caplog.at_level(logging.DEBUG):
        window.print_document()
    wait_idle(qtbot, window)
    assert messages == [strings_es.Print.PRINTER_UNAVAILABLE]
    assert len(engine.opened) - opened_before == 1
    assert engine.closed - closed_before == 1  # el documento se cerró
    assert not window.progress_slot.isVisible()
    assert window.isVisible() and window.has_document
    assert str(tmp_path) not in caplog.text


def test_job_reports_failure_when_painter_cannot_begin(tmp_path: Path, qapp: object) -> None:
    engine = SpyEngine()
    source = make_pdf(tmp_path / "a.pdf", [PORTRAIT])
    printer = SpyPrinter(tmp_path / "x" / "y" / "out.pdf")
    job = PrintJob(engine, source, printer, PrintSettings(pages=(0,)))
    failures: list[str] = []
    job.failed.connect(failures.append)
    job.start()
    assert failures == [strings_es.Print.PRINTER_UNAVAILABLE]
    assert job.is_finished and engine.closed == 1


def test_job_reports_failure_when_the_printer_refuses_a_new_page(
    tmp_path: Path, qapp: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = SpyEngine()
    source = make_pdf(tmp_path / "a.pdf", [PORTRAIT] * 2)
    out = tmp_path / "out.pdf"
    printer = SpyPrinter(out)
    monkeypatch.setattr(printer, "newPage", lambda: False)
    job = PrintJob(engine, source, printer, PrintSettings(pages=(0, 1)))
    failures: list[str] = []
    job.failed.connect(failures.append)
    job.start()
    job.step()
    job.step()
    assert failures == [strings_es.Print.PRINTER_UNAVAILABLE]
    assert engine.closed == 1
    assert printer.aborts == 1
    assert not out.exists()  # sin salida parcial


def test_window_without_engine_reports_a_human_error(qtbot: QtBot, tmp_path: Path) -> None:
    messages: list[str] = []
    window = MainWindow(
        validate_pdf=PyMuPdfAdapter().inspect,
        show_message=messages.append,
        print_dialog=Runner(tmp_path / "o.pdf"),
    )
    qtbot.addWidget(window)
    assert window.open_pdf(make_pdf(tmp_path / "a.pdf", [PORTRAIT]))
    assert window.print_document() is False
    assert len(messages) == 1


# -- cancelación ------------------------------------------------------------------------------


def test_cancel_in_the_middle_aborts_the_printer_and_does_not_complete(
    tmp_path: Path, qapp: object
) -> None:
    engine = SpyEngine()
    source = make_pdf(tmp_path / "a.pdf", [PORTRAIT] * 4)
    out = tmp_path / "out.pdf"
    printer = SpyPrinter(out)
    job = PrintJob(engine, source, printer, PrintSettings(pages=(0, 1, 2, 3)))
    events: list[str] = []
    job.completed.connect(lambda: events.append("completed"))
    job.cancelled.connect(lambda: events.append("cancelled"))
    job.failed.connect(lambda message: events.append("failed"))
    job.start()
    job.step()
    job.step()
    assert printer.aborts == 0
    job.cancel()
    assert events == ["cancelled"]
    assert printer.aborts == 1  # abort() antes de cerrar el pintor
    assert job.is_finished
    assert engine.closed == 1
    assert not out.exists()  # ni un PDF a medias
    job.step()  # ya no hace nada
    job.cancel()
    assert events == ["cancelled"] and printer.aborts == 1


def test_cancel_requested_while_a_page_renders_prints_nothing_more(
    tmp_path: Path, qapp: object
) -> None:
    holder: list[PrintJob] = []

    class CancellingEngine(SpyEngine):
        def render_page(self, doc: PdfDocumentHandle, page_index: int, zoom_key: int) -> RenderedPage:
            rendered = super().render_page(doc, page_index, zoom_key)
            holder[0].cancel()  # el clic llega mientras se renderiza la página
            return rendered

    engine = CancellingEngine()
    source = make_pdf(tmp_path / "a.pdf", [PORTRAIT] * 3)
    out = tmp_path / "out.pdf"
    printer = SpyPrinter(out)
    job = PrintJob(engine, source, printer, PrintSettings(pages=(0, 1, 2)))
    holder.append(job)
    events: list[str] = []
    progress: list[int] = []
    job.completed.connect(lambda: events.append("completed"))
    job.cancelled.connect(lambda: events.append("cancelled"))
    job.progress.connect(lambda done, total: progress.append(done))
    job.start()
    job.step()
    assert events == ["cancelled"]
    assert progress == []  # esa página no se pintó
    assert printer.aborts == 1 and engine.closed == 1
    assert not out.exists()


def test_cancel_button_stops_the_running_job_without_errors(qtbot: QtBot, tmp_path: Path) -> None:
    engine = SpyEngine()
    messages: list[str] = []
    runner = Runner(tmp_path / "out.pdf")
    window = make_window(qtbot, runner, engine, messages)
    open_document(qtbot, window, make_pdf(tmp_path / "a.pdf", [PORTRAIT] * 6), 6)
    assert window.print_document()
    print_handle = engine.opened[-1]
    assert window.progress_panel.isVisible()
    window.progress_panel.cancel_button.click()
    wait_idle(qtbot, window)
    assert messages == []  # cancelar no es un error
    assert id(print_handle) in engine.closed_ids
    assert runner.printer is not None and runner.printer.aborts == 1
    assert not (tmp_path / "out.pdf").exists()
    assert not window.progress_slot.isVisible()
    assert window.home_tab.print_button.isEnabled()


def test_closing_the_window_while_printing_cancels_the_job(
    qtbot: QtBot, tmp_path: Path
) -> None:
    engine = SpyEngine()
    runner = Runner(tmp_path / "out.pdf")
    window = make_window(qtbot, runner, engine)
    open_document(qtbot, window, make_pdf(tmp_path / "a.pdf", [PORTRAIT] * 4), 4)
    assert window.print_document()
    print_handle = engine.opened[-1]
    window.close()
    assert not window.print_controller.is_printing
    assert id(print_handle) in engine.closed_ids
    assert runner.printer is not None and runner.printer.aborts == 1


def test_progress_is_reported_for_each_page(qtbot: QtBot, tmp_path: Path) -> None:
    window = make_window(qtbot, Runner(tmp_path / "out.pdf"))
    open_document(qtbot, window, make_pdf(tmp_path / "a.pdf", [PORTRAIT] * 3), 3)
    seen: list[int] = []
    original = window.progress_panel.update_progress

    def spy(update: object) -> None:
        seen.append(getattr(update, "step_done"))
        original(update)  # type: ignore[arg-type]

    window.progress_panel.update_progress = spy  # type: ignore[method-assign]
    assert window.print_document()
    wait_idle(qtbot, window)
    assert seen == [1, 2, 3]


_PDF_PRINTER = "Microsoft Print to PDF"


@pytest.mark.skipif(
    sys.platform != "win32" or _PDF_PRINTER not in QPrinterInfo.availablePrinterNames(),
    reason="necesita la impresora «Microsoft Print to PDF» de Windows",
)
def test_cancel_with_the_windows_spooler_leaves_no_partial_pdf(
    tmp_path: Path, qapp: object
) -> None:
    """En Windows ``QPrinter.abort()`` no hace nada: hay que borrar el trabajo de la cola.

    Al construir el ``QPrinter`` de «Microsoft Print to PDF», su driver lanza y atrapa él mismo
    excepciones COM ``0x80040155`` (``REGDB_E_IIDNOTREG``, «interfaz no registrada»).
    ``faulthandler`` las anota como «Windows fatal exception» aunque estén manejadas: no es un
    fallo de ``PrintJob`` ni de la cancelación, el proceso sigue y la prueba comprueba lo suyo.
    Solo pasa la primera vez que se crea esa impresora en el proceso.
    """
    source = make_pdf(tmp_path / "a.pdf", [PORTRAIT] * 6)
    out = tmp_path / "out.pdf"
    printer = QPrinter(QPrinterInfo.printerInfo(_PDF_PRINTER), QPrinter.PrinterMode.HighResolution)
    printer.setOutputFileName(str(out))
    printer.setDocName("a.pdf")
    job = PrintJob(PyMuPdfAdapter(), source, printer, PrintSettings(pages=tuple(range(6))))
    events: list[str] = []
    job.completed.connect(lambda: events.append("completed"))
    job.cancelled.connect(lambda: events.append("cancelled"))
    job.start()
    for _ in range(3):
        job.step()
    started = time.monotonic()
    job.cancel()
    assert time.monotonic() - started < 5
    assert events == ["cancelled"]
    time.sleep(1.5)  # el spooler habría terminado de escribirlo en este tiempo
    assert not out.exists()
