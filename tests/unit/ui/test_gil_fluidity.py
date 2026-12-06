"""Paso D: cesión del GIL, prioridad baja, scroll agrupado y apertura inmediata de la vista previa."""
from __future__ import annotations

import threading
from pathlib import Path

import pytest
from PySide6.QtCore import QThread, QThreadPool
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from application.messages_es import MessageCatalog
from application.operation_registry import OperationRegistry
from application.ports.pdf_engine import PdfInfo, RenderedPage
from ui.dialogs.range_preview_dialog import (
    MIN_HEIGHT,
    MIN_HEIGHT_DELETE,
    PreviewMode,
    RangePreviewDialog,
)
from ui.viewer.thumbnail_panel import SCROLL_DEBOUNCE_MS, ThumbnailPanel
from ui.viewer.thumbnail_scheduler import YIELD_INTERVAL_S, ThumbnailScheduler
from ui.workers import estimate_runner
from ui.workers.estimate_runner import EstimateRunner
from ui.workers.qt_operation_runner import QtOperationRunner
from ui.workers.thread_priority import use_low_priority

TIMEOUT = 5000
SIZE_PT = (200.0, 280.0)


class _Handle:
    def __init__(self, pages: int) -> None:
        self.info = PdfInfo(pages, False, False, True)
        self.closed = False

    def close(self) -> None:
        self.closed = True


class _Engine:
    def __init__(self, pages: int) -> None:
        self.pages = pages
        self.opens = 0
        self.rendered: list[int] = []
        self.render_threads: set[str] = set()
        self.gate: threading.Event | None = None
        self.started = threading.Event()

    def open(self, path: Path) -> _Handle:
        self.opens += 1
        return _Handle(self.pages)

    def page_size_pt(self, doc: object, index: int) -> tuple[float, float]:
        return SIZE_PT

    def render_page(self, doc: _Handle, index: int, zoom_key: int) -> RenderedPage:
        self.rendered.append(index)
        self.render_threads.add(threading.current_thread().name)
        if len(self.rendered) == 1 and self.gate is not None:
            self.started.set()
            self.gate.wait(10)
        return RenderedPage(index, zoom_key, 20, 28, b"\xc0" * (20 * 28 * 3))


# -- prioridad ---------------------------------------------------------------------------------------


def test_use_low_priority_sets_the_pool_priority(qtbot: QtBot) -> None:
    pool = QThreadPool()
    assert use_low_priority(pool) is True
    assert pool.threadPriority() == QThread.Priority.LowPriority


def test_use_low_priority_tolerates_pools_without_support_or_that_fail() -> None:
    class Old:
        pass

    class Failing:
        def setThreadPriority(self, priority: object) -> None:
            raise RuntimeError("no disponible")

    assert use_low_priority(Old()) is False  # type: ignore[arg-type]
    assert use_low_priority(Failing()) is False  # type: ignore[arg-type]


def test_every_background_pool_runs_at_low_priority(qtbot: QtBot) -> None:
    runner = QtOperationRunner(OperationRegistry(), MessageCatalog())
    estimate = EstimateRunner(lambda choice, token: None)  # type: ignore[arg-type,return-value]
    scheduler = ThumbnailScheduler(_Engine(1), _Generation(), lambda *a: None)  # type: ignore[arg-type]
    panel = ThumbnailPanel(_Engine(1))  # type: ignore[arg-type]
    qtbot.addWidget(panel)
    dialog = RangePreviewDialog(None, Path("d.pdf"), [[0]], PreviewMode.DELETE)
    qtbot.addWidget(dialog)
    for pool in (runner._pool, estimate._pool, scheduler._pool, panel._scheduler._pool, dialog._pool):
        assert pool.threadPriority() == QThread.Priority.LowPriority
        assert pool.maxThreadCount() >= 1
    estimate.shutdown()
    scheduler.shutdown()


