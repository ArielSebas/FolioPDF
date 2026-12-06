"""Pulido B: cola priorizada del visor, y «Eliminar páginas» que abraza su contenido."""
from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from application.ports.pdf_engine import PdfInfo, RenderedPage
from tests.unit.ui.test_search_and_toc import TIMEOUT_MS, _ready
from ui.dialogs.range_preview_dialog import MIN_HEIGHT_DELETE, PreviewMode, RangePreviewDialog
from ui.viewer.render_scheduler import YIELD_INTERVAL_S, RenderScheduler

SIZE_PT = (200.0, 280.0)


# -- RenderScheduler ---------------------------------------------------------------------------------------


class _Handle:
    def __init__(self, pages: int) -> None:
        self.info = PdfInfo(pages, False, False, True)
        self.closed = False

    def close(self) -> None:
        self.closed = True


class _Engine:
    def __init__(self, pages: int = 500) -> None:
        self.pages = pages
        self.rendered: list[int] = []
        self.handles: list[_Handle] = []
        self.gate: threading.Event | None = None
        self.started = threading.Event()
        self.threads: set[str] = set()

    def open(self, path: Path) -> _Handle:
        handle = _Handle(self.pages)
        self.handles.append(handle)
        return handle

    def page_size_pt(self, doc: object, index: int) -> tuple[float, float]:
        return SIZE_PT

    def render_page(self, doc: _Handle, index: int, zoom_key: int) -> RenderedPage:
        self.rendered.append(index)
        self.threads.add(threading.current_thread().name)
        if len(self.rendered) == 1 and self.gate is not None:
            self.started.set()
            self.gate.wait(10)
        return RenderedPage(index, zoom_key, 10, 14, b"\x80" * (10 * 14 * 3))


def _opened(qtbot: QtBot, engine: _Engine) -> tuple[RenderScheduler, list[tuple[int, int]]]:
    scheduler = RenderScheduler(engine)  # type: ignore[arg-type]
    delivered: list[tuple[int, int]] = []
    scheduler.rendered.connect(lambda page, key, generation, result: delivered.append((page, generation)))
    with qtbot.waitSignal(scheduler.opened, timeout=TIMEOUT_MS):
        scheduler.open(Path("a.pdf"))
    return scheduler, delivered


def _finish(scheduler: RenderScheduler) -> None:
    assert scheduler._pool.waitForDone(5000)
    scheduler.flush()


def test_the_default_yield_is_three_milliseconds_and_the_pool_is_low_priority(qtbot: QtBot) -> None:
    from PySide6.QtCore import QThread

    assert YIELD_INTERVAL_S == 0.003
    scheduler = RenderScheduler(_Engine())  # type: ignore[arg-type]
    assert scheduler._pool.threadPriority() == QThread.Priority.LowPriority
    assert scheduler.shutdown()


def test_submit_still_renders_in_order_and_delivers_in_the_ui_thread(qtbot: QtBot) -> None:
    engine = _Engine()
    scheduler, delivered = _opened(qtbot, engine)
    generation = scheduler.generation
    for page in (3, 1, 2):
        scheduler.submit(page, 10_000, generation)
    _finish(scheduler)
    assert engine.rendered == [3, 1, 2] and [page for page, _g in delivered] == [3, 1, 2]
    assert threading.main_thread().name not in engine.threads
    assert scheduler.pending_pages() == []
    assert scheduler.shutdown() and engine.handles[0].closed


def test_replace_queue_drops_the_pages_skipped_by_a_fast_scroll(qtbot: QtBot) -> None:
    engine = _Engine()
    engine.gate = threading.Event()
    scheduler, delivered = _opened(qtbot, engine)
    generation = scheduler.generation
    scheduler.replace_queue([(0, 10_000, generation), (1, 10_000, generation), (2, 10_000, generation)])
    qtbot.waitUntil(engine.started.is_set, timeout=TIMEOUT_MS)  # la página 0 está en curso
    assert scheduler.pending_pages() == [1, 2]
    scheduler.replace_queue([(p, 10_000, generation) for p in (460, 459, 458, 461)])  # salto rápido
    assert scheduler.pending_pages() == [460, 459, 458, 461]  # 1 y 2 se descartaron sin iniciarse
    engine.gate.set()
    _finish(scheduler)
    assert engine.rendered == [0, 460, 459, 458, 461]  # solo terminó la que estaba en curso
    assert [page for page, _g in delivered] == engine.rendered
    scheduler.shutdown()


