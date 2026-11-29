"""Reordenar páginas y bloques en las vistas previas de «Extraer a 1 PDF» y «Dividir en PDFs»."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QTimer
from PySide6.QtGui import QDragEnterEvent, QDragLeaveEvent, QDragMoveEvent, QDropEvent, QPixmap
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from application.messages_es import MessageCatalog
from application.operation_registry import OperationRegistry
from application.ports.pdf_engine import PdfInfo, RenderedPage
from application.use_cases.extract_pages import PageSelectionRequest
from application.use_cases.split_pdf import SplitRequest
from ui import strings_es
from ui.dialogs.range_preview_dialog import (
    MAX_REORDERABLE_THUMBNAILS,
    PreviewDecision,
    PreviewMode,
    RangePreviewDialog,
    describe_pages_in_order,
)
from ui.main_window import MainWindow
from ui.operation_controller import FeedbackServices, OperationController
from ui.qt_dialogs import QtDialogs
from ui.widgets.page_reorder import (
    BLOCK_DRAG_MIME,
    PAGE_DRAG_MIME,
    BlocksContainer,
    compose_drag_pixmap,
    decode_block_payload,
    decode_page_payload,
    encode_block_payload,
    encode_page_payload,
    slot_for_point,
)
from ui.workers.qt_operation_runner import QtOperationRunner

TEXT = strings_es.RangePreview


class _Handle:
    def __init__(self) -> None:
        self.info = PdfInfo(30, False, False, True)
        self.closed = False

    def close(self) -> None:
        self.closed = True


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


def _dialog(
    qtbot: QtBot, groups: list[list[int]], mode: PreviewMode, engine: _Engine | None = None
) -> RangePreviewDialog:
    dialog = RangePreviewDialog(engine, Path("d.pdf"), groups, mode)  # type: ignore[arg-type]
    qtbot.addWidget(dialog)
    dialog.resize(900, 700)
    dialog.show()
    qtbot.waitExposed(dialog)
    QApplication.processEvents()
    return dialog


def _container(dialog: RangePreviewDialog) -> BlocksContainer:
    container = dialog.scroll_area.widget()
    assert isinstance(container, BlocksContainer)
    return container


def _slot_pos(dialog: RangePreviewDialog, block: int, slot: int) -> QPoint:
    """Punto (en coordenadas del contenedor) justo donde cae la barra de inserción ``slot``."""
    frame = dialog.group_frames[block]
    rects = frame.thumb_rects()
    rect = rects[slot] if slot < len(rects) else rects[-1]
    x = rect.left() + 4 if slot < len(rects) else rect.right() - 4
    return frame.pos() + QPoint(x, rect.center().y())


def _mime(kind: str, *numbers: int) -> QMimeData:
    mime = QMimeData()
    if kind == "page":
        mime.setData(PAGE_DRAG_MIME, encode_page_payload(*numbers))
    else:
        mime.setData(BLOCK_DRAG_MIME, encode_block_payload(numbers[0]))
    return mime


def _drop(container: BlocksContainer, mime: QMimeData, pos: QPoint) -> None:
    event = QDropEvent(
        QPointF(pos),
        Qt.DropAction.MoveAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    container.dropEvent(event)


def _titles(dialog: RangePreviewDialog) -> list[str]:
    return [label.text() for label in dialog.group_title_labels]


def _wait_groups(qtbot: QtBot, dialog: RangePreviewDialog, expected: list[list[int]]) -> None:
    qtbot.waitUntil(lambda: dialog.groups == expected, timeout=2000)
    QApplication.processEvents()  # deja que las tarjetas nuevas calculen su geometría


# -- Texto y ayudas ------------------------------------------------------------------------------


def test_hint_lines_use_the_requested_wording(qtbot: QtBot) -> None:
    extract = _dialog(qtbot, [[0, 1, 2]], PreviewMode.EXTRACT)
    split = _dialog(qtbot, [[0, 1], [2]], PreviewMode.SPLIT)
    assert extract.hint_label.text() == "Arrastra las páginas para cambiar su orden en el PDF final"
    assert split.hint_label.text() == (
        "Arrastra páginas para reordenarlas o moverlas de bloque, o cambia el orden de los PDFs"
    )
    assert extract.hint_label.isVisible() and split.hint_label.isVisible()


def test_hint_is_hidden_when_there_is_nothing_to_reorder_and_in_delete_mode(qtbot: QtBot) -> None:
    single = _dialog(qtbot, [[4]], PreviewMode.EXTRACT)
    delete = RangePreviewDialog(None, Path("d.pdf"), [[1, 2]], PreviewMode.DELETE, total_pages=5)
    qtbot.addWidget(delete)
    delete.show()
    assert not single.hint_label.isVisible() and not delete.hint_label.isVisible()
    assert not delete.reorderable and delete.thumbnail_pages(0) == [1, 2]
    assert not _container(delete).acceptDrops()


def test_ordered_description_never_shows_a_false_ascending_range() -> None:
    assert describe_pages_in_order([5, 0, 4]) == "Páginas 6, 1, 5"
    assert describe_pages_in_order([0, 1, 2, 5]) == "Páginas 1–3, 6"
    assert describe_pages_in_order([2, 1, 0]) == "Páginas 3, 2, 1"
    assert describe_pages_in_order([3]) == "Página 4"


def test_tooltips_are_short() -> None:
    for tip in (TEXT.THUMB_TOOLTIP, TEXT.BLOCK_MOVE_UP, TEXT.BLOCK_MOVE_DOWN, TEXT.BLOCK_DRAG_TOOLTIP):
        assert 0 < len(tip) <= 80


# -- Extraer a 1 PDF -----------------------------------------------------------------------------


def test_extract_thumbnails_are_draggable_and_keep_their_original_number(qtbot: QtBot) -> None:
    dialog = _dialog(qtbot, [[5, 0, 2]], PreviewMode.EXTRACT)
    thumbs = dialog.group_frames[0].thumbs
    assert [thumb.page for thumb in thumbs] == [0, 2, 5]
    assert [thumb.caption_label.text() for thumb in thumbs] == ["1", "3", "6"]
    assert all(thumb.is_draggable() and thumb.toolTip() == TEXT.THUMB_TOOLTIP for thumb in thumbs)
    assert _container(dialog).acceptDrops()


def test_extract_reordering_returns_the_new_order_and_keeps_original_numbers(qtbot: QtBot) -> None:
    dialog = _dialog(qtbot, [[0, 2, 5]], PreviewMode.EXTRACT)
    dialog.move_page(0, 2, 0, 0)  # la página 6 pasa al principio
    assert dialog.final_groups() == ((5, 0, 2),)
    assert dialog.thumbnail_pages(0) == [5, 0, 2]
    assert [thumb.caption_label.text() for thumb in dialog.group_frames[0].thumbs] == ["6", "1", "3"]
    assert dialog.group_title_labels[0].text() == "1 solo archivo PDF · 3 páginas"
    dialog.confirm_button.click()
    assert dialog.result() == 1
    assert dialog.final_groups() == ((5, 0, 2),)


def test_extract_without_changes_returns_the_original_plan(qtbot: QtBot) -> None:
    dialog = _dialog(qtbot, [[4, 0, 2, 2]], PreviewMode.EXTRACT)
    assert dialog.final_groups() == ((0, 2, 4),)


def test_extract_drop_with_page_mime_moves_to_the_insertion_slot(qtbot: QtBot) -> None:
    dialog = _dialog(qtbot, [[0, 1, 2, 3]], PreviewMode.EXTRACT)
    _drop(_container(dialog), _mime("page", 0, 0), _slot_pos(dialog, 0, 4))  # al final
    _wait_groups(qtbot, dialog, [[1, 2, 3, 0]])
    _drop(_container(dialog), _mime("page", 0, 3), _slot_pos(dialog, 0, 1))
    _wait_groups(qtbot, dialog, [[1, 0, 2, 3]])


def test_extract_ignores_block_drags_and_stale_payloads(qtbot: QtBot) -> None:
    dialog = _dialog(qtbot, [[0, 1, 2]], PreviewMode.EXTRACT)
    container = _container(dialog)
    _drop(container, _mime("block", 0), QPoint(30, 30))
    _drop(container, _mime("page", 0, 9), _slot_pos(dialog, 0, 0))  # posición inexistente
    _drop(container, _mime("page", 4, 0), _slot_pos(dialog, 0, 0))  # bloque inexistente
    bad = QMimeData()
    bad.setData(PAGE_DRAG_MIME, b"no,es,valido")
    _drop(container, bad, QPoint(30, 30))
    QApplication.processEvents()
    qtbot.wait(50)
    assert dialog.groups == [[0, 1, 2]]


def test_thumbnails_survive_a_reorder_without_rendering_again(qtbot: QtBot) -> None:
    engine = _Engine()
    dialog = _dialog(qtbot, [[0, 1, 2]], PreviewMode.EXTRACT, engine)
    assert dialog.wait_for_thumbnails() and dialog.loaded_thumbnails() == 3
    dialog.move_page(0, 0, 0, 3)
    assert dialog.loaded_thumbnails() == 3
    assert sorted(engine.rendered) == [0, 1, 2]


def test_extract_makes_every_page_visible_up_to_the_reorder_limit(qtbot: QtBot) -> None:
    pages = list(range(MAX_REORDERABLE_THUMBNAILS + 5))
    dialog = _dialog(qtbot, [pages], PreviewMode.EXTRACT)
    assert len(dialog.thumbnail_pages(0)) == MAX_REORDERABLE_THUMBNAILS
    dialog.move_page(0, 0, 0, 3)
    assert dialog.final_groups()[0][:3] == (1, 2, 0)
    assert dialog.final_groups()[0][MAX_REORDERABLE_THUMBNAILS:] == tuple(pages[MAX_REORDERABLE_THUMBNAILS:])


# -- Dividir en PDFs -----------------------------------------------------------------------------


def test_split_initial_titles_and_summary_are_unchanged(qtbot: QtBot) -> None:
    dialog = _dialog(qtbot, [[0, 1], [3, 4]], PreviewMode.SPLIT)
    assert _titles(dialog) == ["PDF 1 · Páginas 1–2", "PDF 2 · Páginas 4–5"]
    assert dialog.header_label.text() == "Se crearán 2 archivos PDF separados en una carpeta"
    assert dialog.final_groups() == ((0, 1), (3, 4))


def test_split_reorders_pages_inside_a_block_and_updates_its_title(qtbot: QtBot) -> None:
    dialog = _dialog(qtbot, [[0, 1], [0, 4, 5]], PreviewMode.SPLIT)
    dialog.move_page(1, 2, 1, 0)  # la página 6 va primero
    dialog.move_page(1, 1, 1, 3)  # la página 1 va al final
    assert dialog.final_groups() == ((0, 1), (5, 4, 0))
    assert _titles(dialog) == ["PDF 1 · Páginas 1–2", "PDF 2 · Páginas 6, 5, 1"]
    assert dialog.thumbnail_pages(1) == [5, 4, 0]


def test_split_moves_a_page_to_another_block(qtbot: QtBot) -> None:
    dialog = _dialog(qtbot, [[0, 1, 2], [4, 5]], PreviewMode.SPLIT)
    dialog.move_page(0, 1, 1, 1)
    assert dialog.final_groups() == ((0, 2), (4, 1, 5))
    assert _titles(dialog) == ["PDF 1 · Páginas 1, 3", "PDF 2 · Páginas 5, 2, 6"]
    assert dialog.header_label.text() == "Se crearán 2 archivos PDF separados en una carpeta"


def test_split_removes_an_emptied_block_and_renumbers_titles_and_summary(qtbot: QtBot) -> None:
    dialog = _dialog(qtbot, [[0], [2, 3], [5]], PreviewMode.SPLIT)
    dialog.move_page(0, 0, 2, 1)  # la página 1 pasa al tercer bloque; el primero queda vacío
    assert dialog.final_groups() == ((2, 3), (5, 0))
    assert len(dialog.group_frames) == 2
    assert _titles(dialog) == ["PDF 1 · Páginas 3–4", "PDF 2 · Páginas 6, 1"]
    assert dialog.header_label.text() == "Se crearán 2 archivos PDF separados en una carpeta"
    dialog.move_page(1, 1, 0, 0)
    dialog.move_page(1, 0, 0, 3)
    assert dialog.final_groups() == ((0, 2, 3, 5),)
    assert dialog.header_label.text() == "Se creará 1 archivo PDF en una carpeta"
    assert _titles(dialog) == ["PDF 1 · Páginas 1, 3–4, 6"]


def test_split_buttons_move_blocks_and_are_disabled_at_the_ends(qtbot: QtBot) -> None:
    dialog = _dialog(qtbot, [[0], [1], [2]], PreviewMode.SPLIT)
    up, down = dialog.move_up_buttons, dialog.move_down_buttons
    assert [button.isEnabled() for button in up if button] == [False, True, True]
    assert [button.isEnabled() for button in down if button] == [True, True, False]
    for button in (*up, *down):
        assert button is not None and 0 < len(button.toolTip()) <= 80
    assert up[0] is not None and up[0].text() == "↑" and down[0] is not None and down[0].text() == "↓"
    down[0].click()
    _wait_groups(qtbot, dialog, [[1], [0], [2]])
    assert _titles(dialog) == ["PDF 1 · Página 2", "PDF 2 · Página 1", "PDF 3 · Página 3"]
    button = dialog.move_up_buttons[2]
    assert button is not None
    button.click()
    _wait_groups(qtbot, dialog, [[1], [2], [0]])
    assert dialog.move_up_buttons[0] is not None and not dialog.move_up_buttons[0].isEnabled()
    last = dialog.move_down_buttons[2]
    assert last is not None and not last.isEnabled()


def test_split_with_a_single_block_has_no_move_buttons(qtbot: QtBot) -> None:
    dialog = _dialog(qtbot, [[0, 1]], PreviewMode.SPLIT)
    assert dialog.move_up_buttons == [None] and dialog.move_down_buttons == [None]


def test_split_drop_of_a_page_on_another_block_moves_it(qtbot: QtBot) -> None:
    dialog = _dialog(qtbot, [[0, 1, 2], [4, 5]], PreviewMode.SPLIT)
    _drop(_container(dialog), _mime("page", 0, 2), _slot_pos(dialog, 1, 1))
    _wait_groups(qtbot, dialog, [[0, 1], [4, 2, 5]])


def test_split_drop_inside_the_same_block_reorders(qtbot: QtBot) -> None:
    dialog = _dialog(qtbot, [[0, 1, 2], [4, 5]], PreviewMode.SPLIT)
    _drop(_container(dialog), _mime("page", 1, 0), _slot_pos(dialog, 1, 2))
    _wait_groups(qtbot, dialog, [[0, 1, 2], [5, 4]])


def test_split_block_drag_uses_its_own_mime_and_reorders_blocks(qtbot: QtBot) -> None:
    dialog = _dialog(qtbot, [[0], [1], [2]], PreviewMode.SPLIT)
    container = _container(dialog)
    assert PAGE_DRAG_MIME != BLOCK_DRAG_MIME
    below = QPoint(10, dialog.group_frames[2].geometry().bottom() + 2)
    _drop(container, _mime("block", 0), below)  # el primer PDF pasa al final
    _wait_groups(qtbot, dialog, [[1], [2], [0]])
    above = QPoint(10, dialog.group_frames[0].geometry().top())
    _drop(container, _mime("block", 2), above)
    _wait_groups(qtbot, dialog, [[0], [1], [2]])


def test_block_and_page_drags_never_cross_over(qtbot: QtBot) -> None:
    dialog = _dialog(qtbot, [[0, 1], [2, 3]], PreviewMode.SPLIT)
    container = _container(dialog)
    # Una página soltada en el hueco entre cabeceras mueve la página, nunca el bloque.
    _drop(container, _mime("page", 0, 0), _slot_pos(dialog, 1, 0))
    _wait_groups(qtbot, dialog, [[1], [0, 2, 3]])
    # Un bloque soltado sobre las miniaturas de otro bloque reordena bloques, nunca páginas.
    over_thumbs = QPoint(40, dialog.group_frames[1].geometry().bottom() - 10)
    _drop(container, _mime("block", 0), over_thumbs)
    _wait_groups(qtbot, dialog, [[0, 2, 3], [1]])
    # Cargas con el MIME equivocado o corruptas no cambian nada.
    wrong = QMimeData()
    wrong.setData(BLOCK_DRAG_MIME, encode_page_payload(0, 1))
    _drop(container, wrong, QPoint(5, 5))
    wrong_page = QMimeData()
    wrong_page.setData(PAGE_DRAG_MIME, encode_block_payload(0))
    _drop(container, wrong_page, QPoint(5, 5))
    QApplication.processEvents()
    qtbot.wait(50)
    assert dialog.groups == [[0, 2, 3], [1]]


def test_drag_over_another_block_shows_the_indicator_and_highlight(qtbot: QtBot) -> None:
    dialog = _dialog(qtbot, [[0, 1], [2, 3]], PreviewMode.SPLIT)
    container = _container(dialog)
    mime = _mime("page", 0, 0)
    pos = _slot_pos(dialog, 1, 1)
    container.dragEnterEvent(
        QDragEnterEvent(pos, Qt.DropAction.MoveAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    )
    assert dialog.group_frames[1].drop_slot() == 1 and dialog.group_frames[0].drop_slot() is None
    assert dialog.group_frames[1].property("dropTarget") is True
    assert not dialog.group_frames[0].property("dropTarget")
    container.dragMoveEvent(
        QDragMoveEvent(
            _slot_pos(dialog, 0, 1),
            Qt.DropAction.MoveAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    assert dialog.group_frames[0].drop_slot() == 1  # en su propio bloque: barra, sin resalte
    assert not dialog.group_frames[0].property("dropTarget")
    assert dialog.group_frames[1].drop_slot() is None
    container.dragLeaveEvent(QDragLeaveEvent())
    assert all(frame.drop_slot() is None for frame in dialog.group_frames)


def test_block_drag_shows_a_horizontal_bar_between_blocks(qtbot: QtBot) -> None:
    dialog = _dialog(qtbot, [[0], [1], [2]], PreviewMode.SPLIT)
    container = _container(dialog)
    pos = QPoint(10, dialog.group_frames[2].geometry().top() + 2)
    mime = _mime("block", 0)  # el evento no es dueño del QMimeData: debe seguir vivo
    container.dragMoveEvent(
        QDragMoveEvent(pos, Qt.DropAction.MoveAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    )
    assert container.block_slot_at(pos.y()) == 2
    assert all(frame.drop_slot() is None for frame in dialog.group_frames)
    container.dragLeaveEvent(QDragLeaveEvent())


def test_split_confirm_returns_the_blocks_exactly_as_shown(qtbot: QtBot) -> None:
    dialog = _dialog(qtbot, [[0, 1], [2], [4, 5]], PreviewMode.SPLIT)
    dialog.move_page(2, 0, 1, 0)
    dialog.move_group(2, 0)
    dialog.confirm_button.click()
    assert dialog.result() == 1
    assert dialog.final_groups() == ((5,), (0, 1), (4, 2))


def test_scroll_position_is_kept_after_a_change(qtbot: QtBot) -> None:
    groups = [list(range(i * 14, i * 14 + 14)) for i in range(4)]
    dialog = _dialog(qtbot, groups, PreviewMode.SPLIT)
    bar = dialog.scroll_area.verticalScrollBar()
    bar.setValue(bar.maximum())
    keep = bar.value()
    assert keep > 0
    dialog.move_page(3, 0, 3, 5)
    qtbot.waitUntil(lambda: abs(bar.value() - keep) <= 2, timeout=2000)


def test_autoscroll_follows_the_drag_near_the_edges(qtbot: QtBot) -> None:
    groups = [list(range(i * 14, i * 14 + 14)) for i in range(4)]
    dialog = _dialog(qtbot, groups, PreviewMode.SPLIT)
    container = _container(dialog)
    bar = dialog.scroll_area.verticalScrollBar()
    assert bar.maximum() > 0 and bar.value() == 0
    bottom = dialog.scroll_area.viewport().height() - 4
    mime = _mime("page", 0, 0)
    container.dragMoveEvent(
        QDragMoveEvent(
            QPoint(10, bottom), Qt.DropAction.MoveAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
        )
    )
    assert bar.value() > 0
    container.dragLeaveEvent(QDragLeaveEvent())


# -- Piezas puras de arrastre -----------------------------------------------------------------------


def test_payloads_round_trip_and_reject_garbage() -> None:
    assert decode_page_payload(encode_page_payload(2, 7)) == (2, 7)
    assert decode_block_payload(encode_block_payload(3)) == 3
    for garbage in (b"", b"1", b"1,2,3", b"a,b", b"-1,2", b"1,-2", "ñ,1".encode()):
        assert decode_page_payload(garbage) is None
    for garbage in (b"", b"x", b"-1", b"1,2"):
        assert decode_block_payload(garbage) is None


def test_drag_pixmap_keeps_the_device_pixel_ratio_and_logical_size(qtbot: QtBot) -> None:
    for dpr in (1.0, 1.25, 1.5, 2.0):
        card = QPixmap(round(104 * dpr), round(136 * dpr))
        card.setDevicePixelRatio(dpr)
        card.fill(Qt.GlobalColor.white)
        composed = compose_drag_pixmap(card)
        assert composed.devicePixelRatio() == dpr
        assert composed.deviceIndependentSize().toSize() == card.deviceIndependentSize().toSize()
        assert composed.size() == card.size()


def test_slot_for_point_picks_the_nearest_gap_in_a_row_grid() -> None:
    from PySide6.QtCore import QRect

    rects = [QRect(10 + 112 * col, 10 + 144 * row, 104, 136) for row in range(2) for col in range(3)]
    assert slot_for_point(rects, QPoint(12, 20)) == 0
    assert slot_for_point(rects, QPoint(300, 20)) == 3  # al final de la primera fila
    assert slot_for_point(rects, QPoint(130, 200)) == 4
    assert slot_for_point(rects, QPoint(900, 900)) == 6
    assert slot_for_point(rects, QPoint(5, -50)) == 0
    assert slot_for_point([], QPoint(1, 1)) == 0


# -- Integración con QtDialogs y el controlador ---------------------------------------------------------


def test_qt_dialogs_decision_returns_the_reordered_groups(qtbot: QtBot) -> None:
    from PySide6.QtWidgets import QWidget

    owner = QWidget()
    qtbot.addWidget(owner)
    dialogs = QtDialogs(owner, pdf_engine=_Engine())  # type: ignore[arg-type]

    def act() -> None:
        modal = QApplication.activeModalWidget()
        if isinstance(modal, RangePreviewDialog):
            modal.move_page(0, 0, 0, 3)
            modal.confirm_button.click()
        else:
            QTimer.singleShot(20, act)

    QTimer.singleShot(20, act)
    decision = dialogs.range_preview_decision(Path("d.pdf"), [[0, 1, 2]], PreviewMode.EXTRACT)
    assert decision == PreviewDecision(True, ((1, 2, 0),))

    def cancel() -> None:
        modal = QApplication.activeModalWidget()
        if isinstance(modal, RangePreviewDialog):
            modal.cancel_button.click()
        else:
            QTimer.singleShot(20, cancel)

    QTimer.singleShot(20, cancel)
    assert dialogs.range_preview_decision(Path("d.pdf"), [[0]], PreviewMode.SPLIT).accepted is False


class _Dialogs:
    def __init__(self, decision: PreviewDecision | None) -> None:
        self.decision = decision
        self.calls: list[str] = []

    def range_preview_decision(
        self, source: Path, groups: Any, mode: PreviewMode, total_pages: int | None = None
    ) -> PreviewDecision | None:
        return self.decision

    def choose_folder(self, title: str, start: Path) -> Path | None:
        self.calls.append("choose_folder")
        return Path("C:/salida")

    def save_file(self, title: str, suggested: Path, file_filter: str) -> Path | None:
        self.calls.append("save_file")
        return Path("C:/salida/resultado.pdf")

    def message(self, text: str) -> None:
        self.calls.append("message")

    def __getattr__(self, name: str) -> Any:
        return lambda *args, **kwargs: None


def _controller(qtbot: QtBot, dialogs: _Dialogs) -> tuple[OperationController, list[Any]]:
    window = MainWindow(validate_pdf=lambda path: PdfInfo(8, False, False, True))
    qtbot.addWidget(window)
    assert window.open_pdf(Path("doc.pdf"))
    runner = QtOperationRunner(OperationRegistry(), MessageCatalog(), parent=window)
    feedback = FeedbackServices(send=None, copy=None, app_version="0", mail_configured=False)  # type: ignore[arg-type]
    controller = OperationController(window, runner, SimpleNamespace(extract=object(), split=object()), object(), feedback, dialogs)  # type: ignore[arg-type]
    started: list[Any] = []
    controller._start = started.append  # type: ignore[method-assign]
    return controller, started


def test_controller_extract_sends_the_reordered_pages_to_the_use_case(qtbot: QtBot) -> None:
    dialogs = _Dialogs(PreviewDecision(True, ((6, 1, 3),)))
    controller, started = _controller(qtbot, dialogs)
    controller.extract("2, 4, 7")
    request = started[0].request
    assert isinstance(request, PageSelectionRequest)
    assert request.pages == (6, 1, 3)


def test_controller_split_sends_the_reordered_blocks_to_the_use_case(qtbot: QtBot) -> None:
    dialogs = _Dialogs(PreviewDecision(True, ((4, 0), (2,))))
    controller, started = _controller(qtbot, dialogs)
    controller.split("1-2, 3, 5")
    request = started[0].request
    assert isinstance(request, SplitRequest)
    assert request.blocks == ((4, 0), (2,))


@pytest.mark.parametrize("operation", ["extract", "split"])
def test_controller_stops_when_the_preview_is_cancelled(qtbot: QtBot, operation: str) -> None:
    dialogs = _Dialogs(PreviewDecision(False, ((0,),)))
    controller, started = _controller(qtbot, dialogs)
    getattr(controller, operation)("1-2")
    assert started == [] and dialogs.calls == []


# -- Inicio del arrastre ---------------------------------------------------------------------------------


def test_moving_the_mouse_on_a_thumbnail_or_header_starts_a_drag(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    dialog = _dialog(qtbot, [[0, 1], [2]], PreviewMode.SPLIT)
    started: list[tuple[str, QPoint]] = []
    thumb = dialog.group_frames[0].thumbs[1]
    header = dialog.group_frames[1].header
    monkeypatch.setattr(type(thumb), "begin_drag", lambda self, press: started.append(("page", press)))
    monkeypatch.setattr(type(header), "begin_drag", lambda self, press: started.append(("block", press)))
    qtbot.mousePress(thumb, Qt.MouseButton.LeftButton, pos=QPoint(10, 10))
    qtbot.mouseMove(thumb, QPoint(60, 60))
    qtbot.mouseRelease(thumb, Qt.MouseButton.LeftButton, pos=QPoint(60, 60))
    qtbot.mousePress(header.title_label, Qt.MouseButton.LeftButton, pos=QPoint(5, 5))
    qtbot.mouseMove(header.title_label, QPoint(80, 40))
    assert [kind for kind, _press in started] == ["page", "block"]
    assert started[0][1] == QPoint(10, 10)


def test_a_simple_click_or_a_single_block_never_starts_a_drag(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    dialog = _dialog(qtbot, [[0, 1]], PreviewMode.SPLIT)
    started: list[str] = []
    thumb = dialog.group_frames[0].thumbs[0]
    header = dialog.group_frames[0].header
    monkeypatch.setattr(type(thumb), "begin_drag", lambda self, press: started.append("page"))
    monkeypatch.setattr(type(header), "begin_drag", lambda self, press: started.append("block"))
    qtbot.mouseClick(thumb, Qt.MouseButton.LeftButton)
    assert not header.is_draggable()
    qtbot.mousePress(header.title_label, Qt.MouseButton.LeftButton, pos=QPoint(5, 5))
    qtbot.mouseMove(header.title_label, QPoint(80, 40))
    assert started == []