def test_an_injected_pool_is_left_as_given(qtbot: QtBot) -> None:
    pool = QThreadPool()
    before = pool.threadPriority()
    runner = QtOperationRunner(OperationRegistry(), MessageCatalog(), pool=pool)
    assert runner._pool is pool and pool.threadPriority() == before


class _Generation:
    value = 0


# -- cesión del GIL en el planificador -------------------------------------------------------------------


def _scheduler(yield_s: float | None, engine: _Engine, pages: int) -> tuple[ThumbnailScheduler, list[float]]:
    kwargs = {} if yield_s is None else {"yield_interval_s": yield_s}
    scheduler = ThumbnailScheduler(engine, _Generation(), lambda g, p, r: None, **kwargs)  # type: ignore[arg-type]
    sleeps: list[float] = []
    scheduler._sleep = sleeps.append
    scheduler.open(Path("a.pdf"))
    scheduler.request([(page, 1000) for page in range(pages)])
    assert scheduler.wait_idle()
    return scheduler, sleeps


def test_the_default_yield_is_four_milliseconds() -> None:
    assert YIELD_INTERVAL_S == 0.004


def test_it_yields_between_pages_but_not_after_the_last(qtbot: QtBot) -> None:
    engine = _Engine(6)
    scheduler, sleeps = _scheduler(0.004, engine, 6)
    assert engine.rendered == [0, 1, 2, 3, 4, 5]
    assert sleeps == [0.004] * 5  # entre cada miniatura; la última no espera
    scheduler.shutdown()


def test_a_single_page_never_sleeps(qtbot: QtBot) -> None:
    scheduler, sleeps = _scheduler(0.004, _Engine(3), 1)
    assert sleeps == []
    scheduler.shutdown()


def test_without_a_yield_interval_nothing_blocks(qtbot: QtBot) -> None:
    scheduler, sleeps = _scheduler(0, _Engine(6), 6)
    assert sleeps == []
    scheduler.shutdown()
    negative, sleeps = _scheduler(-1, _Engine(4), 4)
    assert sleeps == []
    negative.shutdown()


def test_the_default_scheduler_really_sleeps_without_slowing_tests(qtbot: QtBot) -> None:
    engine = _Engine(8)
    scheduler = ThumbnailScheduler(engine, _Generation(), lambda g, p, r: None)  # type: ignore[arg-type]
    scheduler.open(Path("a.pdf"))
    scheduler.request([(page, 1000) for page in range(8)])
    assert scheduler.wait_idle() and engine.rendered == list(range(8))
    scheduler.shutdown()


# -- scroll agrupado ---------------------------------------------------------------------------------------


def _panel(qtbot: QtBot, engine: _Engine, pages: int, **kwargs: object) -> ThumbnailPanel:
    panel = ThumbnailPanel(engine, buffer=3, **kwargs)  # type: ignore[arg-type]
    qtbot.addWidget(panel)
    panel.resize(170, 300)
    panel.show()
    panel.set_document(Path("doc.pdf"), [SIZE_PT] * pages)
    return panel


def test_the_debounce_default_is_short() -> None:
    assert 20 <= SCROLL_DEBOUNCE_MS <= 100 and SCROLL_DEBOUNCE_MS == 45


def test_fast_scrolling_makes_one_request_for_the_final_zone(qtbot: QtBot) -> None:
    engine = _Engine(800)
    engine.gate = threading.Event()
    panel = _panel(qtbot, engine, 800)
    qtbot.waitUntil(engine.started.is_set, timeout=TIMEOUT)  # el hilo queda ocupado con la página 0
    requests: list[list[int]] = []
    real = panel._scheduler.request
    panel._scheduler.request = lambda jobs: (requests.append([page for page, _ in jobs]), real(jobs))[1]  # type: ignore[method-assign]
    bar = panel.verticalScrollBar()
    for fraction in (0.1, 0.3, 0.5, 0.7, 0.9, 1.0):  # bajada rápida con páginas intermedias
        bar.setValue(round(bar.maximum() * fraction))
    assert requests == [] and panel._scroll_timer.isActive()  # nada pedido todavía
    qtbot.waitUntil(lambda: bool(requests), timeout=TIMEOUT)
    assert len(requests) == 1  # una sola petición, con la zona final
    assert min(requests[0]) > 700
    engine.gate.set()
    panel.shutdown()