def test_the_page_in_flight_is_not_rendered_twice(qtbot: QtBot) -> None:
    engine = _Engine()
    engine.gate = threading.Event()
    scheduler, _delivered = _opened(qtbot, engine)
    generation = scheduler.generation
    scheduler.replace_queue([(5, 10_000, generation), (6, 10_000, generation)])
    qtbot.waitUntil(engine.started.is_set, timeout=TIMEOUT_MS)
    scheduler.replace_queue([(5, 10_000, generation), (6, 10_000, generation), (7, 10_000, generation)])
    assert scheduler.pending_pages() == [6, 7]  # la 5 sigue en curso: no se encola otra vez
    engine.gate.set()
    _finish(scheduler)
    assert engine.rendered == [5, 6, 7]
    scheduler.shutdown()


def test_the_window_priority_order_is_kept(qtbot: QtBot) -> None:
    engine = _Engine()
    scheduler, _delivered = _opened(qtbot, engine)
    generation = scheduler.generation
    order = [12, 11, 13, 10, 14, 9]  # visibles cerca del centro primero, luego el búfer
    scheduler.replace_queue([(p, 10_000, generation) for p in order])
    _finish(scheduler)
    assert engine.rendered == order
    scheduler.shutdown()


def test_it_yields_between_pages_but_not_after_the_last_one(qtbot: QtBot) -> None:
    engine = _Engine()
    scheduler, _delivered = _opened(qtbot, engine)
    sleeps: list[float] = []
    scheduler._sleep = sleeps.append
    generation = scheduler.generation
    scheduler.replace_queue([(p, 10_000, generation) for p in range(5)])
    _finish(scheduler)
    assert engine.rendered == [0, 1, 2, 3, 4]
    assert sleeps == [YIELD_INTERVAL_S] * 4  # entre cada página; la última no espera
    scheduler.shutdown()


def test_without_a_yield_interval_nothing_sleeps(qtbot: QtBot) -> None:
    engine = _Engine()
    scheduler = RenderScheduler(engine, yield_interval_s=0)  # type: ignore[arg-type]
    with qtbot.waitSignal(scheduler.opened, timeout=TIMEOUT_MS):
        scheduler.open(Path("a.pdf"))
    sleeps: list[float] = []
    scheduler._sleep = sleeps.append
    generation = scheduler.generation
    scheduler.replace_queue([(p, 10_000, generation) for p in range(4)])
    _finish(scheduler)
    assert sleeps == [] and engine.rendered == [0, 1, 2, 3]
    scheduler.shutdown()


def test_stale_generations_are_dropped_without_rendering(qtbot: QtBot) -> None:
    engine = _Engine()
    engine.gate = threading.Event()
    scheduler, delivered = _opened(qtbot, engine)
    generation = scheduler.generation
    scheduler.replace_queue([(0, 10_000, generation), (1, 10_000, generation), (2, 10_000, generation)])
    qtbot.waitUntil(engine.started.is_set, timeout=TIMEOUT_MS)
    scheduler.bump_generation()  # cambió el zoom
    assert scheduler.pending_pages() == []  # la cola pendiente se limpia
    scheduler.submit(9, 20_000, scheduler.generation)
    scheduler.submit(8, 10_000, generation)  # un trabajo viejo que llega tarde
    engine.gate.set()
    _finish(scheduler)
    assert engine.rendered == [0, 9]  # el viejo (8) ni se renderiza
    assert [page for page, _g in delivered if _g == scheduler.generation] == [9]
    scheduler.shutdown()


def test_open_close_and_shutdown_clear_the_queue_and_close_the_handle(qtbot: QtBot) -> None:
    engine = _Engine()
    engine.gate = threading.Event()
    scheduler, _delivered = _opened(qtbot, engine)
    generation = scheduler.generation
    scheduler.replace_queue([(p, 10_000, generation) for p in range(6)])
    qtbot.waitUntil(engine.started.is_set, timeout=TIMEOUT_MS)
    scheduler.close()
    assert scheduler.pending_pages() == []
    engine.gate.set()
    assert scheduler._pool.waitForDone(5000)
    assert engine.handles[0].closed and engine.rendered == [0]
    scheduler.open(Path("b.pdf"))
    scheduler.replace_queue([(1, 10_000, scheduler.generation)])
    scheduler.open(Path("c.pdf"))  # abrir otro documento también limpia lo pendiente
    assert scheduler.pending_pages() == []
    assert scheduler.shutdown()
    assert all(handle.closed for handle in engine.handles)


