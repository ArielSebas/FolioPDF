"""Arrastre múltiple en «Unir» e «Imágenes a PDF»: vista previa compacta y movimiento en bloque."""
from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QMimeData, QPoint, QPointF, QRect, QSize, Qt
from PySide6.QtGui import QColor, QDropEvent, QImage, QPixmap
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from ui.widgets.image_list_widget import ImageListWidget
from ui.widgets.merge_list_widget import MergeListWidget
from ui.widgets.reorderable_file_list import (
    DRAG_BADGE_PX,
    DRAG_MIME,
    STACK_OFFSET_PX,
    ReorderableFileList,
    compose_drag_pixmap,
    drag_layout,
)

LEFT = Qt.MouseButton.LeftButton
NO_MOD = Qt.KeyboardModifier.NoModifier
_ACCENT_RGB = (0x1D, 0x4E, 0xD8)


def _merge(qtbot: QtBot, count: int = 5) -> MergeListWidget:
    widget = MergeListWidget()
    qtbot.addWidget(widget)
    widget.resize(900, widget.height())
    widget.show()
    widget.add_paths([Path(f"{name}.pdf") for name in "abcdefgh"[:count]])
    QApplication.processEvents()
    return widget


def _images(qtbot: QtBot, folder: Path, count: int = 5) -> ImageListWidget:
    paths = []
    for name in "abcdefgh"[:count]:
        path = folder / f"{name}.png"
        image = QImage(16, 16, QImage.Format.Format_RGB32)
        image.fill(0x22AA55)
        image.save(str(path))
        paths.append(path)
    widget = ImageListWidget()
    qtbot.addWidget(widget)
    widget.resize(900, 360)
    widget.show()
    widget.add_paths(paths)
    widget.wait_for_thumbnails()
    QApplication.processEvents()
    return widget


def _stems(widget: ReorderableFileList) -> list[str]:
    return [path.stem for path in widget.paths()]


def _select(widget: ReorderableFileList, rows: list[int]) -> None:
    widget.clearSelection()
    for row in rows:
        widget.item(row).setSelected(True)
    widget.setCurrentRow(rows[0], widget.selectionModel().SelectionFlag.NoUpdate)


def _drop_at(widget: ReorderableFileList, point: QPoint) -> None:
    mime = QMimeData()
    mime.setData(DRAG_MIME, b"")
    event = QDropEvent(QPointF(point), Qt.DropAction.MoveAction, mime, LEFT, NO_MOD)
    # Igual que Qt: la fuente es la propia lista; se atiende en _drop_internal.
    widget._drop_internal(event)


def _after(widget: ReorderableFileList, row: int) -> QPoint:
    rect = widget.visualItemRect(widget.item(row))
    return QPoint(rect.right() - 2, rect.center().y())


def _before(widget: ReorderableFileList, row: int) -> QPoint:
    rect = widget.visualItemRect(widget.item(row))
    return QPoint(rect.left() + 2, rect.center().y())


@pytest.fixture(params=["merge", "images"])
def any_list(request: pytest.FixtureRequest, qtbot: QtBot, tmp_path: Path) -> ReorderableFileList:
    if request.param == "merge":
        return _merge(qtbot)
    return _images(qtbot, tmp_path)


def test_non_contiguous_selection_moves_together_to_the_end(any_list: ReorderableFileList) -> None:
    _select(any_list, [0, 2])
    _drop_at(any_list, _after(any_list, 4))
    assert _stems(any_list) == ["b", "d", "e", "a", "c"]  # a antes que c, como al principio
    assert sorted(any_list.row(item) for item in any_list.selectedItems()) == [3, 4]


def test_non_contiguous_selection_moves_together_to_the_start(any_list: ReorderableFileList) -> None:
    _select(any_list, [2, 4])
    _drop_at(any_list, _before(any_list, 0))
    assert _stems(any_list) == ["c", "e", "a", "b", "d"]


def test_block_dropped_in_the_middle_keeps_relative_order(any_list: ReorderableFileList) -> None:
    _select(any_list, [0, 4])
    _drop_at(any_list, _after(any_list, 2))  # entre «c» y «d»
    assert _stems(any_list) == ["b", "c", "a", "e", "d"]


