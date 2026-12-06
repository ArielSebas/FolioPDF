"""Miniaturas del selector de páginas: un manejador persistente, cola priorizada y cierre limpio."""
from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from ui.widgets.page_picker_widget import PagePickerWidget

from .test_page_picker_widget import _Engine, _make


def settle(picker: PagePickerWidget) -> None:
    picker.wait_for_thumbnails()
    QApplication.processEvents()


def test_the_document_is_opened_once_for_the_whole_session(qtbot: QtBot) -> None:
    engine = _Engine(800)
    picker, _ = _make(qtbot, 800, engine=engine)
    qtbot.waitUntil(lambda: picker.loaded_thumbnails() > 0, timeout=5000)
    bar = picker.grid.verticalScrollBar()
    for value in (bar.maximum() // 4, bar.maximum() // 2, bar.maximum(), 0):
        bar.setValue(value)
        picker.load_visible()
        settle(picker)
    assert len(engine.handles) == 1 and not engine.handles[0].closed
    assert picker._scheduler is not None and picker._scheduler.open_count == 1
    picker.shutdown()
    assert engine.handles[0].closed


def test_visible_pages_go_first_and_only_the_missing_ones_are_requested(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = _Engine(800)
    picker, _ = _make(qtbot, 800, engine=engine)
    qtbot.waitUntil(lambda: picker.loaded_thumbnails() > 0, timeout=5000)
    settle(picker)
    scheduler = picker._scheduler
    assert scheduler is not None
    captured: list[list[tuple[int, int]]] = []
    original = scheduler.request

    def spy(jobs: list[tuple[int, int]]) -> None:
        captured.append(list(jobs))
        original(jobs)

    monkeypatch.setattr(scheduler, "request", spy)
    bar = picker.grid.verticalScrollBar()
    bar.setValue(bar.maximum() // 2)
    picker.load_visible()
    pages = [page for page, _key in captured[-1]]
    visible = picker.visible_rows(0)
    assert visible and set(pages[: len(visible)]) == set(visible)  # las que se ven, primero
    assert set(pages) <= set(picker.visible_rows())  # y nada fuera de la ventana con margen
    assert not set(pages) & picker._rendered  # lo que ya está no se vuelve a pedir
    assert all(key == 0 for _page, key in captured[-1])  # el zoom lo decide cada página


def test_a_new_request_replaces_the_old_queue_so_a_fast_scroll_drops_stale_pages(
    qtbot: QtBot,
) -> None:
    engine = _Engine(800)
    picker, _ = _make(qtbot, 800, engine=engine)
    scheduler = picker._scheduler
    assert scheduler is not None
    bar = picker.grid.verticalScrollBar()
    bar.setValue(bar.maximum() // 3)
    picker.load_visible()
    bar.setValue(bar.maximum())
    picker.load_visible()
    settle(picker)
    last_page = 799
    assert last_page in engine.rendered  # la ventana final se renderizó
    assert scheduler.pending_pages() == []


def test_shutdown_closes_the_document_and_nothing_is_requested_afterwards(qtbot: QtBot) -> None:
    engine = _Engine(400)
    picker, _ = _make(qtbot, 400, engine=engine)
    picker.load_visible()
    picker.shutdown()
    assert all(handle.closed for handle in engine.handles)
    opened, rendered = len(engine.handles), len(engine.rendered)
    picker.load_visible()
    bar = picker.grid.verticalScrollBar()
    bar.setValue(bar.maximum())
    picker.resize(600, 500)
    QTest.qWait(200)
    assert len(engine.handles) == opened and len(engine.rendered) == rendered


def test_shutdown_is_idempotent_and_safe_without_an_engine(qtbot: QtBot) -> None:
    picker, _ = _make(qtbot, 5)
    picker.shutdown()
    picker.shutdown()
    assert picker.wait_for_thumbnails() is True and picker.loaded_thumbnails() == 0


def test_thumbnails_are_rendered_by_a_single_worker_thread(qtbot: QtBot) -> None:
    import threading

    engine = _Engine(300)
    picker, _ = _make(qtbot, 300, engine=engine)
    qtbot.waitUntil(lambda: picker.loaded_thumbnails() > 3, timeout=5000)
    assert len(engine.threads) == 1 and threading.current_thread().name not in engine.threads
    picker.shutdown()


# -- visible_rows sin recorrer todos los elementos ------------------------------------------------


@pytest.mark.parametrize("margin", [0, 1, 2])
def test_visible_rows_matches_the_geometry_scan_at_every_scroll_position(
    qtbot: QtBot, margin: int
) -> None:
    from PySide6.QtCore import QRect

    picker, _ = _make(qtbot, 300)
    bar = picker.grid.verticalScrollBar()
    viewport = picker.grid.viewport()
    for value in (0, 37, bar.maximum() // 3, bar.maximum() // 2, bar.maximum()):
        bar.setValue(value)
        height = viewport.height()
        area = QRect(0, -margin * height, viewport.width(), height * (1 + 2 * margin))
        expected = [
            index
            for index in range(300)
            if area.intersects(picker.grid.visualItemRect(picker.grid.item(index)))
        ]
        assert picker.visible_rows(margin) == expected


def test_visible_rows_does_not_query_every_item(qtbot: QtBot) -> None:
    picker, _ = _make(qtbot, 800)
    calls = 0
    original = picker.grid.visualItemRect

    def counting(item: object) -> object:
        nonlocal calls
        calls += 1
        return original(item)  # type: ignore[arg-type]

    picker.grid.visualItemRect = counting  # type: ignore[method-assign]
    picker.grid.verticalScrollBar().setValue(picker.grid.verticalScrollBar().maximum() // 2)
    rows = picker.visible_rows()
    assert rows and calls < 60  # búsqueda binaria: ~2 · log2(800), no 800 consultas


def test_visible_rows_of_an_empty_picker_is_empty(qtbot: QtBot) -> None:
    picker, _ = _make(qtbot, 0)
    assert picker.visible_rows() == [] and picker.loaded_thumbnails() == 0
    picker.load_visible()  # sin páginas ni motor no hace nada


def test_the_picker_without_a_source_never_creates_a_scheduler(qtbot: QtBot, tmp_path: Path) -> None:
    picker = PagePickerWidget(5, None, tmp_path / "d.pdf")
    qtbot.addWidget(picker)
    assert picker._scheduler is None