def test_an_empty_replacement_is_harmless_and_the_drain_can_restart(qtbot: QtBot) -> None:
    engine = _Engine()
    scheduler, _delivered = _opened(qtbot, engine)
    scheduler.replace_queue([])
    scheduler.replace_queue([(1, 10_000, scheduler.generation)])
    _finish(scheduler)
    scheduler.replace_queue([(2, 10_000, scheduler.generation)])  # otro drenado después de quedar inactivo
    _finish(scheduler)
    assert engine.rendered == [1, 2]
    scheduler.shutdown()


# -- ViewerWidget -------------------------------------------------------------------------------------------


def test_pages_dropped_by_a_fast_scroll_can_be_requested_again_on_return(qtbot: QtBot, tmp_path: Path) -> None:
    window = _ready(qtbot, tmp_path, texts=[f"página {n}" for n in range(1, 41)])
    viewer = window.viewer
    assert viewer is not None
    qtbot.waitUntil(lambda: 0 in viewer._images, timeout=TIMEOUT_MS)
    recorded: list[list[tuple[int, int, int]]] = []
    viewer._scheduler.replace_queue = lambda jobs: recorded.append(list(jobs))  # type: ignore[method-assign]
    viewer._images.clear()
    viewer._night_images.clear()
    viewer._cache.clear()
    viewer._pending.clear()
    bar = viewer.verticalScrollBar()
    viewer._refresh()
    top = recorded[-1]
    assert top and {page for page, _k, _g in top} >= {0}
    assert {job for job in viewer._pending} == set(top)
    bar.setValue(bar.maximum())  # salto rápido al final
    viewer._refresh()
    bottom = recorded[-1]
    assert bottom and min(page for page, _k, _g in bottom) > 20  # la cola nueva es solo la zona final
    assert all(job[0] in set(viewer.requested_window() or ()) for job in viewer._pending)  # las viejas salieron
    assert not any(job[0] == 0 for job in viewer._pending)
    bar.setValue(0)  # la persona regresa
    viewer._refresh()
    back = recorded[-1]
    assert back[0][0] == 0 and {job[0] for job in back} & {0, 1}  # vuelven a pedirse
    assert any(job[0] == 0 for job in viewer._pending)