def test_dropping_a_block_inside_itself_changes_nothing(any_list: ReorderableFileList) -> None:
    _select(any_list, [1, 2])
    changes: list[int] = []
    any_list.order_changed.connect(lambda: changes.append(1))
    _drop_at(any_list, _after(any_list, 1))
    assert _stems(any_list) == ["a", "b", "c", "d", "e"] and changes == []


def test_single_card_drag_still_works(any_list: ReorderableFileList) -> None:
    _select(any_list, [0])
    _drop_at(any_list, _after(any_list, 2))
    assert _stems(any_list) == ["b", "c", "a", "d", "e"]


def test_badges_are_renumbered_after_a_block_move(qtbot: QtBot) -> None:
    widget = _merge(qtbot)
    _select(widget, [0, 2])
    _drop_at(widget, _after(widget, 4))
    # La insignia sale de la fila: el primer elemento movido ahora es el n.º 4.
    assert [widget.row(widget.item(row)) + 1 for row in range(widget.count())] == [1, 2, 3, 4, 5]
    assert widget.item(3).text() == "a.pdf" and widget.item(4).text() == "c.pdf"


def test_block_move_emits_order_changed_once(any_list: ReorderableFileList) -> None:
    _select(any_list, [0, 2])
    changes: list[int] = []
    any_list.order_changed.connect(lambda: changes.append(1))
    _drop_at(any_list, _after(any_list, 4))
    assert changes == [1]


def _has_accent(image: QImage) -> bool:
    for x in range(image.width() - DRAG_BADGE_PX, image.width()):
        for y in range(DRAG_BADGE_PX):
            color = image.pixelColor(x, y)
            if (color.red(), color.green(), color.blue()) == _ACCENT_RGB and color.alpha() > 200:
                return True
    return False


def test_single_drag_pixmap_is_just_the_card(any_list: ReorderableFileList) -> None:
    _select(any_list, [1])
    pixmap = any_list.build_drag_pixmap(any_list.drag_rows())
    card = any_list.visualItemRect(any_list.item(1))
    assert (pixmap.width(), pixmap.height()) == (card.width(), card.height())


def test_multi_drag_pixmap_is_compact_and_has_a_count_badge(any_list: ReorderableFileList) -> None:
    _select(any_list, [0, 2, 4])  # muy separados: la vista de Qt tendría huecos
    rows = any_list.drag_rows()
    assert rows == [0, 2, 4]
    pixmap = any_list.build_drag_pixmap(rows)
    card = any_list.visualItemRect(any_list.item(0))
    spread = any_list.visualItemRect(any_list.item(4)).right() - card.left()
    layout = drag_layout(card.size(), 3)
    assert layout.canvas == pixmap.deviceIndependentSize().toSize()
    assert pixmap.width() == card.width() + STACK_OFFSET_PX * 2 < spread  # compacta: sin huecos
    assert pixmap.height() == card.height() + STACK_OFFSET_PX * 2 + DRAG_BADGE_PX // 2
    assert _has_accent(pixmap.toImage())  # insignia azul con el número


def test_drag_rows_fall_back_to_the_current_card(any_list: ReorderableFileList) -> None:
    any_list.clearSelection()
    any_list.setCurrentRow(3, any_list.selectionModel().SelectionFlag.NoUpdate)
    assert any_list.drag_rows() == [3]


def test_external_drop_still_appends_files(qtbot: QtBot) -> None:
    from PySide6.QtCore import QUrl

    widget = _merge(qtbot, 2)
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile("C:/x/nuevo.pdf")])
    event = QDropEvent(QPointF(5, 5), Qt.DropAction.CopyAction, mime, LEFT, NO_MOD)
    widget.dropEvent(event)
    assert _stems(widget) == ["a", "b", "nuevo"]


