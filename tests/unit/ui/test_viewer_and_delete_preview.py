"""Vista previa de Eliminar, y zoom con Ctrl+rueda, Shift+rueda y arrastre en el visor."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent, QWheelEvent
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from application.ports.pdf_engine import PdfInfo, RenderedPage
from ui import strings_es
from ui.dialogs.range_preview_dialog import MAX_THUMBNAILS_PER_GROUP, PreviewMode, RangePreviewDialog
from ui.main_window import MainWindow

PAGES = 20
TIMEOUT_MS = 10_000


class _Handle:
    def __init__(self) -> None:
        self.info = PdfInfo(PAGES, False, False, True)
        self.closed = False

    def close(self) -> None:
        self.closed = True


class _Engine:
    def __init__(self) -> None:
        self.handles: list[_Handle] = []

    def open(self, path: Path) -> _Handle:
        handle = _Handle()
        self.handles.append(handle)
        return handle

    def page_size_pt(self, doc: object, index: int) -> tuple[float, float]:
        return 600.0, 800.0

    def render_page(self, doc: object, index: int, zoom_key: int) -> RenderedPage:
        return RenderedPage(index, zoom_key, 30, 40, b"\x90" * (30 * 40 * 3))


class _Cache:
    def __init__(self) -> None:
        self.items: dict[tuple[int, int], RenderedPage] = {}

    @property
    def capacity(self) -> int:
        return 20

    def get(self, key: tuple[int, int]) -> RenderedPage | None:
        return self.items.get(key)

    def put(self, key: tuple[int, int], value: RenderedPage) -> None:
        self.items[key] = value

    def invalidate_except(self, zoom_key: int) -> None:
        self.items = {k: v for k, v in self.items.items() if k[1] == zoom_key}

    def clear(self) -> None:
        self.items.clear()

    def __len__(self) -> int:
        return len(self.items)


# -- Vista previa de Eliminar ---------------------------------------------------------------


def test_delete_preview_highlights_removed_pages_and_summarises_the_rest(qtbot: QtBot) -> None:
    engine = _Engine()
    dialog = RangePreviewDialog(
        engine, Path("d.pdf"), [[3, 1, 4]], PreviewMode.DELETE, total_pages=10  # type: ignore[arg-type]
    )
    qtbot.addWidget(dialog)
    assert dialog.header_label.text() == "Se eliminarán 3 páginas. El nuevo PDF conservará 7 páginas."
    assert [label.text() for label in dialog.group_title_labels] == ["Se eliminarán · Páginas 2, 4–5"]
    assert dialog.group_frames[0].objectName() == "previewGroupDanger"
    assert dialog.thumbnail_pages(0) == [1, 3, 4]
    assert dialog.confirm_button.text() == strings_es.RangePreview.SAVE_PDF
    assert dialog.wait_for_thumbnails() and dialog.loaded_thumbnails() == 3
    assert engine.handles and all(handle.closed for handle in engine.handles)


def test_delete_preview_singular_and_thumbnail_limit(qtbot: QtBot) -> None:
    single = RangePreviewDialog(
        _Engine(), Path("d.pdf"), [[0]], PreviewMode.DELETE, total_pages=2  # type: ignore[arg-type]
    )
    qtbot.addWidget(single)
    assert single.header_label.text() == "Se eliminarán 1 página. El nuevo PDF conservará 1 página."
    many = RangePreviewDialog(
        _Engine(), Path("d.pdf"), [list(range(15))], PreviewMode.DELETE, total_pages=20  # type: ignore[arg-type]
    )
    qtbot.addWidget(many)
    assert len(many.thumbnail_pages(0)) == MAX_THUMBNAILS_PER_GROUP
    more = strings_es.RangePreview.MORE_PAGES.format(count=15 - MAX_THUMBNAILS_PER_GROUP)
    assert any(label.text() == more for label in many.findChildren(type(many.header_label)))
    many.cancel_button.click()
    assert many.result() == 0


class _Dialogs:
    def __init__(self, preview: bool) -> None:
        self.calls: list[str] = []
        self.previews: list[tuple[list[list[int]], PreviewMode, int | None]] = []
        self._answer = preview

    def range_preview(
        self, source: Path, groups: Any, mode: PreviewMode, total_pages: int | None = None
    ) -> bool:
        self.previews.append(([list(group) for group in groups], mode, total_pages))
        return self._answer

    def save_file(self, title: str, suggested: Path, file_filter: str) -> Path | None:
        self.calls.append("save_file")
        return None

    def message(self, text: str) -> None:
        self.calls.append("message")

    def __getattr__(self, name: str) -> Any:
        return lambda *args, **kwargs: None


def _controller(qtbot: QtBot, dialogs: _Dialogs) -> Any:
    from application.messages_es import MessageCatalog
    from application.operation_registry import OperationRegistry
    from ui.operation_controller import FeedbackServices, OperationController
    from ui.workers.qt_operation_runner import QtOperationRunner

    window = MainWindow(validate_pdf=lambda path: PdfInfo(6, False, False, True))
    qtbot.addWidget(window)
    assert window.open_pdf(Path("doc.pdf"))
    runner = QtOperationRunner(OperationRegistry(), MessageCatalog(), parent=window)
    feedback = FeedbackServices(send=None, copy=None, app_version="0", mail_configured=False)  # type: ignore[arg-type]
    return OperationController(window, runner, object(), object(), feedback, dialogs)  # type: ignore[arg-type]


def test_controller_previews_delete_before_asking_where_to_save(qtbot: QtBot) -> None:
    cancelled = _Dialogs(preview=False)
    _controller(qtbot, cancelled).delete("2, 4-5")
    assert cancelled.previews == [([[1, 3, 4]], PreviewMode.DELETE, 6)]
    assert "save_file" not in cancelled.calls
    confirmed = _Dialogs(preview=True)
    _controller(qtbot, confirmed).delete("1")
    assert confirmed.calls == ["save_file"]


def test_deleting_every_page_is_rejected_before_the_preview(qtbot: QtBot) -> None:
    dialogs = _Dialogs(preview=True)
    _controller(qtbot, dialogs).delete("1-6")
    assert dialogs.calls == ["message"] and dialogs.previews == []


# -- Visor: Ctrl+rueda, Shift+rueda y arrastre --------------------------------------------------


def _window(qtbot: QtBot, tmp_path: Path) -> MainWindow:
    window = MainWindow(
        validate_pdf=lambda path: PdfInfo(PAGES, False, False, True),
        pdf_engine=_Engine(),  # type: ignore[arg-type]
        page_cache=_Cache(),
        show_message=lambda text: None,
    )
    qtbot.addWidget(window)
    window.resize(1000, 700)
    window.show()
    assert window.open_pdf(tmp_path / "doc.pdf")
    qtbot.waitUntil(lambda: window.viewer is not None and window.viewer.has_document(), timeout=TIMEOUT_MS)
    return window


def _wheel(widget: Any, delta: int, modifiers: Qt.KeyboardModifier) -> None:
    position = QPointF(widget.viewport().rect().center())
    event = QWheelEvent(
        position,
        QPointF(widget.viewport().mapToGlobal(position.toPoint())),
        QPoint(0, 0),
        QPoint(0, delta),
        Qt.MouseButton.NoButton,
        modifiers,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(widget.viewport(), event)


def _mouse(widget: Any, kind: Any, point: QPoint, buttons: Qt.MouseButton) -> None:
    position = QPointF(point)
    event = QMouseEvent(
        kind,
        position,
        QPointF(widget.viewport().mapToGlobal(point)),
        Qt.MouseButton.LeftButton,
        buttons,
        Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(widget.viewport(), event)


def test_ctrl_wheel_zooms_within_limits_and_syncs_the_zoom_bar(qtbot: QtBot, tmp_path: Path) -> None:
    window = _window(qtbot, tmp_path)
    viewer = window.viewer
    assert viewer is not None
    start = viewer.zoom_centi_percent
    _wheel(viewer, 120, Qt.KeyboardModifier.ControlModifier)
    assert viewer.zoom_centi_percent > start
    assert window.home_tab.zoom_bar.slider.value() == viewer.zoom_centi_percent // 100
    _wheel(viewer, -120, Qt.KeyboardModifier.ControlModifier)
    assert viewer.zoom_centi_percent == start
    for _ in range(200):
        _wheel(viewer, -120, Qt.KeyboardModifier.ControlModifier)
    assert viewer.zoom_centi_percent == window.home_tab.zoom_bar.slider.minimum() * 100


def test_ctrl_wheel_is_locked_during_an_operation(qtbot: QtBot, tmp_path: Path) -> None:
    window = _window(qtbot, tmp_path)
    viewer = window.viewer
    assert viewer is not None
    window.set_operation_running(True)
    start = viewer.zoom_centi_percent
    _wheel(viewer, 120, Qt.KeyboardModifier.ControlModifier)
    assert viewer.zoom_centi_percent == start
    window.set_operation_running(False)
    _wheel(viewer, 120, Qt.KeyboardModifier.ControlModifier)
    assert viewer.zoom_centi_percent > start


def test_shift_wheel_scrolls_horizontally_and_drag_pans_when_zoomed(
    qtbot: QtBot, tmp_path: Path
) -> None:
    window = _window(qtbot, tmp_path)
    viewer = window.viewer
    assert viewer is not None
    assert viewer.viewport().cursor().shape() is not Qt.CursorShape.ClosedHandCursor
    viewer.set_zoom(30_000)  # 300 %: la página no cabe a lo ancho
    qtbot.wait(20)
    hbar, vbar = viewer.horizontalScrollBar(), viewer.verticalScrollBar()
    assert hbar.maximum() > 0 and hbar.isVisible() and viewer.can_pan()
    assert viewer.viewport().cursor().shape() is Qt.CursorShape.OpenHandCursor
    hbar.setValue(hbar.maximum() // 2)
    before = hbar.value()
    _wheel(viewer, -120, Qt.KeyboardModifier.ShiftModifier)
    assert hbar.value() > before
    _wheel(viewer, 120, Qt.KeyboardModifier.ShiftModifier)
    assert hbar.value() == before

    start_h, start_v = hbar.value(), vbar.value()
    center = viewer.viewport().rect().center()
    _mouse(viewer, QMouseEvent.Type.MouseButtonPress, center, Qt.MouseButton.LeftButton)
    assert viewer.viewport().cursor().shape() is Qt.CursorShape.ClosedHandCursor
    _mouse(viewer, QMouseEvent.Type.MouseMove, center + QPoint(-60, -40), Qt.MouseButton.LeftButton)
    assert (hbar.value(), vbar.value()) == (start_h + 60, start_v + 40)
    _mouse(viewer, QMouseEvent.Type.MouseButtonRelease, center, Qt.MouseButton.NoButton)
    assert viewer.viewport().cursor().shape() is Qt.CursorShape.OpenHandCursor


def test_minimum_width_and_feedback_with_the_rotate_menu(qtbot: QtBot, tmp_path: Path) -> None:
    from ui.main_window import MAX_MIN_WINDOW_WIDTH
    from ui.ribbon.tool_button import RibbonToolButton

    window = _window(qtbot, tmp_path)
    window.resize(window.minimumSize())
    qtbot.wait(20)
    assert window.minimumWidth() <= MAX_MIN_WINDOW_WIDTH
    window.ribbon.setCurrentWidget(window.organize_tab)
    qtbot.wait(10)
    squeezed = [
        button.text()
        for button in window.organize_tab.findChildren(RibbonToolButton)
        if button.width() < button.minimumSizeHint().width()
    ]
    assert squeezed == []
    feedback = window.ribbon.feedback_button
    assert feedback.isVisible() and feedback.mapTo(window, feedback.rect().topRight()).x() <= window.width()