def test_visible_pages_come_before_the_buffer(qtbot: QtBot, tmp_path: Path) -> None:
    window = _ready(qtbot, tmp_path, texts=[f"p {n}" for n in range(1, 31)])
    viewer = window.viewer
    assert viewer is not None
    qtbot.waitUntil(lambda: 0 in viewer._images, timeout=TIMEOUT_MS)
    recorded: list[list[tuple[int, int, int]]] = []
    viewer._scheduler.replace_queue = lambda jobs: recorded.append(list(jobs))  # type: ignore[method-assign]
    viewer._images.clear()
    viewer._cache.clear()
    viewer._pending.clear()
    bar = viewer.verticalScrollBar()
    bar.setValue(bar.maximum() // 2)
    viewer._refresh()
    pages = [page for page, _k, _g in recorded[-1]]
    layout = viewer._layout
    assert layout is not None
    first, last = layout.visible_range(bar.value() - 12, viewer.viewport().height())
    visible = set(range(first, last + 1))
    split = len(visible & set(pages))
    assert set(pages[:split]) == visible & set(pages)  # primero todas las visibles
    assert any(page not in visible for page in pages[split:])  # luego el búfer


def test_a_scheduler_without_replace_queue_still_works(qtbot: QtBot, tmp_path: Path) -> None:
    window = _ready(qtbot, tmp_path, texts=["a", "b", "c"])
    viewer = window.viewer
    assert viewer is not None
    qtbot.waitUntil(lambda: 0 in viewer._images, timeout=TIMEOUT_MS)

    class Double:
        def __init__(self, real: RenderScheduler) -> None:
            self.real = real
            self.submitted: list[tuple[int, int, int]] = []

        @property
        def generation(self) -> int:
            return self.real.generation

        def submit(self, page: int, key: int, generation: int) -> None:
            self.submitted.append((page, key, generation))

        def bump_generation(self) -> int:
            return self.real.bump_generation()

    real = viewer._scheduler
    double = Double(real)
    viewer._scheduler = double  # type: ignore[assignment]
    try:
        viewer._images.clear()
        viewer._cache.clear()
        viewer._pending.clear()
        viewer._refresh()
        first = list(double.submitted)
        assert first and [job[0] for job in first][0] == 0
        viewer._refresh()
        assert double.submitted == first  # lo ya pedido no se repite con un doble que solo conoce ``submit``
    finally:
        viewer._scheduler = real  # el cierre de la ventana necesita el planificador real


def test_the_viewer_still_renders_pages_end_to_end(qtbot: QtBot, tmp_path: Path) -> None:
    window = _ready(qtbot, tmp_path, texts=[f"p {n}" for n in range(1, 13)])
    viewer = window.viewer
    assert viewer is not None
    qtbot.waitUntil(lambda: 0 in viewer._images, timeout=TIMEOUT_MS)
    bar = viewer.verticalScrollBar()
    bar.setValue(bar.maximum())
    last = viewer.total_pages - 1
    qtbot.waitUntil(lambda: last in viewer._images, timeout=TIMEOUT_MS)
    assert viewer._scheduler.pending_pages() == []


# -- Eliminar páginas ---------------------------------------------------------------------------------------------


class _PreviewEngine:
    def open(self, path: Path) -> _Handle:
        return _Handle(60)

    def page_size_pt(self, doc: object, index: int) -> tuple[float, float]:
        return SIZE_PT

    def render_page(self, doc: object, index: int, zoom_key: int) -> RenderedPage:
        return RenderedPage(index, zoom_key, 20, 28, b"\xc0" * (20 * 28 * 3))


def _delete_dialog(qtbot: QtBot, pages: int, show: bool = True) -> RangePreviewDialog:
    dialog = RangePreviewDialog(
        _PreviewEngine(), Path("d.pdf"), [list(range(pages))], PreviewMode.DELETE, total_pages=80  # type: ignore[arg-type]
    )
    qtbot.addWidget(dialog)
    if show:
        dialog.show()
        qtbot.waitExposed(dialog)
        _settle(qtbot)
    return dialog


def _settle(qtbot: QtBot) -> None:
    for _ in range(8):
        QApplication.processEvents()
        qtbot.wait(15)


def _widen(qtbot: QtBot, dialog: RangePreviewDialog, width: int) -> None:
    dialog.resize(width, dialog.height())
    _settle(qtbot)


def _spare(dialog: RangePreviewDialog) -> int:
    """Alto libre dentro del área de desplazamiento sobre lo que realmente mide el contenido."""
    return dialog.scroll_area.viewport().height() - dialog._content_height()


def _rows(dialog: RangePreviewDialog, cells: int) -> int:
    return -(-cells // dialog.grid_columns())


def _assert_hugs(dialog: RangePreviewDialog) -> None:
    assert dialog.minimumHeight() == dialog.maximumHeight() == dialog.height()  # alto fijo
    assert dialog.scroll_area.verticalScrollBar().maximum() == 0  # todo cabe: sin barra vertical
    if dialog.height() > MIN_HEIGHT_DELETE:  # en el mínimo, el contenido es más bajo que el tope
        assert abs(_spare(dialog)) <= 8, _spare(dialog)  # ni franja vacía ni contenido recortado


def test_delete_is_born_with_a_fixed_height_before_being_shown(qtbot: QtBot) -> None:
    dialog = _delete_dialog(qtbot, 12, show=False)
    assert not dialog.isVisible()
    assert dialog.minimumHeight() == dialog.maximumHeight() >= MIN_HEIGHT_DELETE  # ya fijado en __init__
    assert dialog.minimumWidth() == 800 and dialog.maximumWidth() > 800  # el ancho sigue libre


def test_the_height_never_depends_on_the_unsettled_viewport(qtbot: QtBot, monkeypatch: object) -> None:
    dialog = _delete_dialog(qtbot, 12)
    expected = dialog.height()
    dialog.scroll_area.viewport().resize(dialog.scroll_area.viewport().width(), 5)  # viewport sin asentar
    dialog._compact_height()
    assert dialog.height() == expected  # el cálculo no resta el alto del área de desplazamiento


def test_delete_hugs_its_content_at_three_two_and_one_rows(qtbot: QtBot) -> None:
    dialog = _delete_dialog(qtbot, 40)  # 12 miniaturas + «+28 más»: 13 celdas
    cells = len(dialog.group_frames[0].thumbs) + 1
    assert cells == 13 and len(dialog.group_frames[0].thumbs) == 12
    heights: dict[int, int] = {}
    for width in (800, 1050, 1700):
        _widen(qtbot, dialog, width)
        assert dialog.width() == width  # el ancho se puede cambiar siempre
        rows = _rows(dialog, cells)
        heights[rows] = dialog.height()
        _assert_hugs(dialog)
    assert set(heights) == {3, 2, 1}  # 6, 7+ y 13+ columnas
    assert heights[3] > heights[2] >= heights[1]  # menos filas, menos alto (o el mínimo)
    assert heights[2] > MIN_HEIGHT_DELETE and abs(heights[3] - heights[2]) >= 100  # una fila entera menos


def test_narrowing_again_brings_the_height_back(qtbot: QtBot) -> None:
    dialog = _delete_dialog(qtbot, 40)
    tall = dialog.height()
    _widen(qtbot, dialog, 1700)
    assert dialog.height() < tall
    _widen(qtbot, dialog, 800)
    assert dialog.height() == tall
    _assert_hugs(dialog)


def test_a_one_pixel_drag_never_breaks_the_fit(qtbot: QtBot) -> None:
    dialog = _delete_dialog(qtbot, 40)
    fixed = dialog.height()
    dialog.resize(dialog.width() + 1, fixed + 1)  # arrastre de una esquina: también mueve el alto
    _settle(qtbot)
    assert dialog.height() == fixed  # el alto sigue siendo el del contenido
    _widen(qtbot, dialog, 1700)
    _assert_hugs(dialog)  # y el ajuste sigue vivo


def test_no_trailing_stretch_in_delete_but_split_keeps_it(qtbot: QtBot) -> None:
    from PySide6.QtWidgets import QSpacerItem

    def stretches(dialog: RangePreviewDialog) -> int:
        layout = dialog._groups_layout
        return sum(1 for i in range(layout.count()) if isinstance(layout.itemAt(i), QSpacerItem))

    delete = _delete_dialog(qtbot, 4, show=False)
    split = RangePreviewDialog(None, Path("d.pdf"), [[0, 1], [2]], PreviewMode.SPLIT)
    qtbot.addWidget(split)
    assert stretches(delete) == 0 and stretches(split) == 1


def test_the_compact_height_respects_the_screen_limit_and_the_minimum(qtbot: QtBot) -> None:
    from PySide6.QtGui import QGuiApplication

    screen = QGuiApplication.primaryScreen()
    assert screen is not None
    limit = int(screen.availableGeometry().height() * 0.9)
    for pages in (1, 12):
        dialog = _delete_dialog(qtbot, pages)
        assert MIN_HEIGHT_DELETE <= dialog.height() <= max(limit, MIN_HEIGHT_DELETE)


def test_content_height_counts_visible_widgets_without_the_trailing_stretch(qtbot: QtBot) -> None:
    dialog = _delete_dialog(qtbot, 12)
    frame_height = dialog.group_frames[0].sizeHint().height()
    margins = dialog._groups_layout.contentsMargins()
    content = dialog._content_height()
    assert content > frame_height  # la nota inferior también cuenta
    assert content < frame_height + 200 + margins.top() + margins.bottom()  # y ningún estiramiento sobrante


def test_split_and_extract_keep_a_free_height(qtbot: QtBot) -> None:
    for mode in (PreviewMode.EXTRACT, PreviewMode.SPLIT):
        dialog = RangePreviewDialog(None, Path("d.pdf"), [[0, 1, 2]], mode)
        qtbot.addWidget(dialog)
        dialog.show()
        _settle(qtbot)
        assert dialog.minimumHeight() == 480 and dialog.maximumHeight() > 480
        dialog.resize(dialog.width(), 640)
        _settle(qtbot)
        assert dialog.height() == 640


def test_with_the_real_stylesheet_every_row_count_hugs_without_hitting_the_minimum(qtbot: QtBot) -> None:
    from ui.styles.loader import apply_light_theme, apply_theme

    app = QApplication.instance()
    assert isinstance(app, QApplication)
    assert apply_theme(app)
    try:
        dialog = _delete_dialog(qtbot, 40)
        seen: dict[int, int] = {}
        for width in (800, 1050, 1700):
            _widen(qtbot, dialog, width)
            seen[_rows(dialog, 13)] = dialog.height()
            assert dialog.height() > MIN_HEIGHT_DELETE  # el contenido manda, no el tope inferior
            assert abs(_spare(dialog)) <= 8, (width, _spare(dialog))
            assert dialog.scroll_area.verticalScrollBar().maximum() == 0
        assert set(seen) == {3, 2, 1} and seen[3] > seen[2] > seen[1]
    finally:
        app.setStyleSheet("")
        apply_light_theme(app)
