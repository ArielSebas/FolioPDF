"""«Comprimir PDF»: pestaña «Herramientas», botón, diálogo de niveles, resumen del ahorro y flujo."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from application.messages_es import MessageCatalog
from application.operation_registry import OperationRegistry
from application.ports.pdf_engine import PdfInfo
from application.use_cases.compress_pdf import CompressRequest
from domain.compression import CompressionLevel, CompressionResult
from ui import strings_es
from ui.compression_text import compression_summary, format_file_info, format_file_size
from ui.dialogs.compress_choice import CompressChoice
from ui.dialogs.compress_options_dialog import CompressOptionsDialog
from ui.main_window import MAX_MIN_WINDOW_WIDTH, MIN_WINDOW_WIDTH, MainWindow
from ui.operation_controller import FeedbackServices, OperationController
from ui.ribbon.icons import ICON_NAMES, make_icon
from ui.ribbon.tab_tools import ToolsTab
from ui.ribbon.tool_button import RibbonToolButton
from ui.styles.loader import apply_stylesheet
from ui.workers.qt_operation_runner import QtOperationRunner

MIB = 1024 * 1024
DOC = Path("C:/docs/informe.pdf")


def open_window(qtbot: QtBot, *, with_document: bool = True, **kwargs: Any) -> MainWindow:
    window = MainWindow(validate_pdf=lambda path: PdfInfo(7, False, False, True), **kwargs)
    qtbot.addWidget(window)
    if with_document:
        assert window.open_pdf(DOC)
    return window


# --- pestaña y botón -------------------------------------------------------------------------


def test_the_ribbon_has_a_fifth_tab_called_herramientas(qtbot: QtBot) -> None:
    window = open_window(qtbot, with_document=False)
    assert window.ribbon.count() == 5
    assert window.ribbon.tab_titles()[-1] == "Herramientas"
    assert window.ribbon.widget(4) is window.tools_tab
    assert strings_es.Ribbon.TABS[-1] == "Herramientas"


def test_the_compress_button_has_icon_label_and_a_short_tooltip(qtbot: QtBot) -> None:
    tab = ToolsTab()
    qtbot.addWidget(tab)
    tab.set_document_open(True)
    button = tab.compress_button
    assert button.text() == "Comprimir PDF" and button.accessibleName() == "Comprimir PDF"
    assert "compress" in ICON_NAMES and not make_icon("compress").isNull()
    assert not button.icon().isNull()
    assert 0 < len(button.toolTip()) <= strings_es.RIBBON_TOOLTIP_MAX_CHARS
    assert strings_es.Ribbon.COMPRESS in strings_es.Ribbon.TOOLS  # lo cubre el chequeo global de tooltips


def test_the_compress_button_needs_a_document(qtbot: QtBot) -> None:
    window = open_window(qtbot, with_document=False)
    button = window.tools_tab.compress_button
    assert not button.isEnabled()
    assert button.toolTip() == strings_es.Ribbon.NEEDS_DOCUMENT_TOOLTIP
    assert window.open_pdf(DOC)
    assert button.isEnabled() and button.toolTip() == strings_es.Ribbon.COMPRESS.tooltip
    window.set_document_open(None)
    assert not button.isEnabled()


def test_the_compress_button_is_blocked_during_an_operation(qtbot: QtBot) -> None:
    window = open_window(qtbot)
    button = window.tools_tab.compress_button
    window.set_operation_running(True)
    assert not window.tools_tab.isEnabled() and not button.isEnabled()
    window.set_operation_running(False)
    assert window.tools_tab.isEnabled() and button.isEnabled()


def test_clicking_the_button_calls_the_compress_action(qtbot: QtBot) -> None:
    window = open_window(qtbot)
    calls: list[str] = []
    actions = SimpleNamespace(
        **{
            name: (lambda *a, **k: None)
            for name in (
                "add_merge_files", "merge", "split", "extract", "delete", "rotate", "to_word", "to_markdown",
                "make_searchable", "to_images", "from_images", "feedback", "shutdown", "protect", "unlock",
            )
        },
        compress=lambda: calls.append("compress"),
    )
    window.bind_operations(actions)  # type: ignore[arg-type]
    window.tools_tab.compress_button.click()
    assert calls == ["compress"]


# --- cinta: altura fija y ancho mínimo ---------------------------------------------------------


def test_the_ribbon_keeps_a_fixed_height_across_the_five_tabs(qtbot: QtBot) -> None:
    app = QApplication.instance()
    assert isinstance(app, QApplication) and apply_stylesheet(app)
    try:
        window = open_window(qtbot)
        window.resize(MIN_WINDOW_WIDTH, 700)
        window.show()
        heights: set[int] = set()
        hints: set[int] = set()
        for index in range(window.ribbon.count()):
            window.ribbon.setCurrentIndex(index)
            qtbot.wait(10)
            heights.add(window.ribbon.height())
            hints.add(window.ribbon.sizeHint().height())
        assert len(heights) == 1 and len(hints) == 1
        # La pestaña nueva no es la que manda el alto: «Unir» sigue siendo la más alta.
        assert window.tools_tab.sizeHint().height() <= window.merge_tab.sizeHint().height()
    finally:
        app.setStyleSheet("")


def test_at_the_minimum_width_nothing_overflows(qtbot: QtBot) -> None:
    app = QApplication.instance()
    assert isinstance(app, QApplication) and apply_stylesheet(app)
    try:
        window = open_window(qtbot)
        window.resize(window.minimumSize())
        window.show()
        qtbot.wait(30)
        assert window.minimumWidth() == MIN_WINDOW_WIDTH <= MAX_MIN_WINDOW_WIDTH
        ribbon = window.ribbon
        window.ribbon.setCurrentWidget(window.tools_tab)
        qtbot.wait(10)
        bar = ribbon.tabBar()
        for tab in range(bar.count()):  # ninguna pestaña recortada
            assert bar.tabRect(tab).width() >= bar.tabSizeHint(tab).width()
        leftmost = ribbon.change_pdf_button
        assert bar.mapTo(window, bar.rect().topRight()).x() < leftmost.mapTo(window, leftmost.rect().topLeft()).x()
        about = ribbon.about_button
        assert about.mapTo(window, about.rect().topRight()).x() <= window.width()
        tab = window.tools_tab
        assert tab.minimumSizeHint().width() < MIN_WINDOW_WIDTH
        squeezed = [
            b.text() for b in tab.findChildren(RibbonToolButton) if b.width() < b.minimumSizeHint().width()
        ]
        assert squeezed == []
        button = tab.compress_button
        assert 0 <= button.x() and button.x() + button.width() <= tab.width()
        assert button.height() >= button.sizeHint().height()
    finally:
        app.setStyleSheet("")


# --- diálogo ---------------------------------------------------------------------------------


def test_the_dialog_offers_three_levels_with_balanced_preselected(qtbot: QtBot) -> None:
    dialog = CompressOptionsDialog("informe.pdf", 7, int(12.4 * MIB))
    qtbot.addWidget(dialog)
    assert list(dialog.radios) == [CompressionLevel.LOW, CompressionLevel.MEDIUM, CompressionLevel.HIGH]
    assert [r.text() for r in dialog.radios.values()] == [
        "Ligera — máxima calidad",
        "Equilibrada — recomendada",
        "Máxima — menor peso",
    ]
    assert dialog.level() is CompressionLevel.MEDIUM
    assert [r.isChecked() for r in dialog.radios.values()] == [False, True, False]
    for tool in strings_es.CompressDialog.TOOLS:
        assert 0 < len(tool.tooltip) <= strings_es.RIBBON_TOOLTIP_MAX_CHARS
    for radio in dialog.radios.values():
        assert radio.toolTip()


@pytest.mark.parametrize("level", list(CompressionLevel))
def test_the_dialog_returns_the_chosen_level(qtbot: QtBot, level: CompressionLevel) -> None:
    dialog = CompressOptionsDialog("informe.pdf", 7, 1000)
    qtbot.addWidget(dialog)
    dialog.radios[level].setChecked(True)
    assert dialog.level() is level


def test_the_dialog_shows_name_pages_size_and_the_preservation_note(qtbot: QtBot) -> None:
    dialog = CompressOptionsDialog("informe.pdf", 7, int(12.4 * MIB))
    qtbot.addWidget(dialog)
    assert dialog.file_label.text() == "informe.pdf · 7 páginas · 12,4 MB"
    assert "\\" not in dialog.file_label.text() and "/" not in dialog.file_label.text()
    assert dialog.note_label.text() == "Conserva texto e índice · tu PDF original no cambia."
    assert dialog.windowTitle() == "Comprimir PDF"
    ok = dialog.buttons.button(dialog.buttons.StandardButton.Ok)
    assert ok is not None and ok.text() == "Comprimir"


# --- formato ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("size", "expected"),
    [
        (0, "0 bytes"),
        (512, "512 bytes"),
        (1024, "1 KB"),
        (850 * 1024, "850 KB"),
        (int(12.4 * MIB), "12,4 MB"),
        (int(3.1 * MIB), "3,1 MB"),
        (MIB, "1,0 MB"),
        (int(1.5 * 1024 * MIB), "1,5 GB"),
    ],
)
def test_file_sizes_are_readable_with_a_decimal_comma(size: int, expected: str) -> None:
    assert format_file_size(size) == expected


def test_file_info_uses_singular_for_one_page() -> None:
    assert format_file_info("a.pdf", 1, 2048) == "a.pdf · 1 página · 2 KB"


def result(original: int, final: int) -> CompressionResult:
    return CompressionResult(Path("C:/docs/out.pdf"), original, final, 7)


def test_the_summary_shows_before_after_and_percentage() -> None:
    summary = compression_summary(result(int(12.4 * MIB), int(3.1 * MIB)))
    assert summary.splitlines()[0] == "12,4 MB → 3,1 MB (-75 %)"
    assert summary.splitlines()[1] == "Ahorro: 9,3 MB"


def test_the_summary_shows_kilobytes_for_small_files() -> None:
    summary = compression_summary(result(800 * 1024, 200 * 1024))
    assert summary.splitlines()[0] == "800 KB → 200 KB (-75 %)"
    assert summary.splitlines()[1] == "Ahorro: 600 KB"


def test_a_tiny_saving_is_not_shown_as_zero_percent() -> None:
    summary = compression_summary(result(10 * MIB, 10 * MIB - 1024))
    assert "(menos de 1 %)" in summary and "-0" not in summary


def test_an_almost_total_reduction_never_shows_one_hundred_percent() -> None:
    assert "(-99 %)" in compression_summary(result(100 * MIB, 1))


def test_an_already_optimized_pdf_gets_a_transparent_message() -> None:
    for original, final in ((int(2.5 * MIB), int(2.5 * MIB)), (1000, 1200)):
        text = compression_summary(result(original, final))
        assert "ya estaba optimizado" in text and "no se pudo reducir más" in text
        assert "→" not in text and "%" not in text
    assert "2,5 MB" in compression_summary(result(int(2.5 * MIB), int(2.5 * MIB)))


def test_an_empty_original_does_not_break_the_summary() -> None:
    assert "ya estaba optimizado" in compression_summary(result(0, 0))


# --- flujo con el controlador ----------------------------------------------------------------


class _Opener:
    def open_path(self, path: Path) -> None: ...
    def reveal_in_folder(self, path: Path) -> None: ...


class _Dialogs:
    def __init__(
        self,
        level: CompressionLevel | CompressChoice | None,
        destination: Path | None = Path("C:/out/r.pdf"),
    ) -> None:
        self.level = CompressChoice(level) if isinstance(level, CompressionLevel) else level
        self.destination = destination
        self.asked: list[tuple[Path, int, int]] = []
        self.suggested: list[Path] = []

    def compress_options(self, source: Path, total_pages: int, size_bytes: int) -> CompressChoice | None:
        self.asked.append((source, total_pages, size_bytes))
        return self.level

    def save_file(self, title: str, suggested: Path, file_filter: str) -> Path | None:
        self.suggested.append(suggested)
        return self.destination

    def __getattr__(self, name: str) -> Any:
        return lambda *args, **kwargs: None


class _Recorder:
    def __init__(self, final: int = int(3.1 * MIB)) -> None:
        self.requests: list[CompressRequest] = []
        self.final = final

    def execute(self, request: CompressRequest, progress: Any, token: Any) -> CompressionResult:
        self.requests.append(request)
        return CompressionResult(request.destination, int(12.4 * MIB), self.final, 7)


def make_controller(
    qtbot: QtBot, dialogs: _Dialogs, recorder: _Recorder
) -> tuple[MainWindow, OperationController]:
    window = open_window(qtbot, shell_opener=_Opener())  # type: ignore[arg-type]
    runner = QtOperationRunner(OperationRegistry(), MessageCatalog(), parent=window)
    feedback = FeedbackServices(send=None, copy=None, app_version="0", mail_configured=False)  # type: ignore[arg-type]
    files = SimpleNamespace(stat_input=lambda path: SimpleNamespace(size_bytes=int(12.4 * MIB)))
    cases = SimpleNamespace(compress=recorder)
    return window, OperationController(window, runner, cases, files, feedback, dialogs)  # type: ignore[arg-type]


def test_compress_runs_with_the_chosen_level_and_shows_the_saving(qtbot: QtBot) -> None:
    dialogs, recorder = _Dialogs(CompressionLevel.HIGH), _Recorder()
    window, controller = make_controller(qtbot, dialogs, recorder)
    controller.compress()
    qtbot.waitUntil(lambda: bool(recorder.requests) and not controller.is_running, timeout=5000)
    request = recorder.requests[0]
    assert request.source == DOC and request.destination == Path("C:/out/r.pdf")
    assert request.level is CompressionLevel.HIGH
    assert dialogs.asked == [(DOC, 7, int(12.4 * MIB))]
    assert dialogs.suggested == [Path("C:/docs/informe_comprimido.pdf")]
    panel = window.confirmation_panel
    assert panel is not None and panel.isVisibleTo(window)
    assert panel.summary_label.isVisibleTo(window)
    assert panel.summary_label.text() == "12,4 MB → 3,1 MB (-75 %)\nAhorro: 9,3 MB"
    assert panel.outputs == (Path("C:/out/r.pdf"),)
    assert panel.open_file_button.isEnabled() and panel.open_folder_button.isEnabled()


def test_an_already_optimized_pdf_shows_the_honest_message(qtbot: QtBot) -> None:
    dialogs, recorder = _Dialogs(CompressionLevel.MEDIUM), _Recorder(final=int(12.4 * MIB))
    window, controller = make_controller(qtbot, dialogs, recorder)
    controller.compress()
    qtbot.waitUntil(lambda: bool(recorder.requests) and not controller.is_running, timeout=5000)
    panel = window.confirmation_panel
    assert panel is not None
    assert "ya estaba optimizado" in panel.summary_label.text()


def test_cancelling_the_dialog_or_the_save_dialog_starts_nothing(qtbot: QtBot) -> None:
    for dialogs in (_Dialogs(None), _Dialogs(CompressionLevel.LOW, destination=None)):
        recorder = _Recorder()
        _window, controller = make_controller(qtbot, dialogs, recorder)
        controller.compress()
        assert recorder.requests == [] and not controller.is_running


def test_without_a_document_compress_does_nothing(qtbot: QtBot) -> None:
    dialogs, recorder = _Dialogs(CompressionLevel.LOW), _Recorder()
    window = open_window(qtbot, with_document=False)
    runner = QtOperationRunner(OperationRegistry(), MessageCatalog(), parent=window)
    feedback = FeedbackServices(send=None, copy=None, app_version="0", mail_configured=False)  # type: ignore[arg-type]
    controller = OperationController(
        window, runner, SimpleNamespace(compress=recorder), object(), feedback, dialogs  # type: ignore[arg-type]
    )
    controller.compress()
    assert dialogs.asked == [] and recorder.requests == []


def test_the_summary_hides_for_other_operations(qtbot: QtBot) -> None:
    window = open_window(qtbot, shell_opener=_Opener())  # type: ignore[arg-type]
    panel = window.confirmation_panel
    assert panel is not None
    window.show_result((Path("C:/docs/x.pdf"),), (), "12,4 MB → 3,1 MB (-75 %)")
    assert panel.summary_label.isVisibleTo(window)
    window.show_result((Path("C:/docs/y.pdf"),))
    assert not panel.summary_label.isVisibleTo(window) and panel.summary_label.text() == ""