def test_stale_icons_are_fixed_at_once_while_the_request_waits(qtbot: QtBot) -> None:
    panel = ThumbnailPanel(_Engine(1))  # type: ignore[arg-type]
    qtbot.addWidget(panel)
    panel.resize(170, 300)
    panel.show()
    panel.set_document(Path("a.pdf"), [SIZE_PT] * 120)
    for page in range(120):
        panel._on_ready(panel._generation.value, page, RenderedPage(page, 1, 20, 28, b"\xff" * (20 * 28 * 3)))
    panel.set_night_mode(True)
    bar = panel.verticalScrollBar()
    bar.setValue(bar.maximum())
    first, last = panel._visible_rows()
    assert panel._scroll_timer.isActive()  # la petición espera...
    assert not set(range(first, last + 1)) & panel._stale  # ...pero los iconos ya están al día
    panel.flush()


def test_flush_fires_the_pending_scroll_request(qtbot: QtBot) -> None:
    engine = _Engine(500)
    engine.gate = threading.Event()
    panel = _panel(qtbot, engine, 500)
    qtbot.waitUntil(engine.started.is_set, timeout=TIMEOUT)
    bar = panel.verticalScrollBar()
    bar.setValue(bar.maximum())
    assert panel._scroll_timer.isActive()
    old = panel._scheduler.pending_pages()
    panel.flush()
    assert not panel._scroll_timer.isActive()
    assert panel._scheduler.pending_pages() != old and min(panel._scheduler.pending_pages()) > 400
    engine.gate.set()
    assert panel.wait_idle()


def test_wait_idle_fires_the_pending_scroll_and_finishes_the_work(qtbot: QtBot) -> None:
    engine = _Engine(500)
    panel = _panel(qtbot, engine, 500)
    bar = panel.verticalScrollBar()
    qtbot.waitUntil(lambda: bar.maximum() > 0, timeout=TIMEOUT)
    bar.setValue(bar.maximum())
    assert panel.wait_idle()
    assert any(page > 450 for page in panel.loaded_pages()) and not panel._scroll_timer.isActive()


def test_the_first_refresh_of_a_document_is_not_debounced_and_resizing_is_immediate(qtbot: QtBot) -> None:
    engine = _Engine(40)
    panel = _panel(qtbot, engine, 40, scroll_debounce_ms=5000)  # un debounce enorme no frena la carga inicial
    qtbot.waitUntil(lambda: bool(panel.loaded_pages()), timeout=TIMEOUT)
    assert not panel._scroll_timer.isActive()
    bar = panel.verticalScrollBar()
    bar.setValue(bar.maximum())
    assert panel._scroll_timer.isActive()
    panel.resize(panel.width(), panel.height() + 40)  # redimensionar pide al momento
    assert not panel._scroll_timer.isActive()
    panel.shutdown()


def test_closing_the_document_cancels_a_pending_scroll_request(qtbot: QtBot) -> None:
    panel = _panel(qtbot, _Engine(300), 300)
    qtbot.waitUntil(lambda: panel.verticalScrollBar().maximum() > 0, timeout=TIMEOUT)
    panel.verticalScrollBar().setValue(panel.verticalScrollBar().maximum())
    assert panel._scroll_timer.isActive()
    panel.clear_document()
    assert not panel._scroll_timer.isActive()
    panel.flush()
    assert panel._scheduler.pending_pages() == []
    panel.shutdown()


