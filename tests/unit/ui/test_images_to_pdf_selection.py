"""«Imágenes a PDF»: selección múltiple, Supr/Backspace, «Quitar» y «Quitar todo» como en «Unir»."""
from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget
from pytestqt.qtbot import QtBot

from ui import strings_es
from ui.dialogs.images_to_pdf_dialog import ImagesToPdfDialog
from ui.widgets.image_list_widget import ImageListWidget

NO_MOD = Qt.KeyboardModifier.NoModifier
CTRL = Qt.KeyboardModifier.ControlModifier
SHIFT = Qt.KeyboardModifier.ShiftModifier
LEFT = Qt.MouseButton.LeftButton


def _images(folder: Path, count: int = 5) -> list[Path]:
    paths: list[Path] = []
    for name in "abcdefghij"[:count]:
        path = folder / f"{name}.png"
        image = QImage(20, 20, QImage.Format.Format_RGB32)
        image.fill(0xFF3366)
        assert image.save(str(path))
        paths.append(path)
    return paths


def _dialog(qtbot: QtBot, folder: Path, count: int = 5) -> ImagesToPdfDialog:
    dialog = ImagesToPdfDialog(_images(folder, count))
    qtbot.addWidget(dialog)
    dialog.resize(900, 520)
    dialog.show()
    dialog.list_widget.wait_for_thumbnails()
    QApplication.processEvents()
    return dialog


def _names(widget: ImageListWidget) -> list[str]:
    return [path.stem for path in widget.paths()]


def _center(widget: ImageListWidget, row: int) -> QPoint:
    return widget.visualItemRect(widget.item(row)).center()


def _selected(widget: ImageListWidget) -> list[int]:
    return sorted(widget.row(item) for item in widget.selectedItems())


def test_ctrl_click_and_shift_click_select_several_images(qtbot: QtBot, tmp_path: Path) -> None:
    dialog = _dialog(qtbot, tmp_path)
    widget = dialog.list_widget
    view = widget.viewport()
    QTest.mouseClick(view, LEFT, NO_MOD, _center(widget, 0))
    QTest.mouseClick(view, LEFT, CTRL, _center(widget, 2))
    QTest.mouseClick(view, LEFT, CTRL, _center(widget, 4))
    assert _selected(widget) == [0, 2, 4]
    QTest.mouseClick(view, LEFT, CTRL, _center(widget, 2))
    assert _selected(widget) == [0, 4]
    QTest.mouseClick(view, LEFT, NO_MOD, _center(widget, 1))
    QTest.mouseClick(view, LEFT, SHIFT, _center(widget, 3))
    assert _selected(widget) == [1, 2, 3]


def test_rubber_band_from_the_empty_background_selects_images(qtbot: QtBot, tmp_path: Path) -> None:
    dialog = _dialog(qtbot, tmp_path, 3)
    widget = dialog.list_widget
    view = widget.viewport()
    last = widget.visualItemRect(widget.item(2))
    start = QPoint(last.right() + 120, 4)  # fondo vacío, a la derecha de las tarjetas
    assert widget.itemAt(start) is None
    end = QPoint(widget.visualItemRect(widget.item(0)).center().x(), last.bottom() - 4)
    QTest.mousePress(view, LEFT, NO_MOD, start)
    for step in range(1, 11):
        QTest.mouseMove(
            view,
            QPoint(
                start.x() + (end.x() - start.x()) * step // 10,
                start.y() + (end.y() - start.y()) * step // 10,
            ),
        )
        QApplication.processEvents()
    QTest.mouseRelease(view, LEFT, NO_MOD, end)
    assert _selected(widget) == [0, 1, 2]


def test_pressing_a_card_selects_it_without_starting_a_rubber_band(
    qtbot: QtBot, tmp_path: Path
) -> None:
    dialog = _dialog(qtbot, tmp_path)
    widget = dialog.list_widget
    QTest.mouseClick(widget.viewport(), LEFT, NO_MOD, _center(widget, 1))
    QTest.mousePress(widget.viewport(), LEFT, NO_MOD, _center(widget, 2))
    assert _selected(widget) == [2]
    assert widget.state() is not widget.State.DragSelectingState
    QTest.mouseRelease(widget.viewport(), LEFT, NO_MOD, _center(widget, 2))
    assert widget.dragEnabled() and widget.acceptDrops()


