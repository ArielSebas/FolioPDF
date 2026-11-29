"""Desplazamiento rápido con el botón central del ratón en el visor."""
from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from pytestqt.qtbot import QtBot

from tests.unit.ui.test_search_and_toc import TIMEOUT_MS, _make_pdf, _open, _ready, _window
from ui import strings_es
from ui.dialogs.shortcuts_dialog import ShortcutsDialog
from ui.viewer.viewer_widget import (
    AUTOSCROLL_DEAD_ZONE_PX,
    AUTOSCROLL_MAX_STEP_PX,
    ViewerWidget,
    autoscroll_velocity,
)

MIDDLE = Qt.MouseButton.MiddleButton
LEFT = Qt.MouseButton.LeftButton
NO_MOD = Qt.KeyboardModifier.NoModifier
TEXTS = [f"página {n}" for n in range(1, 13)]


def _viewer(qtbot: QtBot, tmp_path: Path) -> ViewerWidget:
    window = _ready(qtbot, tmp_path, texts=TEXTS)
    viewer = window.viewer
    assert viewer is not None
    qtbot.waitUntil(lambda: viewer.verticalScrollBar().maximum() > 0, timeout=TIMEOUT_MS)
    return viewer


def _center(viewer: ViewerWidget) -> QPoint:
    return viewer.viewport().rect().center()


def _middle_click(viewer: ViewerWidget, point: QPoint) -> None:
    QTest.mouseClick(viewer.viewport(), MIDDLE, NO_MOD, point)


def _move(viewer: ViewerWidget, point: QPoint) -> None:
    QTest.mouseMove(viewer.viewport(), point)


def _steps(viewer: ViewerWidget, count: int) -> None:
    for _ in range(count):
        viewer.autoscroll_step()


# -- velocidad --------------------------------------------------------------------------------------
def test_velocity_has_a_dead_zone_and_grows_with_distance() -> None:
    for distance in range(-AUTOSCROLL_DEAD_ZONE_PX, AUTOSCROLL_DEAD_ZONE_PX + 1):
        assert autoscroll_velocity(distance) == 0.0
    near, far = autoscroll_velocity(30), autoscroll_velocity(120)
    assert 0 < near < far
    assert autoscroll_velocity(-120) == -far
    assert autoscroll_velocity(100_000) == AUTOSCROLL_MAX_STEP_PX


def test_velocity_accelerates_progressively_far_from_the_origin() -> None:
    edge = AUTOSCROLL_DEAD_ZONE_PX
    near = [autoscroll_velocity(edge + d) for d in (1, 5, 10)]
    assert all(0 < speed < 3 for speed in near)  # control fino cerca de la zona muerta
    distances = [40, 80, 160, 240, 320]
    speeds = [autoscroll_velocity(d) for d in distances]
    assert speeds == sorted(speeds) and len(set(speeds)) == len(speeds)
    gains = [b - a for a, b in zip(speeds, speeds[1:])]
    assert gains == sorted(gains)  # cada tramo suma más que el anterior: progresivo, no lineal
    assert autoscroll_velocity(320) > 10 * autoscroll_velocity(40)
    assert autoscroll_velocity(320) > 60  # supera el tope anterior (60 px por tick)
    assert AUTOSCROLL_MAX_STEP_PX >= 200
    assert autoscroll_velocity(edge) == 0.0 and autoscroll_velocity(-edge) == 0.0


# -- activar y desplazar ----------------------------------------------------------------------------
def test_middle_click_activates_autoscroll_at_the_click_point(qtbot: QtBot, tmp_path: Path) -> None:
    viewer = _viewer(qtbot, tmp_path)
    point = _center(viewer) + QPoint(-40, 20)
    _middle_click(viewer, point)
    assert viewer.autoscroll_active
    assert viewer._auto_origin == point
    assert viewer.viewport().cursor().shape() == Qt.CursorShape.SizeAllCursor


def test_indicator_is_drawn_at_the_origin(qtbot: QtBot, tmp_path: Path) -> None:
    viewer = _viewer(qtbot, tmp_path)
    point = _center(viewer)
    before: QImage = viewer.viewport().grab().toImage()
    _middle_click(viewer, point)
    after: QImage = viewer.viewport().grab().toImage()
    assert after.pixelColor(point.x(), point.y() - 9) != before.pixelColor(point.x(), point.y() - 9)
    far = QPoint(5, 5)
    assert after.pixelColor(far) == before.pixelColor(far)  # solo se dibuja alrededor del clic


