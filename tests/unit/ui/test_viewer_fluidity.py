"""Fluidez del visor: miniaturas con un manejador, lectura nocturna sin tirón y zoom sin huecos."""
from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from application.ports.pdf_engine import PdfInfo, RenderedPage
from domain.config import AppearanceConfig
from domain.theme import resolve_theme_tokens
from tests.unit.ui.test_search_and_toc import TIMEOUT_MS, _ready
from ui.styles.loader import apply_light_theme, apply_theme
from ui.viewer.night_reading import NIGHT_BACKGROUND
from ui.viewer.thumbnail_panel import (
    ICON_BATCH_ROWS,
    THUMB_HEIGHT,
    THUMB_WIDTH,
    ThumbnailPanel,
)
from ui.viewer.viewer_widget import ViewerWidget
from ui.viewer.zoom_bar import DRAG_EMIT_INTERVAL_MS, ZoomBar

SIZE_PT = (200.0, 280.0)
BG = NIGHT_BACKGROUND.name()


# -- miniaturas: un manejador y cola priorizada -------------------------------------------------------


class _Handle:
    def __init__(self, pages: int) -> None:
        self.info = PdfInfo(pages, False, False, True)
        self.closed = False

    def close(self) -> None:
        self.closed = True


class _Engine:
    """Cuenta aperturas y deja bloquear el render de una página concreta."""

    def __init__(self, pages: int) -> None:
        self.pages = pages
        self.opens = 0
        self.handles: list[_Handle] = []
        self.rendered: list[int] = []
        self.render_handles: set[int] = set()
        self.gate: threading.Event | None = None
        self.started = threading.Event()
        self._lock = threading.Lock()

    def open(self, path: Path) -> _Handle:
        with self._lock:
            self.opens += 1
            handle = _Handle(self.pages)
            self.handles.append(handle)
        return handle

    def page_size_pt(self, doc: object, index: int) -> tuple[float, float]:
        return SIZE_PT

    def render_page(self, doc: _Handle, index: int, zoom_key: int) -> RenderedPage:
        assert not doc.closed
        with self._lock:
            self.rendered.append(index)
            self.render_handles.add(id(doc))
        if len(self.rendered) == 1 and self.gate is not None:
            self.started.set()
            self.gate.wait(10)
        return RenderedPage(index, zoom_key, 20, 28, b"\xc0" * (20 * 28 * 3))


def _panel(qtbot: QtBot, engine: _Engine, pages: int, buffer: int = 3, height: int = 300) -> ThumbnailPanel:
    panel = ThumbnailPanel(engine, buffer=buffer)  # type: ignore[arg-type]
    qtbot.addWidget(panel)
    panel.resize(170, height)
    panel.show()
    panel.set_document(Path("doc.pdf"), [SIZE_PT] * pages)
    return panel


