"""Cuadrícula dinámica de ``RangePreviewDialog``: las miniaturas aprovechan todo el ancho."""
from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QRect
from PySide6.QtWidgets import QApplication, QLabel, QWidget
from pytestqt.qtbot import QtBot

from application.ports.pdf_engine import PdfInfo, RenderedPage
from ui.dialogs.range_preview_dialog import (
    MAX_REORDERABLE_THUMBNAILS,
    MAX_THUMBNAILS_PER_GROUP,
    THUMB_BOX_WIDTH,
    THUMBS_PER_ROW,
    PreviewMode,
    RangePreviewDialog,
)
from ui.widgets.page_reorder import BlockFrame, columns_for_width, slot_for_point

SPACING = 10


# -- función pura -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("available", "expected"),
    [
        (0, 1),
        (-50, 1),
        (-10_000, 1),
        (50, 1),  # no cabe ni una: siempre al menos 1
        (104, 1),  # exactamente una
        (217, 1),  # a un píxel de caber dos
        (218, 2),  # 104 + 10 + 104
        (331, 2),
        (332, 3),  # 3 * 104 + 2 * 10
        (700, 6),
        (1400, 12),
        (100_000, 877),
    ],
)
def test_columns_for_width_small_exact_and_large_widths(available: int, expected: int) -> None:
    assert columns_for_width(available, 104, SPACING) == expected
    assert columns_for_width(available, 104, SPACING) == max(1, (available + SPACING) // (104 + SPACING))


@pytest.mark.parametrize(
    ("columns", "needed"), [(1, 104), (2, 218), (3, 332), (6, 674), (12, 1358)]
)
def test_exact_widths_fit_exactly_that_many_columns(columns: int, needed: int) -> None:
    assert columns * 104 + (columns - 1) * SPACING == needed
    assert columns_for_width(needed, 104, SPACING) == columns
    assert columns_for_width(needed - 1, 104, SPACING) == max(1, columns - 1)
    assert columns_for_width(needed + 9, 104, SPACING) == columns  # hueco sobrante insuficiente


def test_columns_for_width_minimum_and_degenerate_steps() -> None:
    assert columns_for_width(10, 104, SPACING, minimum=3) == 3
    assert columns_for_width(10_000, 104, SPACING, minimum=3) > 3
    assert columns_for_width(500, 0, 0) == 1  # paso nulo: no divide por cero
    assert columns_for_width(500, -10, 0) == 1


# -- diálogo ----------------------------------------------------------------------------------------------


class _Handle:
    def __init__(self) -> None:
        self.info = PdfInfo(60, False, False, True)

    def close(self) -> None:
        pass


class _Engine:
    def __init__(self) -> None:
        self.rendered: list[int] = []

    def open(self, path: Path) -> _Handle:
        return _Handle()

    def page_size_pt(self, doc: object, index: int) -> tuple[float, float]:
        return 200.0, 280.0

    def render_page(self, doc: object, index: int, zoom_key: int) -> RenderedPage:
        self.rendered.append(index)
        return RenderedPage(index, zoom_key, 20, 28, b"\xc0" * (20 * 28 * 3))


def _open(
    qtbot: QtBot, groups: list[list[int]], mode: PreviewMode, width: int = 800, engine: _Engine | None = None
) -> RangePreviewDialog:
    dialog = RangePreviewDialog(engine, Path("d.pdf"), groups, mode)  # type: ignore[arg-type]
    qtbot.addWidget(dialog)
    dialog.resize(width, 700)
    dialog.show()
    qtbot.waitExposed(dialog)
    _settle(qtbot, dialog)
    return dialog


def _settle(qtbot: QtBot, dialog: RangePreviewDialog) -> None:
    for _ in range(4):
        QApplication.processEvents()
        qtbot.wait(15)


def _widen(qtbot: QtBot, dialog: RangePreviewDialog, width: int) -> None:
    dialog.resize(width, dialog.height())
    _settle(qtbot, dialog)


def grid_columns(frame: BlockFrame) -> int:
    """Columnas realmente ocupadas en el ``QGridLayout`` (miniaturas y rótulo «+N más»)."""
    columns = 0
    for index in range(frame.grid.count()):
        item = frame.grid.itemAt(index)
        widget = item.widget() if item is not None else None
        if widget is not None:
            _row, column, _rs, _cs = frame.grid.getItemPosition(index)
            columns = max(columns, column + 1)
    return columns


def per_row(frame: BlockFrame) -> list[int]:
    rows: dict[int, int] = {}
    for index in range(frame.grid.count()):
        item = frame.grid.itemAt(index)
        if item is not None and item.widget() is not None:
            row = frame.grid.getItemPosition(index)[0]
            rows[row] = rows.get(row, 0) + 1
    return [rows[row] for row in sorted(rows)]


def trailing_labels(frame: BlockFrame) -> list[QLabel]:
    return [
        widget
        for index in range(frame.grid.count())
        if isinstance((widget := frame.grid.itemAt(index).widget()), QLabel)  # type: ignore[union-attr]
        and widget.text().startswith("+")
    ]


def _cell_of(frame: BlockFrame, widget: QWidget) -> tuple[int, int]:
    position = frame.grid.getItemPosition(frame.grid.indexOf(widget))
    return position[0], position[1]


def test_initial_columns_constant_is_kept_for_compatibility() -> None:
    assert THUMBS_PER_ROW == 6 and (MAX_THUMBNAILS_PER_GROUP, MAX_REORDERABLE_THUMBNAILS) == (12, 48)


@pytest.mark.parametrize(
    ("mode", "groups", "limit"),
    [
        (PreviewMode.SPLIT, [list(range(0, 30)), list(range(30, 60))], MAX_REORDERABLE_THUMBNAILS),
        (PreviewMode.EXTRACT, [list(range(0, 60))], MAX_REORDERABLE_THUMBNAILS),
        (PreviewMode.DELETE, [list(range(0, 40))], MAX_THUMBNAILS_PER_GROUP),
    ],
)
def test_widening_the_dialog_adds_columns_in_every_mode(
    qtbot: QtBot, mode: PreviewMode, groups: list[list[int]], limit: int
) -> None:
    dialog = _open(qtbot, groups, mode, 800)
    narrow = dialog.grid_columns()
    assert narrow >= 4
    for frame, pages in zip(dialog.group_frames, dialog.groups, strict=True):
        assert frame.columns == narrow
        shown = min(len(pages), limit)
        assert len(frame.thumbs) == shown
        assert max(per_row(frame)) == min(narrow, shown + (1 if len(pages) > limit else 0))
    _widen(qtbot, dialog, 1400)
    wide = dialog.grid_columns()
    assert wide > narrow  # aprovecha el ancho nuevo
    for frame, pages in zip(dialog.group_frames, dialog.groups, strict=True):
        cells = len(frame.thumbs) + (1 if len(pages) > limit else 0)
        assert frame.columns == wide and grid_columns(frame) == min(wide, cells)
        assert max(per_row(frame)) == min(wide, cells)
    _widen(qtbot, dialog, 800)  # y al volver a estrechar, recoloca de nuevo
    assert dialog.grid_columns() == narrow
    for frame in dialog.group_frames:
        assert frame.columns == narrow


def test_the_more_label_moves_with_the_grid(qtbot: QtBot) -> None:
    dialog = _open(qtbot, [list(range(0, 60))], PreviewMode.EXTRACT, 800)
    frame = dialog.group_frames[0]
    (label,) = trailing_labels(frame)
    assert label.text() == "+12 más" or "12" in label.text()
    count = len(frame.thumbs)
    assert _cell_of(frame, label) == (count // frame.columns, count % frame.columns)  # justo tras la última
    _widen(qtbot, dialog, 1400)
    assert _cell_of(frame, label) == (count // frame.columns, count % frame.columns)
    assert frame.columns > 6


def test_right_hand_gap_is_used_up_after_widening(qtbot: QtBot) -> None:
    dialog = _open(qtbot, [list(range(0, 60))], PreviewMode.EXTRACT, 800)
    _widen(qtbot, dialog, 1400)
    frame = dialog.group_frames[0]
    viewport = dialog.scroll_area.viewport()
    right = max(rect.right() for rect in frame.thumb_rects())
    free = frame.width() - right
    assert free < THUMB_BOX_WIDTH + SPACING + 40  # no queda sitio para otra miniatura entera
    assert viewport.width() > 1000
    assert dialog.scroll_area.horizontalScrollBar().maximum() == 0  # sin desplazamiento horizontal


def test_relayout_keeps_pixmaps_selection_and_does_not_render_again(qtbot: QtBot) -> None:
    engine = _Engine()
    dialog = _open(qtbot, [list(range(0, 40))], PreviewMode.EXTRACT, 800, engine)
    qtbot.waitUntil(lambda: dialog.loaded_thumbnails() == 40, timeout=5000)
    dialog.wait_for_thumbnails()
    frame = dialog.group_frames[0]
    thumbs_before = list(frame.thumbs)
    frames_before = list(dialog.group_frames)
    rendered_before = list(engine.rendered)
    selected = (1, 5, 6, 20)
    for position in selected:
        frame.thumbs[position].set_selected(True)
    _widen(qtbot, dialog, 1400)
    assert dialog.group_frames == frames_before and frame.thumbs == thumbs_before  # mismos widgets
    assert all(a is b for a, b in zip(frame.thumbs, thumbs_before, strict=True))
    assert dialog.loaded_thumbnails() == 40  # conservan su imagen
    assert [p for p, thumb in enumerate(frame.thumbs) if thumb.is_selected()] == list(selected)
    dialog.wait_for_thumbnails()
    assert engine.rendered == rendered_before  # no se volvió a pedir nada al motor
    assert dialog.final_groups() == (tuple(range(40)),)


def test_geometry_helpers_work_with_any_number_of_columns(qtbot: QtBot) -> None:
    dialog = _open(qtbot, [list(range(0, 40))], PreviewMode.EXTRACT, 800)
    frame = dialog.group_frames[0]
    for width in (800, 1400, 500, 1100):
        _widen(qtbot, dialog, width)
        rects = frame.thumb_rects()
        assert len(rects) == 40
        first, last = rects[0], rects[-1]
        assert first.top() == min(rect.top() for rect in rects)
        assert len({rect.left() for rect in rects}) == frame.columns or len(rects) < frame.columns
        # el punto sobre una miniatura cae en su casilla y el de la izquierda de la primera, en 0
        assert slot_for_point(rects, QPoint(first.left() + 2, first.center().y())) == 0
        slot = frame.slot_at(QPoint(last.right() - 2, last.center().y()))
        assert slot == 40 or slot == 39
        assert slot_for_point(rects, QPoint(last.right() + 30, last.center().y())) == 40
        for index, rect in enumerate(rects):
            assert rect.size() == rects[0].size()
            assert frame.rect().contains(rect.center()), index


def test_slot_for_point_and_move_pages_still_work_after_widening(qtbot: QtBot) -> None:
    dialog = _open(qtbot, [list(range(0, 30))], PreviewMode.EXTRACT, 800)
    _widen(qtbot, dialog, 1400)
    frame = dialog.group_frames[0]
    rects = frame.thumb_rects()
    target = rects[9]
    assert frame.slot_at(QPoint(target.left() + 3, target.center().y())) == 9
    dialog.move_pages(0, [2, 3], 0, 9)  # reconstruye las tarjetas con las columnas vigentes
    _settle(qtbot, dialog)
    assert dialog.groups == [[0, 1, 4, 5, 6, 7, 8, 2, 3, *range(9, 30)]]
    assert dialog.group_frames[0].columns == dialog.grid_columns() > 6  # no vuelve a 6
    assert dialog.thumbnail_pages(0)[:9] == [0, 1, 4, 5, 6, 7, 8, 2, 3]
    rects = dialog.group_frames[0].thumb_rects()
    assert len(rects) == 30 and rects[0].top() < rects[-1].top()
    indicator = dialog.group_frames[0].slot_at(QPoint(rects[0].left() + 1, rects[0].center().y()))
    assert indicator == 0


def test_split_blocks_keep_working_with_wider_grids(qtbot: QtBot) -> None:
    dialog = _open(qtbot, [list(range(0, 20)), list(range(20, 30))], PreviewMode.SPLIT, 800)
    _widen(qtbot, dialog, 1400)
    wide = dialog.grid_columns()
    dialog.move_pages(0, [0, 1], 1, 3)
    _settle(qtbot, dialog)
    assert dialog.groups[1][:5] == [20, 21, 22, 0, 1]
    assert all(frame.columns == wide for frame in dialog.group_frames)
    dialog.move_pages_to_new_group(0, [0])
    _settle(qtbot, dialog)
    assert len(dialog.groups) == 3 and all(frame.columns == wide for frame in dialog.group_frames)
    dialog.move_group_up(1)
    _settle(qtbot, dialog)
    assert all(frame.columns == wide for frame in dialog.group_frames)


def test_delete_mode_summary_label_is_part_of_the_grid(qtbot: QtBot) -> None:
    dialog = _open(qtbot, [list(range(0, 40))], PreviewMode.DELETE, 800)
    frame = dialog.group_frames[0]
    assert len(frame.thumbs) == MAX_THUMBNAILS_PER_GROUP and len(trailing_labels(frame)) == 1
    _widen(qtbot, dialog, 1400)
    assert frame.columns >= 10  # antes cabían menos
    assert per_row(frame)[0] == frame.columns  # la primera fila se llena
    (label,) = trailing_labels(frame)
    count = len(frame.thumbs)
    assert _cell_of(frame, label) == (count // frame.columns, count % frame.columns)  # tras la última


def test_small_groups_do_not_stretch_thumbnails(qtbot: QtBot) -> None:
    dialog = _open(qtbot, [[0, 1, 2]], PreviewMode.EXTRACT, 800)
    frame = dialog.group_frames[0]
    before = [rect.size() for rect in frame.thumb_rects()]
    _widen(qtbot, dialog, 1400)
    assert [rect.size() for rect in frame.thumb_rects()] == before
    lefts = [rect.left() for rect in frame.thumb_rects()]
    assert lefts == sorted(lefts) and lefts[1] - lefts[0] == THUMB_BOX_WIDTH + SPACING  # alineadas a la izquierda


def test_never_less_than_one_column_in_a_tiny_viewport(qtbot: QtBot) -> None:
    dialog = _open(qtbot, [list(range(0, 10))], PreviewMode.EXTRACT, 800)
    dialog.scroll_area.setFixedWidth(60)
    _settle(qtbot, dialog)
    assert dialog.grid_columns() == 1 and dialog.group_frames[0].columns == 1
    assert len(dialog.group_frames[0].thumbs) == 10


def test_frame_relayout_is_idempotent_and_does_not_destroy_widgets(qtbot: QtBot) -> None:
    dialog = _open(qtbot, [list(range(0, 14))], PreviewMode.EXTRACT, 800)
    frame = dialog.group_frames[0]
    ids = [id(thumb) for thumb in frame.thumbs]
    columns = frame.columns
    frame.relayout_grid(columns)  # sin cambio: no hace nada
    frame.relayout_grid(0)  # se acota a 1 columna
    assert frame.columns == 1 and per_row(frame) == [1] * 14
    frame.relayout_grid(5)
    assert per_row(frame) == [5, 5, 4]
    assert [id(thumb) for thumb in frame.thumbs] == ids
    assert all(thumb.parent() is not None and not thumb.isHidden() for thumb in frame.thumbs)
    assert frame.grid.columnStretch(5) == 1 and all(frame.grid.columnStretch(c) == 0 for c in range(5))
    frame.relayout_grid(3)
    assert frame.grid.columnStretch(3) == 1 and frame.grid.columnStretch(5) == 0
    assert isinstance(frame.thumb_rects()[0], QRect)


def test_rebuilt_cards_use_the_current_columns_not_the_initial_six(qtbot: QtBot) -> None:
    dialog = _open(qtbot, [list(range(0, 30)), list(range(30, 40))], PreviewMode.SPLIT, 1400)
    assert dialog.grid_columns() > THUMBS_PER_ROW
    dialog.move_group_down(0)
    _settle(qtbot, dialog)
    assert all(frame.columns == dialog.grid_columns() > THUMBS_PER_ROW for frame in dialog.group_frames)
