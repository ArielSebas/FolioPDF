"""Miniaturas de documentos que mezclan páginas verticales y horizontales.

Regresión: con ``uniformItemSizes`` Qt calculaba el alto de todos los elementos a partir de la
página horizontal (icono más bajo) y el número de las páginas verticales quedaba fuera.
"""
from __future__ import annotations

import threading
from itertools import permutations
from pathlib import Path

import pytest
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QImage
from pytestqt.qtbot import QtBot

from application.ports.pdf_engine import PdfInfo, RenderedPage
from ui.viewer.thumbnail_panel import THUMB_HEIGHT, THUMB_WIDTH, ThumbnailPanel, fit_in_box

SIZES_PT = [(595.0, 842.0), (595.0, 842.0), (842.0, 595.0), (612.0, 792.0)]


class _Handle:
    def __init__(self) -> None:
        self.info = PdfInfo(len(SIZES_PT), False, False, True)
        self.closed = False

    def close(self) -> None:
        self.closed = True


class _Engine:
    """Devuelve imágenes con la proporción real de cada página."""

    def __init__(self) -> None:
        self.handles: list[_Handle] = []
        self.threads: set[str] = set()

    def open(self, path: Path) -> _Handle:
        handle = _Handle()
        self.handles.append(handle)
        return handle

    def render_page(self, doc: object, index: int, zoom_key: int) -> RenderedPage:
        self.threads.add(threading.current_thread().name)
        width_pt, height_pt = SIZES_PT[index]
        width = max(1, round(width_pt * zoom_key / 10_000))
        height = max(1, round(height_pt * zoom_key / 10_000))
        return RenderedPage(index, zoom_key, width, height, b"\xff" * (width * height * 3))


class _NoEngine:
    def open(self, path: Path) -> object:
        raise RuntimeError("sin motor: las miniaturas se entregan a mano")


def _deliver(panel: ThumbnailPanel, page: int) -> None:
    width_pt, height_pt = SIZES_PT[page]
    scale = THUMB_WIDTH / width_pt * 1.4
    width, height = round(width_pt * scale), round(height_pt * scale)
    rendered = RenderedPage(page, 1, width, height, b"\xff" * (width * height * 3))
    panel._on_ready(panel._generation.value, page, rendered)


def _assert_every_number_fits(panel: ThumbnailPanel) -> None:
    text_height = panel.fontMetrics().height()
    icons = {panel.item(row).icon().actualSize(panel.iconSize()) for row in range(panel.count())}
    assert icons == {QSize(THUMB_WIDTH, THUMB_HEIGHT)}  # todas las cajas miden lo mismo
    for row in range(panel.count()):
        item = panel.item(row)
        rect = panel.visualItemRect(item)
        assert item.text() == str(row + 1)
        assert item.textAlignment() & Qt.AlignmentFlag.AlignHCenter
        # Caja de la miniatura + línea del número caben en el espacio reservado del elemento.
        assert rect.height() >= THUMB_HEIGHT + text_height, (row + 1, rect.height())


@pytest.mark.parametrize("order", list(permutations(range(len(SIZES_PT))))[::5])
def test_page_numbers_stay_visible_with_mixed_orientations(qtbot: QtBot, order: tuple[int, ...]) -> None:
    panel = ThumbnailPanel(_NoEngine())  # type: ignore[arg-type]
    qtbot.addWidget(panel)
    panel.resize(170, 700)
    panel.show()
    panel.set_document(Path("mixto.pdf"), SIZES_PT)
    for page in order:
        _deliver(panel, page)
    panel.doItemsLayout()  # como ocurre en vivo al llegar miniaturas y redimensionar
    panel.set_current_page(order[-1] + 1)
    _assert_every_number_fits(panel)


def test_background_loading_keeps_numbers_visible_and_closes_handles(qtbot: QtBot) -> None:
    engine = _Engine()
    panel = ThumbnailPanel(engine, buffer=len(SIZES_PT))  # type: ignore[arg-type]
    qtbot.addWidget(panel)
    panel.resize(170, 700)
    panel.show()
    panel.set_document(Path("mixto.pdf"), SIZES_PT)
    qtbot.waitUntil(lambda: len(panel.loaded_pages()) == len(SIZES_PT), timeout=10_000)
    panel.doItemsLayout()
    _assert_every_number_fits(panel)
    assert len(engine.handles) == 1 and not engine.handles[0].closed  # un solo manejador, abierto
    assert engine.threads and threading.main_thread().name not in engine.threads
    assert panel.shutdown()
    assert all(handle.closed for handle in engine.handles)  # y se cierra al terminar


def _solid(width: int, height: int) -> QImage:
    image = QImage(width, height, QImage.Format.Format_RGB888)
    image.fill(QColor("#ff0000"))
    return image


@pytest.mark.parametrize(("width", "height"), [(96, 136), (136, 96), (300, 100), (50, 400)])
def test_fit_in_box_keeps_proportion_in_a_fixed_box(qtbot: QtBot, width: int, height: int) -> None:
    del qtbot
    pixmap = fit_in_box(_solid(width, height), THUMB_WIDTH, THUMB_HEIGHT)
    assert (pixmap.width(), pixmap.height()) == (THUMB_WIDTH, THUMB_HEIGHT)
    image = pixmap.toImage()
    red = [
        (x, y)
        for y in range(image.height())
        for x in range(image.width())
        if image.pixelColor(x, y).red() > 200 and image.pixelColor(x, y).green() < 60
    ]
    xs, ys = [x for x, _ in red], [y for _, y in red]
    drawn_w, drawn_h = max(xs) - min(xs) + 1, max(ys) - min(ys) + 1
    assert abs(drawn_w / drawn_h - width / height) < 0.08  # sin deformar
    assert max(ys) >= THUMB_HEIGHT - 3  # apoyada abajo: el número queda justo debajo
    assert abs((min(xs) + max(xs)) / 2 - THUMB_WIDTH / 2) <= 1.5  # centrada en horizontal


def _ink_rows(pixmap_image: QImage) -> tuple[int, int]:
    rows = [
        y
        for y in range(pixmap_image.height())
        for x in range(pixmap_image.width())
        if pixmap_image.pixelColor(x, y).red() > 200 and pixmap_image.pixelColor(x, y).green() < 60
    ]
    return min(rows), max(rows)


@pytest.mark.parametrize(("width", "height"), [(136, 96), (300, 100), (96, 136)])
def test_fit_in_box_can_center_vertically(qtbot: QtBot, width: int, height: int) -> None:
    del qtbot
    pixmap = fit_in_box(_solid(width, height), THUMB_WIDTH, THUMB_HEIGHT, Qt.AlignmentFlag.AlignVCenter)
    assert (pixmap.width(), pixmap.height()) == (THUMB_WIDTH, THUMB_HEIGHT)
    top, bottom = _ink_rows(pixmap.toImage())
    assert abs((top + bottom) / 2 - THUMB_HEIGHT / 2) <= 1.5


def test_fit_in_box_can_align_top_and_keeps_bottom_as_default(qtbot: QtBot) -> None:
    del qtbot
    top_aligned = fit_in_box(_solid(300, 100), THUMB_WIDTH, THUMB_HEIGHT, Qt.AlignmentFlag.AlignTop)
    assert _ink_rows(top_aligned.toImage())[0] <= 3
    default = fit_in_box(_solid(300, 100), THUMB_WIDTH, THUMB_HEIGHT)
    assert _ink_rows(default.toImage())[1] >= THUMB_HEIGHT - 3  # ThumbnailPanel no cambia