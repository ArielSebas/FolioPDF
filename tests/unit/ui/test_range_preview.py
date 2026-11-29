"""Confirmación visual antes de Cortar y Extraer."""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from PySide6.QtCore import QCoreApplication, QEvent, QTimer
from PySide6.QtWidgets import QApplication, QWidget
from pytestqt.qtbot import QtBot

from application.messages_es import MessageCatalog
from application.operation_registry import OperationRegistry
from application.ports.pdf_engine import PdfInfo, RenderedPage
from ui import strings_es
from ui.dialogs.range_preview_dialog import (
    MAX_REORDERABLE_THUMBNAILS,
    MAX_THUMBNAILS_PER_GROUP,
    PreviewMode,
    RangePreviewDialog,
    describe_pages,
)
from ui.main_window import MainWindow
from ui.operation_controller import FeedbackServices, OperationController
from ui.qt_dialogs import QtDialogs
from ui.workers.qt_operation_runner import QtOperationRunner

PAGES = 30


class _Handle:
    def __init__(self) -> None:
        self.info = PdfInfo(PAGES, False, False, True)
        self.closed = False

    def close(self) -> None:
        self.closed = True


class _Engine:
    def __init__(self) -> None:
        self.handles: list[_Handle] = []
        self.threads: set[str] = set()
        self.rendered: list[int] = []

    def open(self, path: Path) -> _Handle:
        handle = _Handle()
        self.handles.append(handle)
        return handle

    def page_size_pt(self, doc: object, index: int) -> tuple[float, float]:
        return 200.0, 280.0

    def render_page(self, doc: object, index: int, zoom_key: int) -> RenderedPage:
        self.threads.add(threading.current_thread().name)
        self.rendered.append(index)
        return RenderedPage(index, zoom_key, 20, 28, b"\xc0" * (20 * 28 * 3))


def test_page_descriptions_use_human_numbers_and_ranges() -> None:
    assert describe_pages([2]) == "Página 3"
    assert describe_pages([0, 1, 4, 3, 1]) == "Páginas 1–2, 4–5"


def test_split_mode_shows_one_card_per_output_pdf(qtbot: QtBot) -> None:
    engine = _Engine()
    dialog = RangePreviewDialog(engine, Path("d.pdf"), [[0, 1], [3, 4]], PreviewMode.SPLIT)  # type: ignore[arg-type]
    qtbot.addWidget(dialog)
    assert dialog.header_label.text() == "Se crearán 2 archivos PDF separados en una carpeta"
    assert [label.text() for label in dialog.group_title_labels] == [
        "PDF 1 · Páginas 1–2",
        "PDF 2 · Páginas 4–5",
    ]
    assert len(dialog.group_frames) == 2
    assert dialog.thumbnail_pages(0) == [0, 1] and dialog.thumbnail_pages(1) == [3, 4]
    assert dialog.confirm_button.text() == strings_es.RangePreview.CHOOSE_FOLDER
    assert dialog.wait_for_thumbnails()
    assert dialog.loaded_thumbnails() == 4
    assert engine.handles and all(handle.closed for handle in engine.handles)
    assert engine.threads and threading.main_thread().name not in engine.threads


def test_extract_mode_unifies_pages_in_order_without_repeats(qtbot: QtBot) -> None:
    dialog = RangePreviewDialog(_Engine(), Path("d.pdf"), [[4, 0, 2, 2]], PreviewMode.EXTRACT)  # type: ignore[arg-type]
    qtbot.addWidget(dialog)
    assert len(dialog.group_frames) == 1
    assert [label.text() for label in dialog.group_title_labels] == ["1 solo archivo PDF · 3 páginas"]
    assert dialog.thumbnail_pages(0) == [0, 2, 4]
    assert dialog.confirm_button.text() == strings_es.RangePreview.SAVE_PDF
    assert dialog.wait_for_thumbnails() and dialog.loaded_thumbnails() == 3


def test_large_groups_are_limited_and_summarised(qtbot: QtBot) -> None:
    # Extraer y Cortar muestran más miniaturas (se pueden reordenar); el resto se resume.
    engine = _Engine()
    total = MAX_REORDERABLE_THUMBNAILS + 7
    dialog = RangePreviewDialog(engine, Path("d.pdf"), [list(range(total))], PreviewMode.EXTRACT)  # type: ignore[arg-type]
    qtbot.addWidget(dialog)
    assert dialog.wait_for_thumbnails()
    assert len(dialog.thumbnail_pages(0)) == MAX_REORDERABLE_THUMBNAILS
    assert len(engine.rendered) == MAX_REORDERABLE_THUMBNAILS  # no se renderiza lo que no se ve
    more = strings_es.RangePreview.MORE_PAGES.format(count=total - MAX_REORDERABLE_THUMBNAILS)
    assert any(label.text() == more for label in dialog.findChildren(type(dialog.header_label)))
    assert MAX_THUMBNAILS_PER_GROUP < MAX_REORDERABLE_THUMBNAILS  # Eliminar conserva su límite