def test_scrolling_without_a_document_does_nothing(qtbot: QtBot) -> None:
    panel = ThumbnailPanel(_Engine(1))  # type: ignore[arg-type]
    qtbot.addWidget(panel)
    panel._on_scrolled()
    assert not panel._scroll_timer.isActive()


# -- RangePreviewDialog: apertura inmediata -------------------------------------------------------------------


class _PreviewEngine:
    def __init__(self) -> None:
        self.opened = 0
        self.rendered: list[int] = []

    def open(self, path: Path) -> _Handle:
        self.opened += 1
        return _Handle(30)

    def page_size_pt(self, doc: object, index: int) -> tuple[float, float]:
        return SIZE_PT

    def render_page(self, doc: object, index: int, zoom_key: int) -> RenderedPage:
        self.rendered.append(index)
        return RenderedPage(index, zoom_key, 20, 28, b"\xc0" * (20 * 28 * 3))


def test_thumbnail_rendering_does_not_start_inside_the_constructor(qtbot: QtBot) -> None:
    engine = _PreviewEngine()
    dialog = RangePreviewDialog(engine, Path("d.pdf"), [[0, 1, 2]], PreviewMode.EXTRACT)  # type: ignore[arg-type]
    qtbot.addWidget(dialog)
    assert engine.opened == 0 and dialog._requested == set()  # el diálogo ya existe y no se pidió nada
    assert dialog.loaded_thumbnails() == 0
    dialog.show()
    QApplication.processEvents()  # el siguiente turno del bucle arranca el render
    qtbot.waitUntil(lambda: dialog.loaded_thumbnails() == 3, timeout=TIMEOUT)
    assert engine.opened == 1 and sorted(engine.rendered) == [0, 1, 2]


def test_wait_for_thumbnails_starts_and_completes_the_deferred_render(qtbot: QtBot) -> None:
    engine = _PreviewEngine()
    dialog = RangePreviewDialog(engine, Path("d.pdf"), [[0, 1, 2]], PreviewMode.DELETE, total_pages=10)  # type: ignore[arg-type]
    qtbot.addWidget(dialog)
    assert engine.opened == 0
    assert dialog.wait_for_thumbnails() and dialog.loaded_thumbnails() == 3
    assert engine.opened == 1
    QApplication.processEvents()  # el arranque diferido que quedaba no repite nada
    dialog.wait_for_thumbnails()
    assert engine.opened == 1 and sorted(engine.rendered) == [0, 1, 2]


def test_closing_before_the_deferred_start_renders_nothing(qtbot: QtBot) -> None:
    engine = _PreviewEngine()
    dialog = RangePreviewDialog(engine, Path("d.pdf"), [[0, 1]], PreviewMode.EXTRACT)  # type: ignore[arg-type]
    qtbot.addWidget(dialog)
    dialog.reject()
    QApplication.processEvents()
    qtbot.wait(30)
    assert engine.opened == 0 and engine.rendered == []


def test_a_dialog_without_an_engine_still_opens(qtbot: QtBot) -> None:
    dialog = RangePreviewDialog(None, Path("d.pdf"), [[0, 1]], PreviewMode.SPLIT)
    qtbot.addWidget(dialog)
    dialog.show()
    QApplication.processEvents()
    assert dialog.wait_for_thumbnails() and dialog.loaded_thumbnails() == 0