def test_remove_button_removes_every_selected_image(qtbot: QtBot, tmp_path: Path) -> None:
    dialog = _dialog(qtbot, tmp_path)
    widget = dialog.list_widget
    assert not dialog.remove_button.isEnabled()
    widget.item(1).setSelected(True)
    widget.item(3).setSelected(True)
    assert dialog.remove_button.isEnabled()
    dialog.remove_button.click()
    assert _names(widget) == ["a", "c", "e"]
    assert not dialog.remove_button.isEnabled()
    widget.item(0).setSelected(True)
    dialog.remove_button.click()  # una sola imagen también funciona
    assert _names(widget) == ["c", "e"]


@pytest.mark.parametrize("key", [Qt.Key.Key_Delete, Qt.Key.Key_Backspace])
def test_delete_and_backspace_remove_selected_images_when_the_list_has_focus(
    qtbot: QtBot, tmp_path: Path, key: Qt.Key
) -> None:
    dialog = _dialog(qtbot, tmp_path)
    widget = dialog.list_widget
    widget.setFocus()
    widget.item(0).setSelected(True)
    widget.item(2).setSelected(True)
    QTest.keyClick(widget, key)
    assert _names(widget) == ["b", "d", "e"]
    QTest.keyClick(widget, key)  # sin selección no hace nada
    assert _names(widget) == ["b", "d", "e"]


def test_remove_all_button_state_and_effect(qtbot: QtBot, tmp_path: Path) -> None:
    dialog = ImagesToPdfDialog()
    qtbot.addWidget(dialog)
    dialog.show()
    button = dialog.remove_all_button
    assert button.text() == "Quitar todo" == strings_es.ImagesToPdfDialog.REMOVE_ALL
    assert 0 < len(button.toolTip()) <= strings_es.RIBBON_TOOLTIP_MAX_CHARS
    assert not button.isEnabled()  # lista vacía
    dialog.list_widget.add_paths(_images(tmp_path, 4))
    assert button.isEnabled() and dialog.create_button.isEnabled()
    button.click()
    assert dialog.images() == [] and dialog.list_widget.count() == 0
    assert not button.isEnabled() and not dialog.create_button.isEnabled()
    dialog.list_widget.wait_for_thumbnails()


def test_reordering_by_dragging_a_card_still_works(qtbot: QtBot, tmp_path: Path) -> None:
    dialog = _dialog(qtbot, tmp_path)
    widget = dialog.list_widget
    widget.move_to(0, 3)  # el arrastre interno termina en move_to (dominio: move_item)
    assert _names(widget) == ["b", "c", "d", "a", "e"]
    # La posición del cursor decide dónde se inserta (antes o después del centro de la tarjeta).
    assert widget.target_row_for(_center(widget, 0) - QPoint(20, 0)) == 0
    assert widget.target_row_for(_center(widget, 4) + QPoint(20, 0)) == 5
    assert widget.dragEnabled() and widget.acceptDrops()


def test_external_drop_of_image_files_still_adds_them(qtbot: QtBot, tmp_path: Path) -> None:
    initial = tmp_path / "pre"
    initial.mkdir()
    dialog = _dialog(qtbot, initial, 2)
    widget = dialog.list_widget
    extra = _images(tmp_path, 4)[2:]  # c.png y d.png
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(path)) for path in extra])
    _send_drop(widget.viewport(), mime)  # Qt entrega los arrastres al viewport
    assert _names(widget) == ["a", "b", "c", "d"]
    widget.wait_for_thumbnails()

def _send_drop(widget: QWidget, mime: QMimeData) -> None:
    enter = QDragEnterEvent(QPointF(QPoint(8, 8)), Qt.DropAction.CopyAction, mime, LEFT, NO_MOD)
    QApplication.sendEvent(widget, enter)
    assert enter.isAccepted()
    QApplication.sendEvent(
        widget,
        QDropEvent(QPointF(8, 8), Qt.DropAction.CopyAction, mime, LEFT, NO_MOD),
    )
