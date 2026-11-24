"""Regresión del aborto nativo: nada de Qt se toca ni se destruye fuera del hilo de la UI.

Causa reproducida: la recolección automática de ciclos de Python se ejecutaba en el hilo del
``QThreadPool`` (Pillow creando objetos) y destruía allí envoltorios de widgets de diálogos ya
cerrados. Además, el visor y las miniaturas emitían señales de Qt desde sus hilos.
"""
from __future__ import annotations

import gc
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QWidget
from pytestqt.qtbot import QtBot

from application.cancellation import CancellationToken
from application.messages_es import MessageCatalog
from application.operation_registry import OperationRegistry
from application.ports.pdf_engine import PdfInfo, RenderedPage
from application.progress import ProgressCallback
from domain.progress import ProgressUpdate
from ui.gc_guard import MainThreadGarbageCollector
from ui.viewer.render_scheduler import RenderScheduler
from ui.viewer.thumbnail_panel import ThumbnailPanel
from ui.workers.qt_operation_runner import QtOperationRunner

TIMEOUT_MS = 10_000
PAGES = 12


class _Handle:
    def __init__(self, pages: int) -> None:
        self.info = PdfInfo(pages, False, False, True)
        self.closed_in: list[str] = []

    def close(self) -> None:
        self.closed_in.append(threading.current_thread().name)

    def __enter__(self) -> _Handle:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


class _Engine:
    """Motor mínimo: registra en qué hilo se le llama."""

    def __init__(self) -> None:
        self.render_threads: set[str] = set()
        self.handles: list[_Handle] = []

    def open(self, path: Path) -> _Handle:
        handle = _Handle(PAGES)
        self.handles.append(handle)
        return handle

    def page_size_pt(self, doc: object, index: int) -> tuple[float, float]:
        return 200.0, 280.0

    def render_page(self, doc: object, index: int, zoom_key: int) -> RenderedPage:
        self.render_threads.add(threading.current_thread().name)
        width, height = 20, 28
        return RenderedPage(index, zoom_key, width, height, b"\xff" * (width * height * 3))


class _CyclicDialog(QDialog):
    """Como los diálogos reales: guarda un método propio y queda en un ciclo al cerrarse."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.callback = self.accept


@pytest.fixture
def gc_runs() -> Iterator[list[str]]:
    threads: list[str] = []

    def record(phase: str, info: dict[str, int]) -> None:
        if phase == "start":
            threads.append(threading.current_thread().name)

    gc.callbacks.append(record)
    yield threads
    gc.callbacks.remove(record)


def test_collector_disables_automatic_gc_and_restores_it(qtbot: QtBot) -> None:
    del qtbot
    assert gc.isenabled()
    collector = MainThreadGarbageCollector(interval_ms=10)
    collector.start()
    try:
        assert collector.active and not gc.isenabled()
    finally:
        collector.stop()
    assert gc.isenabled() and not collector.active


def test_worker_allocations_never_trigger_gc_outside_the_ui_thread(
    qtbot: QtBot, gc_runs: list[str]
) -> None:
    owner = QWidget()
    qtbot.addWidget(owner)
    collector = MainThreadGarbageCollector(interval_ms=10)
    collector.start()
    runner = QtOperationRunner(OperationRegistry(), MessageCatalog())
    try:
        for _ in range(5):  # basura cíclica con envoltorios de widgets, como los diálogos cerrados
            _CyclicDialog(owner)

        def allocate_cycles(progress: ProgressCallback, token: CancellationToken) -> object:
            for index in range(60_000):  # supera de sobra el umbral de la generación 0
                node: list[object] = []
                node.append(node)
                if index % 5_000 == 0:
                    progress(ProgressUpdate.of(index, 60_000, "Creando objetos"))
            return None

        handle = runner.start(allocate_cycles, ["ciclos.pdf"])
        with qtbot.waitSignal(handle.signals.finished, timeout=TIMEOUT_MS):
            pass
        qtbot.waitUntil(lambda: len(gc_runs) > 0, timeout=TIMEOUT_MS)
    finally:
        runner.shutdown()
        collector.stop()
    assert gc_runs and set(gc_runs) == {threading.main_thread().name}


def test_render_scheduler_emits_only_from_the_ui_thread(qtbot: QtBot) -> None:
    engine = _Engine()
    scheduler = RenderScheduler(engine)  # type: ignore[arg-type]
    ui_thread = threading.current_thread()
    emit_threads: list[threading.Thread] = []
    rendered: list[int] = []
    direct = Qt.ConnectionType.DirectConnection
    scheduler.opened.connect(lambda *_: emit_threads.append(threading.current_thread()), direct)
    scheduler.rendered.connect(lambda *_: emit_threads.append(threading.current_thread()), direct)
    scheduler.rendered.connect(lambda page, *_: rendered.append(page))
    try:
        with qtbot.waitSignal(scheduler.opened, timeout=TIMEOUT_MS):
            scheduler.open(Path("doc.pdf"))
        generation = scheduler.generation
        for _round in range(20):  # zoom y scroll rápidos: muchos trabajos, algunos obsoletos
            for page in range(PAGES):
                scheduler.submit(page, 10_000, generation)
            generation = scheduler.bump_generation()
        for page in range(PAGES):
            scheduler.submit(page, 10_000, generation)
        qtbot.waitUntil(lambda: len(set(rendered)) == PAGES, timeout=TIMEOUT_MS)
    finally:
        scheduler.shutdown()
    assert emit_threads and all(thread is ui_thread for thread in emit_threads)
    assert engine.render_threads and ui_thread.name not in engine.render_threads


def test_thumbnail_panel_delivers_in_the_ui_thread_and_closes_its_handles(qtbot: QtBot) -> None:
    engine = _Engine()
    panel = ThumbnailPanel(engine, buffer=PAGES)  # type: ignore[arg-type]
    qtbot.addWidget(panel)
    panel.resize(160, 600)
    panel.show()
    ui_thread = threading.current_thread()
    ready_threads: list[threading.Thread] = []
    original = panel._on_ready

    def spy(generation: int, page: int, result: RenderedPage | None) -> None:
        ready_threads.append(threading.current_thread())
        original(generation, page, result)

    panel._on_ready = spy  # type: ignore[method-assign]
    try:
        panel.set_document(Path("doc.pdf"), [(200.0, 280.0)] * PAGES)
        qtbot.waitUntil(lambda: len(panel.loaded_pages()) == PAGES, timeout=TIMEOUT_MS)
    finally:
        panel.shutdown()
    assert ready_threads and all(thread is ui_thread for thread in ready_threads)
    assert engine.handles and all(handle.closed_in for handle in engine.handles)
    assert engine.render_threads and ui_thread.name not in engine.render_threads