def test_the_document_is_opened_once_however_many_refreshes_and_scrolls(qtbot: QtBot) -> None:
    engine = _Engine(60)
    panel = _panel(qtbot, engine, 60, buffer=60)
    qtbot.waitUntil(lambda: len(panel.loaded_pages()) == 60, timeout=TIMEOUT_MS)
    bar = panel.verticalScrollBar()
    for value in (bar.maximum(), 0, bar.maximum() // 2, bar.maximum(), 0):
        bar.setValue(value)
        panel._refresh()
        panel.resize(panel.width() + 1, panel.height())
    panel.flush()
    assert engine.opens == 1 and len(engine.handles) == 1  # sin reabrir por cada lote
    assert panel._scheduler.open_count == 1
    assert len(engine.render_handles) == 1  # y todo se renderizó con ese mismo manejador
    assert sorted(engine.rendered) == list(range(60))  # sin repetir páginas
    assert not engine.handles[0].closed
    assert panel.shutdown() and engine.handles[0].closed


def test_jumping_far_away_drops_the_old_queue_and_serves_the_visible_rows_first(qtbot: QtBot) -> None:
    engine = _Engine(500)
    engine.gate = threading.Event()
    panel = _panel(qtbot, engine, 500)
    qtbot.waitUntil(engine.started.is_set, timeout=TIMEOUT_MS)  # la página 0 está en curso (bloqueada)
    assert 0 not in panel.loaded_pages()
    queued_before = panel._scheduler.pending_pages()
    assert queued_before and max(queued_before) < 20  # lo que había pendiente: el inicio
    bar = panel.verticalScrollBar()
    bar.setValue(bar.maximum())  # salto rápido al final
    assert panel._scheduler.pending_pages() == queued_before  # el aviso espera a que el scroll se asiente
    panel.flush()  # dispara la petición agrupada
    queued = panel._scheduler.pending_pages()
    assert queued and min(queued) > 400  # la cola vieja se descartó
    first, last = panel._visible_rows()
    assert first > 400 and queued[0] in range(first, last + 1)  # empieza por lo visible
    visible = list(range(first, last + 1))
    assert sorted(queued[: len(visible)]) == visible  # primero todas las visibles, luego el búfer
    engine.gate.set()
    qtbot.waitUntil(lambda: set(visible) <= panel.loaded_pages(), timeout=TIMEOUT_MS)
    panel._scheduler.wait_idle()
    assert engine.rendered[0] == 0  # solo terminó la página en curso
    assert all(page > 400 for page in engine.rendered[1:])  # y saltó de inmediato a la zona nueva
    assert engine.opens == 1


def test_pages_that_left_the_view_unrendered_can_be_requested_again(qtbot: QtBot) -> None:
    engine = _Engine(500)
    engine.gate = threading.Event()
    panel = _panel(qtbot, engine, 500)
    qtbot.waitUntil(engine.started.is_set, timeout=TIMEOUT_MS)
    bar = panel.verticalScrollBar()
    bar.setValue(bar.maximum())
    panel.flush()  # la petición agrupada sale antes de soltar al hilo
    engine.gate.set()
    qtbot.waitUntil(lambda: bool(panel.loaded_pages() & set(range(480, 500))), timeout=TIMEOUT_MS)
    panel._scheduler.wait_idle()
    assert 1 not in panel.loaded_pages()  # se descartó antes de renderizarse
    bar.setValue(0)  # la persona regresa
    qtbot.waitUntil(lambda: 1 in panel.loaded_pages(), timeout=TIMEOUT_MS)
    assert engine.opens == 1


def test_a_new_document_resets_the_queue_and_opens_once_more(qtbot: QtBot) -> None:
    engine = _Engine(20)
    panel = _panel(qtbot, engine, 20, buffer=20)
    qtbot.waitUntil(lambda: len(panel.loaded_pages()) == 20, timeout=TIMEOUT_MS)
    panel.set_document(Path("otro.pdf"), [SIZE_PT] * 10)
    qtbot.waitUntil(lambda: len(panel.loaded_pages()) == 10, timeout=TIMEOUT_MS)
    panel._scheduler.wait_idle()
    assert engine.opens == 2  # una apertura por documento
    assert engine.handles[0].closed and not engine.handles[1].closed  # el anterior se cerró
    assert panel.shutdown() and all(handle.closed for handle in engine.handles)


def test_clear_document_and_shutdown_close_the_handle(qtbot: QtBot) -> None:
    engine = _Engine(10)
    panel = _panel(qtbot, engine, 10, buffer=10)
    qtbot.waitUntil(lambda: len(panel.loaded_pages()) == 10, timeout=TIMEOUT_MS)
    panel.clear_document()
    assert panel._scheduler.wait_idle()
    assert engine.handles[0].closed and panel.loaded_pages() == frozenset()
    assert panel._scheduler.pending_pages() == []
    again = _Engine(5)
    other = _panel(qtbot, again, 5, buffer=5)
    qtbot.waitUntil(lambda: len(other.loaded_pages()) == 5, timeout=TIMEOUT_MS)
    assert other.shutdown()
    assert again.handles[0].closed and other.count() == 0


def test_shutdown_while_rendering_closes_the_handle_and_stops_the_queue(qtbot: QtBot) -> None:
    engine = _Engine(300)
    engine.gate = threading.Event()
    panel = _panel(qtbot, engine, 300)
    qtbot.waitUntil(engine.started.is_set, timeout=TIMEOUT_MS)
    threading.Timer(0.1, engine.gate.set).start()
    assert panel.shutdown()
    assert engine.handles[0].closed and len(engine.rendered) < 300
    assert panel._scheduler.pending_pages() == []


def test_an_engine_that_cannot_open_the_file_does_not_hang_or_retry(qtbot: QtBot) -> None:
    class Broken(_Engine):
        def open(self, path: Path) -> _Handle:
            self.opens += 1
            raise RuntimeError("sin acceso")

    engine = Broken(4)
    panel = _panel(qtbot, engine, 4, buffer=4)
    qtbot.waitUntil(lambda: len(panel.loaded_pages()) == 4, timeout=TIMEOUT_MS)  # cargadas, sin imagen
    assert engine.opens == 1 and panel._originals == {}
    panel.shutdown()


# -- miniaturas: lectura nocturna ------------------------------------------------------------------------------


class _NoEngine:
    def open(self, path: Path) -> object:
        raise RuntimeError("las miniaturas se entregan a mano")


def _loaded_panel(qtbot: QtBot, rows: int = 120) -> ThumbnailPanel:
    panel = ThumbnailPanel(_NoEngine())  # type: ignore[arg-type]
    qtbot.addWidget(panel)
    panel.resize(170, 300)
    panel.show()
    panel.set_document(Path("largo.pdf"), [SIZE_PT] * rows)
    for page in range(rows):
        pixels = bytes([255, 255, 255]) * (60 * 84)
        panel._on_ready(panel._generation.value, page, RenderedPage(page, 1, 60, 84, pixels))
    return panel


def _center(panel: ThumbnailPanel, row: int) -> str:
    image = panel.item(row).icon().pixmap(THUMB_WIDTH, THUMB_HEIGHT).toImage()
    return image.pixelColor(image.width() // 2, image.height() // 2).name()


def test_toggling_night_mode_updates_the_visible_rows_at_once_and_the_rest_in_batches(qtbot: QtBot) -> None:
    panel = _loaded_panel(qtbot)
    first, last = panel._visible_rows()
    assert _center(panel, first) == "#ffffff"
    panel.set_night_mode(True)
    visible = range(first, last + 1)
    assert all(_center(panel, row) == BG for row in visible)  # inmediato
    assert panel._stale and panel._icon_timer.isActive()  # el resto queda para lotes pequeños
    far = max(panel._stale)
    assert _center(panel, far) == "#ffffff"  # todavía sin actualizar
    before = len(panel._stale)
    panel._process_icon_batch()
    assert before - len(panel._stale) == ICON_BATCH_ROWS  # un lote pequeño por turno
    panel.flush()
    assert not panel._stale and not panel._icon_timer.isActive()
    assert all(_center(panel, row) == BG for row in range(panel.count()))


def test_the_batches_finish_by_themselves_through_the_event_loop(qtbot: QtBot) -> None:
    panel = _loaded_panel(qtbot)
    panel.set_night_mode(True)
    qtbot.waitUntil(lambda: not panel._stale, timeout=TIMEOUT_MS)
    assert _center(panel, panel.count() - 1) == BG


def test_alternating_reuses_the_cached_icons_and_restores_the_originals_exactly(qtbot: QtBot) -> None:
    panel = _loaded_panel(qtbot, 40)
    originals = {row: panel.item(row).icon().pixmap(THUMB_WIDTH, THUMB_HEIGHT).toImage() for row in range(40)}
    light_icon = panel._light_icons[3]
    panel.set_night_mode(True)
    panel.flush()
    dark_icon = panel._dark_icons[3]
    assert panel._light_icons[3] is light_icon  # el icono claro sigue guardado
    panel.set_night_mode(False)
    panel.flush()
    assert panel.item(3).icon().cacheKey() == light_icon.cacheKey()  # el mismo icono, sin reconstruirlo
    assert all(
        panel.item(row).icon().pixmap(THUMB_WIDTH, THUMB_HEIGHT).toImage() == originals[row] for row in range(40)
    )
    panel.set_night_mode(True)
    panel.flush()
    assert panel._dark_icons[3] is dark_icon and panel.item(3).icon().cacheKey() == dark_icon.cacheKey()


def test_rows_entering_the_view_with_a_stale_icon_are_fixed_on_demand(qtbot: QtBot) -> None:
    panel = _loaded_panel(qtbot)
    panel.set_night_mode(True)
    bar = panel.verticalScrollBar()
    bar.setValue(bar.maximum())  # el valueChanged llama a _refresh
    first, last = panel._visible_rows()
    assert all(_center(panel, row) == BG for row in range(first, last + 1))
    assert not set(range(first, last + 1)) & panel._stale
    panel.flush()


def test_changing_the_mode_again_cancels_the_pending_batches(qtbot: QtBot) -> None:
    panel = _loaded_panel(qtbot)
    panel.set_night_mode(True)
    panel.set_night_mode(False)
    panel.flush()
    assert not panel._stale and all(_center(panel, row) == "#ffffff" for row in range(panel.count()))


def test_closing_the_document_cancels_icon_work_and_clears_the_caches(qtbot: QtBot) -> None:
    panel = _loaded_panel(qtbot)
    panel.set_night_mode(True)
    assert panel._stale
    panel.clear_document()
    assert not panel._stale and not panel._icon_timer.isActive()
    assert panel._light_icons == {} and panel._dark_icons == {}
    panel.flush()  # no hay nada que hacer ni falla


def test_placeholders_follow_the_mode_for_rows_without_an_image(qtbot: QtBot) -> None:
    panel = ThumbnailPanel(_NoEngine())  # type: ignore[arg-type]
    qtbot.addWidget(panel)
    panel.show()
    panel.set_document(Path("a.pdf"), [SIZE_PT] * 80)
    panel.set_night_mode(True)
    panel.flush()
    assert all(panel.item(row).icon().pixmap(THUMB_WIDTH, THUMB_HEIGHT).toImage().pixelColor(5, 5).name() == BG for row in range(80))
    panel.set_night_mode(False)
    panel.flush()
    assert panel.item(0).icon().pixmap(THUMB_WIDTH, THUMB_HEIGHT).toImage().pixelColor(5, 5).name() != BG


def test_a_theme_change_rebuilds_the_borders_of_the_cached_icons(qtbot: QtBot) -> None:
    panel = _loaded_panel(qtbot, 30)
    old = panel._light_icons[0]
    try:
        apply_theme(QApplication.instance(), tokens=resolve_theme_tokens(AppearanceConfig(theme_mode="dark")))  # type: ignore[arg-type]
        QApplication.processEvents()
        panel.flush()
        assert panel._light_icons.get(0) is not old  # se volvió a construir con el tema nuevo
    finally:
        app = QApplication.instance()
        assert isinstance(app, QApplication)
        app.setStyleSheet("")
        apply_light_theme(app)


# -- visor: el zoom no deja páginas vacías --------------------------------------------------------------------


def _viewer(qtbot: QtBot, tmp_path: Path) -> ViewerWidget:
    window = _ready(qtbot, tmp_path, texts=["texto negro bien visible", "dos", "tres"])
    viewer = window.viewer
    assert viewer is not None
    qtbot.waitUntil(lambda: 0 in viewer._images, timeout=TIMEOUT_MS)
    return viewer


def _hold_renders(viewer: ViewerWidget, monkeypatch: pytest.MonkeyPatch) -> None:
    """El nuevo render «tarda»: no se pide nada al motor hasta que se suelte."""
    monkeypatch.setattr(viewer._scheduler, "submit", lambda *args, **kwargs: None)
    monkeypatch.setattr(viewer._scheduler, "replace_queue", lambda *args, **kwargs: None)


def _page_area(viewer: ViewerWidget) -> tuple[QImage, int, int, int]:
    image = viewer.viewport().grab().toImage()
    layout = viewer._layout
    assert layout is not None
    width = viewer._widths_px[0]
    left = (image.width() - width) // 2
    top = 12 + layout.tops[0] - viewer.verticalScrollBar().value()
    return image, left, top, layout.page_heights_px[0]


def _darkest(viewer: ViewerWidget) -> int:
    image, left, top, height = _page_area(viewer)
    return min(
        image.pixelColor(x, y).lightness()
        for x in range(left + 2, left + viewer._widths_px[0] - 2, 2)
        for y in range(max(0, top + 2), min(image.height(), top + height - 2), 2)
    )


def _lightest(viewer: ViewerWidget) -> int:
    image, left, top, height = _page_area(viewer)
    return max(
        image.pixelColor(x, y).lightness()
        for x in range(left + 2, left + viewer._widths_px[0] - 2, 2)
        for y in range(max(0, top + 2), min(image.height(), top + height - 2), 2)
    )


def test_zoom_keeps_the_old_image_as_a_fallback_while_the_new_render_arrives(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    viewer = _viewer(qtbot, tmp_path)
    original = viewer._images[0]
    assert _darkest(viewer) < 80  # el texto negro se ve
    _hold_renders(viewer, monkeypatch)
    viewer.zoom_in()
    assert 0 not in viewer._images and viewer._page_image(0) is None  # sin imagen nítida todavía
    assert viewer._fallback_images[0] == (False, original)
    assert _darkest(viewer) < 80  # pero el texto sigue a la vista (la imagen vieja, escalada)
    assert _lightest(viewer) >= 250  # y la hoja sigue blanca
    viewer._fallback_images.clear()
    assert _darkest(viewer) >= 100  # sin respaldo solo queda el aviso gris «Cargando…»: el texto desaparece


def test_consecutive_zooms_keep_the_original_fallback(qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    viewer = _viewer(qtbot, tmp_path)
    original = viewer._images[0]
    _hold_renders(viewer, monkeypatch)
    viewer.zoom_in()
    viewer.zoom_in()
    viewer.zoom_out()
    assert viewer._fallback_images[0][1] is original
    assert _darkest(viewer) < 80
    assert set(viewer._fallback_images) <= set(viewer.requested_window() or ())  # solo la ventana


def test_the_fallback_is_released_when_the_sharp_image_arrives(qtbot: QtBot, tmp_path: Path) -> None:
    viewer = _viewer(qtbot, tmp_path)
    old = viewer._images[0]
    viewer.zoom_in()
    qtbot.waitUntil(lambda: 0 in viewer._images and viewer._images[0] is not old, timeout=TIMEOUT_MS)
    assert 0 not in viewer._fallback_images
    assert viewer._images[0].width() > old.width()
    assert _darkest(viewer) < 80


def test_night_zoom_never_flashes_white_and_keeps_the_text(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    viewer = _viewer(qtbot, tmp_path)
    viewer.set_night_mode(True)
    viewer.flush_night_filter()
    night_image = viewer._night_images[0][1]
    assert _lightest(viewer) >= 0xC0 and _darkest(viewer) < 0x40  # texto claro sobre fondo oscuro
    _hold_renders(viewer, monkeypatch)
    viewer.zoom_in()
    assert viewer._fallback_images[0] == (True, night_image)  # la versión nocturna ya filtrada
    image, left, top, height = _page_area(viewer)
    assert image.pixelColor(left + 4, top + 4).name() == BG  # ni un destello blanco
    assert _lightest(viewer) >= 0xC0  # el texto claro sigue visible
    pixels = {image.pixelColor(x, y).name() for x in range(left + 2, left + 200, 3) for y in range(top + 2, top + 150, 3)}
    assert "#ffffff" not in pixels


def test_night_fallback_is_replaced_by_the_filtered_sharp_image(qtbot: QtBot, tmp_path: Path) -> None:
    viewer = _viewer(qtbot, tmp_path)
    viewer.set_night_mode(True)
    viewer.flush_night_filter()
    old_night = viewer._night_images[0][1]
    viewer.zoom_in()
    qtbot.waitUntil(lambda: 0 in viewer._images, timeout=TIMEOUT_MS)
    viewer.flush_night_filter()
    qtbot.waitUntil(lambda: 0 not in viewer._fallback_images, timeout=TIMEOUT_MS)
    assert viewer._night_images[0][1] is not old_night and viewer._night_images[0][1].width() > old_night.width()


def test_changing_the_mode_never_shows_a_fallback_of_the_other_mode(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    viewer = _viewer(qtbot, tmp_path)
    _hold_renders(viewer, monkeypatch)
    viewer.zoom_in()
    assert viewer._fallback_images and viewer._fallback_images[0][0] is False
    viewer.set_night_mode(True)  # claro -> oscuro: el respaldo claro no debe verse
    assert viewer._fallback_images == {}
    image, left, top, _h = _page_area(viewer)
    assert image.pixelColor(left + 4, top + 4).name() == BG
    assert _lightest(viewer) < 0xE0  # ninguna parte clara de hoja blanca
    viewer.set_night_mode(False)  # oscuro -> claro
    assert viewer._fallback_images == {}


def test_a_fallback_flagged_for_the_other_mode_is_ignored_when_painting(qtbot: QtBot, tmp_path: Path) -> None:
    viewer = _viewer(qtbot, tmp_path)
    light = viewer._images[0]
    viewer.set_night_mode(True)
    viewer.flush_night_filter()
    viewer._images.pop(0)  # sin imagen: solo manda el respaldo
    viewer._night_images.clear()
    viewer._fallback_images[0] = (False, light)  # claro dentro de un visor nocturno
    image, left, top, _h = _page_area(viewer)
    assert image.pixelColor(left + 4, top + 4).name() == BG  # se ignora: nada de hoja blanca
    viewer._fallback_images.clear()


def test_closing_and_opening_documents_clears_the_fallbacks(qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    viewer = _viewer(qtbot, tmp_path)
    _hold_renders(viewer, monkeypatch)
    viewer.zoom_in()
    assert viewer._fallback_images
    viewer.close_document()
    assert viewer._fallback_images == {} and viewer._night_images == {}


def test_a_fresh_viewer_has_no_fallbacks_and_scrolling_does_not_create_any(qtbot: QtBot, tmp_path: Path) -> None:
    viewer = _viewer(qtbot, tmp_path)
    assert viewer._fallback_images == {}
    viewer.verticalScrollBar().setValue(viewer.verticalScrollBar().maximum())
    QApplication.processEvents()
    assert viewer._fallback_images == {}


# -- barra de zoom -----------------------------------------------------------------------------------------


def _bar(qtbot: QtBot) -> tuple[ZoomBar, list[int]]:
    bar = ZoomBar()
    qtbot.addWidget(bar)
    bar.set_document_open(True)
    bar.show()
    emitted: list[int] = []
    bar.zoom_changed.connect(emitted.append)
    return bar, emitted


def test_programmatic_and_keyboard_changes_emit_immediately(qtbot: QtBot) -> None:
    bar, emitted = _bar(qtbot)
    bar.slider.setValue(150)
    assert emitted == [15_000]  # sin esperar
    bar.slider.setFocus()
    QTest.keyClick(bar.slider, Qt.Key.Key_Right)
    assert len(emitted) == 2 and emitted[-1] == (150 + bar.slider.singleStep()) * 100
    bar.slider.setValue(100)
    assert emitted[-1] == 10_000 and bar.percent_label.text().startswith("100")


def test_set_zoom_never_emits_and_updates_the_label(qtbot: QtBot) -> None:
    bar, emitted = _bar(qtbot)
    bar.set_zoom(20_000)
    assert emitted == [] and "200" in bar.percent_label.text()


def test_dragging_groups_the_emissions_but_shows_the_percentage_at_once(qtbot: QtBot) -> None:
    bar, emitted = _bar(qtbot)
    bar.slider.setSliderDown(True)
    for value in (110, 120, 130, 140):
        bar.slider.setValue(value)
        assert str(value) in bar.percent_label.text()  # el número se ve al instante
    assert emitted == []  # todavía nada hacia el visor
    qtbot.waitUntil(lambda: bool(emitted), timeout=1000)
    assert emitted == [14_000]  # un solo aviso con el último valor
    bar.slider.setValue(160)
    bar.slider.setValue(170)
    qtbot.waitUntil(lambda: len(emitted) == 2, timeout=1000)
    assert emitted == [14_000, 17_000]
    bar.slider.setSliderDown(False)
    assert emitted == [14_000, 17_000]  # soltar en el mismo valor no repite


def test_releasing_delivers_the_final_value_immediately(qtbot: QtBot) -> None:
    bar, emitted = _bar(qtbot)
    bar.slider.setSliderDown(True)
    bar.slider.setValue(130)
    bar.slider.setValue(180)
    assert emitted == []
    bar.slider.setSliderDown(False)  # emite sliderReleased
    assert emitted == [18_000]
    qtbot.wait(DRAG_EMIT_INTERVAL_MS * 3)
    assert emitted == [18_000]  # el temporizador pendiente se canceló


def test_a_drag_that_ends_where_it_started_emits_nothing_extra(qtbot: QtBot) -> None:
    bar, emitted = _bar(qtbot)
    bar.slider.setSliderDown(True)
    bar.slider.setValue(130)
    bar.slider.setValue(100)  # vuelve al valor inicial antes del aviso
    bar.slider.setSliderDown(False)
    qtbot.wait(DRAG_EMIT_INTERVAL_MS * 3)
    assert emitted == []


def test_the_throttle_interval_is_short(qtbot: QtBot) -> None:
    assert 20 <= DRAG_EMIT_INTERVAL_MS <= 100
    bar, emitted = _bar(qtbot)
    started = time.monotonic()
    bar.slider.setSliderDown(True)
    bar.slider.setValue(120)
    qtbot.waitUntil(lambda: bool(emitted), timeout=1000)
    assert time.monotonic() - started < 0.5
    bar.slider.setSliderDown(False)


def test_the_zoom_buttons_still_work(qtbot: QtBot) -> None:
    bar, _emitted = _bar(qtbot)
    seen: list[str] = []
    bar.zoom_in_requested.connect(lambda: seen.append("in"))
    bar.zoom_out_requested.connect(lambda: seen.append("out"))
    bar.zoom_in_button.click()
    bar.zoom_out_button.click()
    assert seen == ["in", "out"]