def test_start_drag_uses_the_compact_pixmap_and_lists_every_row(
    any_list: ReorderableFileList, monkeypatch: pytest.MonkeyPatch
) -> None:
    import ui.widgets.reorderable_file_list as module

    captured: dict[str, object] = {}

    class _FakeDrag:
        def __init__(self, source: object) -> None:
            captured["source"] = source

        def setMimeData(self, mime: QMimeData) -> None:
            captured["rows"] = bytes(mime.data(DRAG_MIME).data()).decode()

        def setPixmap(self, pixmap: object) -> None:
            captured["pixmap"] = pixmap

        def setHotSpot(self, point: QPoint) -> None:
            captured["hotspot"] = point

        def exec(self, action: Qt.DropAction) -> Qt.DropAction:
            captured["during"] = list(any_list._drag_rows)
            return action

    monkeypatch.setattr(module, "QDrag", _FakeDrag)
    _select(any_list, [0, 2])
    any_list.startDrag(Qt.DropAction.MoveAction)
    assert captured["source"] is any_list
    assert captured["rows"] == "0,2" and captured["during"] == [0, 2]
    card = any_list.visualItemRect(any_list.item(0))
    pixmap = captured["pixmap"]
    assert pixmap.width() < card.width() * 2  # type: ignore[attr-defined]
    assert any_list._drag_rows == []  # se limpia al terminar

def test_multi_drag_preview_shows_the_first_selected_card_even_from_a_later_card(
    any_list: ReorderableFileList, monkeypatch: pytest.MonkeyPatch
) -> None:
    grabbed: list[QRect] = []
    viewport = any_list.viewport()
    original_grab = viewport.grab

    def spy(rect: QRect) -> object:
        grabbed.append(QRect(rect))
        return original_grab(rect)

    monkeypatch.setattr(viewport, "grab", spy)
    _select(any_list, [1, 3, 4])  # «b», «d», «e»
    any_list.setCurrentRow(4, any_list.selectionModel().SelectionFlag.NoUpdate)  # se pulsa «e»
    pixmap = any_list.build_drag_pixmap(any_list.drag_rows())
    assert grabbed == [any_list.visualItemRect(any_list.item(1))]  # al frente va «b»
    assert _has_accent(pixmap.toImage())  # con la insignia de cantidad
    grabbed.clear()
    any_list.clearSelection()
    any_list.item(4).setSelected(True)
    any_list.build_drag_pixmap(any_list.drag_rows())
    assert grabbed == [any_list.visualItemRect(any_list.item(4))]  # uno solo: esa tarjeta

# -- HiDPI: misma geometría a cualquier escala -----------------------------------------------------
_CARD_LOGICAL = QSize(108, 84)
_CARD_COLOR = QColor("#FF00FF")  # color de prueba que no usa la pila ni la insignia


def _card(dpr: float) -> QPixmap:
    """Tarjeta como la que devuelve ``viewport().grab`` a esa escala: física = lógica × dpr."""
    pixmap = QPixmap(round(_CARD_LOGICAL.width() * dpr), round(_CARD_LOGICAL.height() * dpr))
    pixmap.setDevicePixelRatio(dpr)
    pixmap.fill(_CARD_COLOR)
    return pixmap


def _at(image: QImage, point: QPoint, dpr: float) -> QColor:
    """Color en un punto lógico (la imagen está en píxeles físicos)."""
    return image.pixelColor(int(point.x() * dpr), int(point.y() * dpr))


def _same_rgb(color: QColor, expected: QColor) -> bool:
    """Mismo color salvo la ligera transparencia (0,92) de la tarjeta, que deja ver un poco la
    capa de detrás."""
    channels = zip(
        (color.red(), color.green(), color.blue()),
        (expected.red(), expected.green(), expected.blue()),
    )
    return all(abs(a - b) <= 32 for a, b in channels) and color.alpha() > 200


def _is_accent(color: QColor) -> bool:
    return (color.red(), color.green(), color.blue()) == _ACCENT_RGB and color.alpha() > 200