def test_the_dialog_pauses_briefly_between_thumbnails(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    from ui.dialogs import range_preview_dialog

    sleeps: list[float] = []
    monkeypatch.setattr(range_preview_dialog.time, "sleep", sleeps.append)
    engine = _PreviewEngine()
    dialog = RangePreviewDialog(engine, Path("d.pdf"), [[0, 1, 2, 3]], PreviewMode.EXTRACT)  # type: ignore[arg-type]
    qtbot.addWidget(dialog)
    assert dialog.wait_for_thumbnails()
    assert sleeps == [range_preview_dialog.RENDER_YIELD_S] * 4 and range_preview_dialog.RENDER_YIELD_S == 0.003


# -- Eliminar: alto compacto -----------------------------------------------------------------------------------


def _open_delete(qtbot: QtBot, pages: int, total: int = 50) -> RangePreviewDialog:
    engine = _PreviewEngine()
    dialog = RangePreviewDialog(
        engine, Path("d.pdf"), [list(range(pages))], PreviewMode.DELETE, total_pages=total  # type: ignore[arg-type]
    )
    qtbot.addWidget(dialog)
    dialog.show()
    qtbot.waitExposed(dialog)
    for _ in range(6):
        QApplication.processEvents()
        qtbot.wait(15)
    return dialog


def _spare_height(dialog: RangePreviewDialog) -> int:
    """Espacio vacío bajo el contenido dentro del área de desplazamiento."""
    return dialog.scroll_area.viewport().height() - dialog._content_height()


def test_delete_uses_a_lower_minimum_height_than_the_other_modes(qtbot: QtBot) -> None:
    assert MIN_HEIGHT_DELETE < MIN_HEIGHT == 480
    delete = RangePreviewDialog(None, Path("d.pdf"), [[0, 1]], PreviewMode.DELETE)
    qtbot.addWidget(delete)
    assert delete.minimumWidth() == 800 and delete.minimumHeight() >= MIN_HEIGHT_DELETE
    assert delete.minimumHeight() == delete.maximumHeight()  # alto fijado al contenido
    for mode in (PreviewMode.SPLIT, PreviewMode.EXTRACT):
        dialog = RangePreviewDialog(None, Path("d.pdf"), [[0, 1]], mode)
        qtbot.addWidget(dialog)
        assert (dialog.minimumWidth(), dialog.minimumHeight()) == (800, MIN_HEIGHT)
        assert dialog.maximumHeight() > MIN_HEIGHT


def test_delete_hugs_its_content_instead_of_leaving_a_big_empty_strip(qtbot: QtBot) -> None:
    dialog = _open_delete(qtbot, 3)
    assert dialog.height() >= MIN_HEIGHT_DELETE
    assert abs(_spare_height(dialog)) <= 8 or dialog.height() == MIN_HEIGHT_DELETE
    assert dialog.height() < MIN_HEIGHT + 80  # antes ocupaba el alto genérico completo


def test_the_height_follows_the_number_of_rows(qtbot: QtBot) -> None:
    few = _open_delete(qtbot, 3)
    many = _open_delete(qtbot, 12)  # 12 miniaturas: más filas con 800 px de ancho
    assert many.group_frames[0].columns == few.group_frames[0].columns
    rows_few = -(-3 // few.grid_columns())
    rows_many = -(-12 // many.grid_columns())
    assert rows_many >= rows_few
    if rows_many > rows_few:
        assert many.height() > few.height()  # proporcional al número de filas
    assert abs(_spare_height(many)) <= 8


def test_the_width_stays_resizable_while_the_height_is_fixed(qtbot: QtBot) -> None:
    dialog = _open_delete(qtbot, 4)
    fixed = dialog.height()
    dialog.resize(1100, 900)  # el alto pedido se ignora: el contenido manda
    for _ in range(4):
        QApplication.processEvents()
        qtbot.wait(15)
    assert dialog.width() == 1100 and dialog.height() <= fixed
    assert dialog.maximumWidth() > 1100


def test_the_compact_height_never_exceeds_the_screen(qtbot: QtBot) -> None:
    from PySide6.QtGui import QGuiApplication

    dialog = _open_delete(qtbot, 12)
    screen = QGuiApplication.primaryScreen()
    assert screen is not None
    assert dialog.height() <= max(MIN_HEIGHT_DELETE, int(screen.availableGeometry().height() * 0.9))


def test_other_modes_keep_their_behaviour(qtbot: QtBot) -> None:
    for mode in (PreviewMode.EXTRACT, PreviewMode.SPLIT):
        dialog = RangePreviewDialog(None, Path("d.pdf"), [[0, 1, 2]], mode)
        qtbot.addWidget(dialog)
        dialog.resize(900, 700)
        dialog.show()
        for _ in range(4):
            QApplication.processEvents()
            qtbot.wait(15)
        assert dialog.height() == 700  # alto libre: nada lo reajusta
        dialog.resize(900, 520)
        QApplication.processEvents()
        assert dialog.height() == 520



# -- compresión: cesión del GIL -----------------------------------------------------------------------------------


class _FakeClock:
    """Reloj y ``sleep`` falsos: cada ``monotonic()`` avanza ``step`` y cada ``sleep`` suma su pausa."""

    def __init__(self, step: float) -> None:
        self.now = 1000.0
        self.step = step
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        self.now += self.step
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def _text_pdf(path: Path, pages: int) -> Path:
    import pymupdf

    doc = pymupdf.open()
    for number in range(pages):
        page = doc.new_page(width=200, height=200)
        page.insert_text((20, 40), f"página {number}")
    doc.save(str(path))
    doc.close()
    return path


def _image_uses(count: int) -> dict[int, object]:
    from infrastructure.pdf import pymupdf_compression as module

    return {
        n: module._ImageUse(
            xref=n, width=10, height=10, bpc=8, colorspace="DeviceRGB", filter_name="DCTDecode",
            has_smask=False, smask_xref=0, components=3,
        )
        for n in range(1, count + 1)
    }


def _patch_time(monkeypatch: pytest.MonkeyPatch, clock: _FakeClock) -> None:
    import types

    from infrastructure.pdf import pymupdf_compression as module

    monkeypatch.setattr(module, "time", types.SimpleNamespace(monotonic=clock.monotonic, sleep=clock.sleep))


def test_the_yield_budget_is_about_twelve_milliseconds() -> None:
    from infrastructure.pdf import pymupdf_compression as module

    assert module._YIELD_BUDGET_S == 0.012 and module._YIELD_S == 0.004
    assert not hasattr(module, "_PAGES_PER_YIELD") and not hasattr(module, "_SKIPPED_PER_YIELD")


def test_a_light_pdf_never_sleeps_in_short_bursts(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import pymupdf

    from application.cancellation import ThreadingCancellationToken
    from infrastructure.pdf import pymupdf_compression as module

    clock = _FakeClock(step=0.0001)  # cada comprobación del reloj avanza 0,1 ms: nunca llega a 12 ms
    _patch_time(monkeypatch, clock)
    source = _text_pdf(tmp_path / "ligero.pdf", 40)
    with pymupdf.open(source) as opened:
        module._collect_images(opened, lambda update: None, ThreadingCancellationToken())
    assert clock.sleeps == []  # ni una pausa: cero pérdida de velocidad


def test_a_heavy_pdf_yields_every_time_the_budget_is_exceeded(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import pymupdf

    from application.cancellation import ThreadingCancellationToken
    from infrastructure.pdf import pymupdf_compression as module

    clock = _FakeClock(step=0.013)  # cada comprobación «tarda» 13 ms: ya pasó el presupuesto
    _patch_time(monkeypatch, clock)
    source = _text_pdf(tmp_path / "pesado.pdf", 25)
    with pymupdf.open(source) as opened:
        module._collect_images(opened, lambda update: None, ThreadingCancellationToken())
    assert clock.sleeps == [module._YIELD_S] * 25  # una cesión tras cada página, desde la primera


def test_the_budget_groups_several_pages_into_one_burst(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import pymupdf

    from application.cancellation import ThreadingCancellationToken
    from infrastructure.pdf import pymupdf_compression as module

    clock = _FakeClock(step=0.005)  # tras 3 comprobaciones (15 ms) se supera el presupuesto de 12 ms
    _patch_time(monkeypatch, clock)
    source = _text_pdf(tmp_path / "medio.pdf", 12)
    with pymupdf.open(source) as opened:
        module._collect_images(opened, lambda update: None, ThreadingCancellationToken())
    assert 1 <= len(clock.sleeps) < 12  # cede, pero no tras cada página
    assert set(clock.sleeps) == {module._YIELD_S}


def test_optimizing_images_yields_by_time_whatever_the_image_kind(monkeypatch: pytest.MonkeyPatch) -> None:
    from application.cancellation import ThreadingCancellationToken
    from domain.compression import CompressionLevel, resolve_profile
    from infrastructure.pdf import pymupdf_compression as module

    candidates = {1, 2, 3}
    monkeypatch.setattr(module, "_is_candidate", lambda use, profile: use.xref in candidates)
    monkeypatch.setattr(module, "_recompress", lambda doc, use, profile: True)
    profile = resolve_profile(CompressionLevel.MEDIUM, None)
    fast = _FakeClock(step=0.0001)
    _patch_time(monkeypatch, fast)
    replaced = module._optimize_images(object(), _image_uses(25), profile, lambda update: None, ThreadingCancellationToken())  # type: ignore[arg-type]
    assert replaced == 3 and fast.sleeps == []  # ráfaga corta: no duerme
    slow = _FakeClock(step=0.013)
    _patch_time(monkeypatch, slow)
    module._optimize_images(object(), _image_uses(25), profile, lambda update: None, ThreadingCancellationToken())  # type: ignore[arg-type]
    assert slow.sleeps == [module._YIELD_S] * 25  # candidatas y omitidas por igual


def test_the_yield_helper_resets_its_clock_after_sleeping(monkeypatch: pytest.MonkeyPatch) -> None:
    from infrastructure.pdf import pymupdf_compression as module

    clock = _FakeClock(step=0.0)
    _patch_time(monkeypatch, clock)
    gil = module._GilYield()
    gil.tick()
    assert clock.sleeps == []
    clock.now += 0.011
    gil.tick()
    assert clock.sleeps == []  # 11 ms: todavía dentro del presupuesto
    clock.now += 0.002
    gil.tick()
    assert clock.sleeps == [module._YIELD_S]  # 13 ms desde el inicio: cede
    gil.tick()
    assert clock.sleeps == [module._YIELD_S]  # y vuelve a contar desde cero



def test_cancellation_is_still_checked_in_both_loops(tmp_path: Path) -> None:
    import pymupdf

    from application.cancellation import ThreadingCancellationToken
    from domain.compression import CompressionLevel, resolve_profile
    from domain.errors import OperationCancelledError
    from infrastructure.pdf import pymupdf_compression as module

    source = tmp_path / "x.pdf"
    doc = pymupdf.open()
    doc.new_page()
    doc.save(str(source))
    doc.close()
    token = ThreadingCancellationToken()
    token.cancel()
    with pymupdf.open(source) as opened:
        with pytest.raises(OperationCancelledError):
            module._collect_images(opened, lambda update: None, token)
        use = module._ImageUse(xref=1, width=1, height=1, bpc=8, colorspace="DeviceRGB", filter_name="", has_smask=False, smask_xref=0, components=3)
        with pytest.raises(OperationCancelledError):
            module._optimize_images(opened, {1: use}, resolve_profile(CompressionLevel.MEDIUM, None), lambda update: None, token)


def test_estimate_runner_low_priority_does_not_break_a_normal_run(qtbot: QtBot) -> None:
    from domain.compression import CompressionEstimate, CompressionLevel
    from ui.dialogs.compress_choice import CompressChoice

    result = CompressionEstimate(1000, 400)
    runner = EstimateRunner(lambda choice, token: result)
    done: list[object] = []
    runner.finished.connect(lambda choice, estimate: done.append(estimate))
    runner.start(CompressChoice(CompressionLevel.MEDIUM))
    qtbot.waitUntil(lambda: bool(done), timeout=TIMEOUT)
    assert done == [result] and estimate_runner.use_low_priority is use_low_priority
    runner.shutdown()