def test_cancel_rejects_and_stops_rendering(qtbot: QtBot) -> None:
    dialog = RangePreviewDialog(_Engine(), Path("d.pdf"), [[0], [1]], PreviewMode.SPLIT)  # type: ignore[arg-type]
    qtbot.addWidget(dialog)
    dialog.cancel_button.click()
    assert dialog.result() == 0


def test_qt_dialogs_preview_returns_choice_and_destroys_the_dialog(qtbot: QtBot) -> None:
    owner = QWidget()
    qtbot.addWidget(owner)
    dialogs = QtDialogs(owner, pdf_engine=_Engine())  # type: ignore[arg-type]

    def answer(accept: bool) -> None:
        modal = QApplication.activeModalWidget()
        if isinstance(modal, RangePreviewDialog):
            (modal.confirm_button if accept else modal.cancel_button).click()
        else:
            QTimer.singleShot(20, lambda: answer(accept))

    QTimer.singleShot(20, lambda: answer(True))
    assert dialogs.range_preview(Path("d.pdf"), [[0, 1]], PreviewMode.SPLIT) is True
    QTimer.singleShot(20, lambda: answer(False))
    assert dialogs.range_preview(Path("d.pdf"), [[0]], PreviewMode.EXTRACT) is False
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert owner.findChildren(RangePreviewDialog) == []


class _Dialogs:
    """Diálogos falsos. Sin ``range_preview`` (como los de pruebas anteriores) también vale."""

    def __init__(self, preview: bool | None) -> None:
        self.calls: list[str] = []
        self.previews: list[tuple[list[list[int]], PreviewMode]] = []
        self.totals: list[int | None] = []
        if preview is not None:
            def range_preview(
                source: Path, groups: Any, mode: PreviewMode, total_pages: int | None = None
            ) -> bool:
                self.previews.append(([list(group) for group in groups], mode))
                self.totals.append(total_pages)
                return preview

            self.range_preview = range_preview

    def choose_folder(self, title: str, start: Path) -> Path | None:
        self.calls.append("choose_folder")
        return None

    def save_file(self, title: str, suggested: Path, file_filter: str) -> Path | None:
        self.calls.append("save_file")
        return None

    def message(self, text: str) -> None:
        self.calls.append("message")

    def __getattr__(self, name: str) -> Any:
        if name == "range_preview":  # este fake no ofrece la vista previa
            raise AttributeError(name)
        return lambda *args, **kwargs: None


def _controller(qtbot: QtBot, dialogs: _Dialogs) -> OperationController:
    window = MainWindow(validate_pdf=lambda path: PdfInfo(6, False, False, True))
    qtbot.addWidget(window)
    assert window.open_pdf(Path("doc.pdf"))
    runner = QtOperationRunner(OperationRegistry(), MessageCatalog(), parent=window)
    feedback = FeedbackServices(send=None, copy=None, app_version="0", mail_configured=False)  # type: ignore[arg-type]
    return OperationController(window, runner, object(), object(), feedback, dialogs)  # type: ignore[arg-type]


def test_controller_shows_split_groups_and_stops_if_cancelled(qtbot: QtBot) -> None:
    dialogs = _Dialogs(preview=False)
    controller = _controller(qtbot, dialogs)
    controller.split("1-2, 4-5")
    assert dialogs.previews == [([[0, 1], [3, 4]], PreviewMode.SPLIT)]
    assert "choose_folder" not in dialogs.calls


def test_controller_continues_to_the_save_dialog_when_confirmed(qtbot: QtBot) -> None:
    dialogs = _Dialogs(preview=True)
    controller = _controller(qtbot, dialogs)
    controller.extract("5, 1-2")
    assert dialogs.previews == [([[0, 1, 4]], PreviewMode.EXTRACT)]
    assert dialogs.calls == ["save_file"]
    controller.split("1-2, 4-5")
    assert dialogs.calls[-1] == "choose_folder"


def test_invalid_range_shows_message_without_preview(qtbot: QtBot) -> None:
    dialogs = _Dialogs(preview=True)
    controller = _controller(qtbot, dialogs)
    controller.extract("1-99")
    assert dialogs.calls == ["message"] and dialogs.previews == []


def test_fake_dialogs_without_preview_keep_working(qtbot: QtBot) -> None:
    dialogs = _Dialogs(preview=None)
    controller = _controller(qtbot, dialogs)
    controller.split("1, 2")
    assert dialogs.calls == ["choose_folder"]


def test_searchable_tooltip_is_clear_and_short() -> None:
    tooltip = strings_es.Ribbon.MAKE_SEARCHABLE.tooltip
    assert tooltip == "Agrega texto copiable y buscable a páginas escaneadas sin cambiar el PDF"
    assert len(tooltip) <= strings_es.RIBBON_TOOLTIP_MAX_CHARS