def test_moving_below_or_above_scrolls_proportionally(qtbot: QtBot, tmp_path: Path) -> None:
    viewer = _viewer(qtbot, tmp_path)
    bar = viewer.verticalScrollBar()
    bar.setValue(bar.maximum() // 2)
    origin = _center(viewer)
    _middle_click(viewer, origin)
    start = bar.value()
    _move(viewer, origin + QPoint(0, 40))
    _steps(viewer, 10)
    slow = bar.value() - start
    assert slow > 0  # abajo: avanza
    _move(viewer, origin + QPoint(0, 160))
    mid = bar.value()
    _steps(viewer, 10)
    fast = bar.value() - mid
    assert fast > slow * 2  # más lejos, más rápido
    _move(viewer, origin + QPoint(0, -100))
    top = bar.value()
    _steps(viewer, 10)
    assert bar.value() < top  # arriba: retrocede


def test_dead_zone_stops_scrolling(qtbot: QtBot, tmp_path: Path) -> None:
    viewer = _viewer(qtbot, tmp_path)
    bar = viewer.verticalScrollBar()
    bar.setValue(bar.maximum() // 2)
    origin = _center(viewer)
    _middle_click(viewer, origin)
    _move(viewer, origin + QPoint(3, AUTOSCROLL_DEAD_ZONE_PX - 1))
    before = bar.value()
    _steps(viewer, 20)
    assert bar.value() == before and viewer.autoscroll_active


def test_timer_scrolls_on_its_own(qtbot: QtBot, tmp_path: Path) -> None:
    viewer = _viewer(qtbot, tmp_path)
    bar = viewer.verticalScrollBar()
    origin = _center(viewer)
    _middle_click(viewer, origin)
    _move(viewer, origin + QPoint(0, 120))
    start = bar.value()
    qtbot.waitUntil(lambda: bar.value() > start + 20, timeout=3000)


def test_horizontal_scroll_when_available(qtbot: QtBot, tmp_path: Path) -> None:
    viewer = _viewer(qtbot, tmp_path)
    viewer.set_zoom(40_000)  # 400 %: la página no cabe a lo ancho
    qtbot.waitUntil(lambda: viewer.horizontalScrollBar().maximum() > 0, timeout=TIMEOUT_MS)
    hbar = viewer.horizontalScrollBar()
    hbar.setValue(0)
    origin = _center(viewer)
    _middle_click(viewer, origin)
    _move(viewer, origin + QPoint(120, 0))
    _steps(viewer, 10)
    assert hbar.value() > 0


# -- desactivar ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("button", [LEFT, MIDDLE, Qt.MouseButton.RightButton])
def test_any_click_stops_autoscroll(qtbot: QtBot, tmp_path: Path, button: Qt.MouseButton) -> None:
    viewer = _viewer(qtbot, tmp_path)
    _middle_click(viewer, _center(viewer))
    assert viewer.autoscroll_active
    QTest.mousePress(viewer.viewport(), button, NO_MOD, _center(viewer) + QPoint(50, 50))
    assert not viewer.autoscroll_active
    QTest.mouseRelease(viewer.viewport(), button, NO_MOD, _center(viewer) + QPoint(50, 50))
    assert not viewer.autoscroll_active


def test_escape_stops_autoscroll(qtbot: QtBot, tmp_path: Path) -> None:
    viewer = _viewer(qtbot, tmp_path)
    _middle_click(viewer, _center(viewer))
    QTest.keyClick(viewer, Qt.Key.Key_Escape)
    assert not viewer.autoscroll_active
    bar = viewer.verticalScrollBar()
    before = bar.value()
    _steps(viewer, 5)
    assert bar.value() == before


def test_holding_moving_and_releasing_the_middle_button_stops(qtbot: QtBot, tmp_path: Path) -> None:
    viewer = _viewer(qtbot, tmp_path)
    view = viewer.viewport()
    origin = _center(viewer)
    QTest.mousePress(view, MIDDLE, NO_MOD, origin)
    assert viewer.autoscroll_active
    _move(viewer, origin + QPoint(0, 60))
    QTest.mouseRelease(view, MIDDLE, NO_MOD, origin + QPoint(0, 60))
    assert not viewer.autoscroll_active


def test_short_middle_click_keeps_it_active(qtbot: QtBot, tmp_path: Path) -> None:
    viewer = _viewer(qtbot, tmp_path)
    view = viewer.viewport()
    origin = _center(viewer)
    QTest.mousePress(view, MIDDLE, NO_MOD, origin)
    _move(viewer, origin + QPoint(2, 3))  # dentro de la zona muerta
    QTest.mouseRelease(view, MIDDLE, NO_MOD, origin + QPoint(2, 3))
    assert viewer.autoscroll_active
    _move(viewer, origin + QPoint(0, 80))  # sin botón pulsado: sigue y desplaza
    assert viewer.autoscroll_active


def test_changing_the_pdf_or_losing_focus_stops(qtbot: QtBot, tmp_path: Path) -> None:
    window = _ready(qtbot, tmp_path, texts=TEXTS)
    viewer = window.viewer
    assert viewer is not None
    qtbot.waitUntil(lambda: viewer.verticalScrollBar().maximum() > 0, timeout=TIMEOUT_MS)
    _middle_click(viewer, _center(viewer))
    _open(qtbot, window, _make_pdf(tmp_path / "otro.pdf", texts=TEXTS))
    assert not viewer.autoscroll_active
    qtbot.waitUntil(lambda: viewer.verticalScrollBar().maximum() > 0, timeout=TIMEOUT_MS)
    _middle_click(viewer, _center(viewer))
    assert viewer.autoscroll_active and viewer.hasFocus()
    viewer.clearFocus()  # la ventana o el visor pierden el foco
    assert not viewer.autoscroll_active
    _middle_click(viewer, _center(viewer))
    viewer.hide()
    assert not viewer.autoscroll_active


def test_without_a_document_the_middle_button_does_nothing(qtbot: QtBot) -> None:
    window = _window(qtbot)
    viewer = window.viewer
    assert viewer is not None
    _middle_click(viewer, QPoint(20, 20))
    assert not viewer.autoscroll_active


# -- documentación ------------------------------------------------------------------------------------
def test_shortcuts_dialog_documents_the_middle_click(qtbot: QtBot) -> None:
    viewer_group = dict(dict(strings_es.Shortcuts.GROUPS)[strings_es.Shortcuts.GROUP_VIEWER])
    assert viewer_group["Clic central + mover"] == "Desplazamiento rápido en el visor"
    dialog = ShortcutsDialog()
    qtbot.addWidget(dialog)
    keys = [label.text() for label in dialog.key_labels]
    actions = [label.text() for label in dialog.action_labels]
    assert "Clic central + mover" in keys
    assert "Desplazamiento rápido en el visor" in actions