@pytest.mark.parametrize("dpr", [1.0, 1.25, 1.5, 2.0])
def test_drag_pixmap_geometry_is_consistent_at_every_scale(dpr: float) -> None:
    layout = drag_layout(_CARD_LOGICAL, 4)
    pixmap = compose_drag_pixmap(_card(dpr), 4)
    assert pixmap.devicePixelRatio() == dpr
    assert pixmap.deviceIndependentSize().toSize() == layout.canvas  # mismo tamaño lógico
    assert (pixmap.width(), pixmap.height()) == (
        round(layout.canvas.width() * dpr),
        round(layout.canvas.height() * dpr),
    )
    image = pixmap.toImage()
    card = layout.card
    assert card.size() == _CARD_LOGICAL  # la tarjeta frontal no se encoge
    # Las cuatro esquinas interiores de la tarjeta frontal son de la tarjeta (no queda arriba a
    # la izquierda más pequeña, como pasaba al 125 % / 150 %).
    for corner in (
        card.topLeft() + QPoint(2, 14),
        card.bottomLeft() + QPoint(2, -2),
        card.bottomRight() + QPoint(-14, -2),
        card.center(),
    ):
        assert _same_rgb(_at(image, corner, dpr), _CARD_COLOR), (dpr, corner)
    # Pila: pegada justo detrás, a unos pocos px.
    assert [layer.topLeft() - card.topLeft() for layer in layout.layers] == [
        QPoint(2 * STACK_OFFSET_PX, 2 * STACK_OFFSET_PX),
        QPoint(STACK_OFFSET_PX, STACK_OFFSET_PX),
    ]
    behind = card.bottomRight() + QPoint(STACK_OFFSET_PX, STACK_OFFSET_PX - 6)
    assert _at(image, behind, dpr).alpha() > 0
    assert not _same_rgb(_at(image, behind, dpr), _CARD_COLOR)
    # Insignia: centrada en la esquina superior derecha visible de la tarjeta frontal.
    assert layout.badge is not None
    corner = QPoint(card.right() - 4 + 1, card.top() + 4)
    assert abs(layout.badge.center().x() - corner.x()) <= 1
    assert abs(layout.badge.center().y() - corner.y()) <= 1
    assert _is_accent(_at(image, layout.badge.center() + QPoint(0, 8), dpr))
    assert layout.badge.right() < layout.canvas.width()  # no se sale del lienzo
    # Hotspot bajo el centro de la tarjeta frontal, en píxeles lógicos.
    assert layout.hotspot == card.center()


def test_same_logical_layout_at_100_and_150_percent() -> None:
    small, large = compose_drag_pixmap(_card(1.0), 3), compose_drag_pixmap(_card(1.5), 3)
    assert small.deviceIndependentSize() == large.deviceIndependentSize()
    assert large.width() == round(small.width() * 1.5)


def test_single_card_keeps_its_own_pixmap_and_centered_hotspot() -> None:
    card = _card(1.5)
    assert compose_drag_pixmap(card, 1) is card
    layout = drag_layout(_CARD_LOGICAL, 1)
    assert layout.badge is None and layout.layers == ()
    assert layout.hotspot == QRect(QPoint(0, 0), _CARD_LOGICAL).center()


def test_start_drag_hotspot_is_in_logical_pixels(
    any_list: ReorderableFileList, monkeypatch: pytest.MonkeyPatch
) -> None:
    import ui.widgets.reorderable_file_list as module

    captured: dict[str, QPoint] = {}

    class _FakeDrag:
        def __init__(self, source: object) -> None:
            pass

        def setMimeData(self, mime: QMimeData) -> None:
            pass

        def setPixmap(self, pixmap: QPixmap) -> None:
            captured["size"] = pixmap.deviceIndependentSize().toSize()  # type: ignore[assignment]

        def setHotSpot(self, point: QPoint) -> None:
            captured["hotspot"] = point

        def exec(self, action: Qt.DropAction) -> Qt.DropAction:
            return action

    monkeypatch.setattr(module, "QDrag", _FakeDrag)
    _select(any_list, [0, 2, 3])
    any_list.startDrag(Qt.DropAction.MoveAction)
    card = any_list.visualItemRect(any_list.item(0)).size()
    assert captured["hotspot"] == drag_layout(card, 3).hotspot