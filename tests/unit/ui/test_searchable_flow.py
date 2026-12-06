"""«PDF buscable» pasa a «Detectar texto (escaneados)»: etiqueta, tooltip y flujo con diálogo
y rango opcional."""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PySide6.QtWidgets import QWidget
from pytestqt.qtbot import QtBot

from application.messages_es import MessageCatalog
from application.operation_registry import OperationRegistry
from application.ports.pdf_engine import PdfInfo
from application.use_cases.analyze_scanned_pages import ScanAnalysis, ScanAnalysisRequest
from application.use_cases.common import OperationResult
from application.use_cases.make_searchable import SearchableRequest
from ui import strings_es
from ui.dialogs.searchable_choice import SearchableChoice
from ui.dialogs.searchable_options_dialog import SearchableOptionsDialog
from ui.main_window import MainWindow
from ui.operation_controller import FeedbackServices, OperationController
from ui.ribbon.tab_convert import ConvertTab
from ui.workers.qt_operation_runner import QtOperationRunner

from .test_word_flow import _Analyzer

TOOLTIP = "Agrega texto copiable y buscable a páginas escaneadas sin cambiar el PDF"


def test_convert_tab_renames_the_button_and_updates_its_tooltip(qtbot: QtBot) -> None:
    tab = ConvertTab()
    qtbot.addWidget(tab)
    tab.set_document_open(True)  # sin PDF el tooltip pide abrir uno
    button = tab.make_searchable_button
    assert button.text() == "Detectar texto\n(escaneados)"  # 2 líneas en la cinta
    assert button.accessibleName() == "Detectar texto (escaneados)"
    assert strings_es.SearchableDialog.TITLE == "Detectar texto (escaneados)"  # diálogo: 1 línea
    assert "copiable" not in button.text().lower() and "buscable" not in button.text().lower()
    assert button.toolTip() == TOOLTIP
    assert strings_es.Ribbon.MAKE_SEARCHABLE.tooltip == TOOLTIP
    assert len(button.toolTip()) <= strings_es.RIBBON_TOOLTIP_MAX_CHARS
    assert not button.icon().isNull()


def test_every_ribbon_tooltip_is_still_short() -> None:
    for tool in strings_es.Ribbon.TOOLS:
        assert len(tool.tooltip_with_shortcut()) <= strings_es.RIBBON_TOOLTIP_MAX_CHARS, tool.label


def test_shortcuts_group_covers_both_lists(qtbot: QtBot) -> None:
    groups = dict(strings_es.Shortcuts.GROUPS)
    assert strings_es.Shortcuts.GROUP_MERGE == "Unir e Imágenes a PDF"
    entries = groups["Unir e Imágenes a PDF"]
    assert [keys for keys, _ in entries] == [
        "Ctrl + clic",
        "Shift + clic",
        "Arrastrar desde el fondo",
        "Arrastrar una tarjeta",
        "Supr  /  Backspace",
    ]
    assert not any("PDFs" in action for _, action in entries)  # valen para ambas listas


class _Dialogs:
    def __init__(
        self,
        choice: SearchableChoice | None,
        destination: str = "C:/s/out.pdf",
        *,
        confirm: bool = True,
    ) -> None:
        self.choice = choice
        self.destination = destination
        self.confirm_answer = confirm
        self.asked: list[tuple[Path, int, tuple[int, ...]]] = []
        self.events: list[str] = []
        self.confirms: list[tuple[str, str]] = []
        self.saved = 0

    def searchable_options(
        self, source: Path, total_pages: int, scanned_pages: Sequence[int] = ()
    ) -> SearchableChoice | None:
        self.events.append("searchable_options")
        self.asked.append((source, total_pages, tuple(scanned_pages)))
        return self.choice

    def save_file(self, title: str, suggested: Path, file_filter: str) -> Path | None:
        self.events.append("save_file")
        self.saved += 1
        return Path(self.destination)

    def confirm(self, title: str, message: str) -> bool:
        self.events.append("confirm")
        self.confirms.append((title, message))
        return self.confirm_answer

    def __getattr__(self, name: str) -> Any:
        return lambda *args, **kwargs: None


class _Recorder:
    def __init__(self) -> None:
        self.requests: list[Any] = []

    def execute(self, request: Any, progress: Any, token: Any) -> OperationResult:
        self.requests.append(request)
        return OperationResult((request.destination,), (3,), ())


def _controller(
    qtbot: QtBot,
    dialogs: _Dialogs,
    recorder: _Recorder,
    scanned: tuple[int, ...] = (1, 2),
    *,
    analyzer: _Analyzer | None = None,
) -> OperationController:
    window = MainWindow(validate_pdf=lambda path: PdfInfo(3, False, False, True))
    qtbot.addWidget(window)
    assert window.open_pdf(Path("doc.pdf"))
    runner = QtOperationRunner(OperationRegistry(), MessageCatalog(), parent=window)
    feedback = FeedbackServices(send=None, copy=None, app_version="0", mail_configured=False)  # type: ignore[arg-type]
    cases = SimpleNamespace(
        make_searchable=recorder,
        analyze_scanned_pages=analyzer if analyzer is not None else _Analyzer(ScanAnalysis(3, scanned)),
    )
    return OperationController(window, runner, cases, object(), feedback, dialogs)  # type: ignore[arg-type]


def _run(qtbot: QtBot, controller: OperationController, done: Any) -> None:
    controller.make_searchable()
    qtbot.waitUntil(lambda: done() and not controller.is_running, timeout=5000)


@pytest.mark.parametrize("range_text", [None, "1-2, 3"])
def test_make_searchable_passes_the_chosen_range_to_the_use_case(
    qtbot: QtBot, range_text: str | None
) -> None:
    dialogs, recorder = _Dialogs(SearchableChoice(range_text)), _Recorder()
    controller = _controller(qtbot, dialogs, recorder)
    _run(qtbot, controller, lambda: bool(recorder.requests))
    request = recorder.requests[0]
    assert isinstance(request, SearchableRequest)
    assert request.range_text == range_text
    assert request.source == Path("doc.pdf") and request.destination == Path("C:/s/out.pdf")
    assert request.continue_without_scanned is False
    assert dialogs.asked == [(Path("doc.pdf"), 3, (1, 2))]  # el diálogo recibe las escaneadas
    assert dialogs.confirms == []


def test_the_analysis_runs_first_then_the_options_then_the_destination(qtbot: QtBot) -> None:
    analyzer = _Analyzer(ScanAnalysis(3, (1,)))
    dialogs, recorder = _Dialogs(SearchableChoice(None)), _Recorder()
    controller = _controller(qtbot, dialogs, recorder, analyzer=analyzer)
    controller.make_searchable()
    assert controller.is_running  # el análisis corre en segundo plano
    qtbot.waitUntil(lambda: bool(recorder.requests) and not controller.is_running, timeout=5000)
    assert analyzer.requests == [ScanAnalysisRequest(Path("doc.pdf"))]
    assert dialogs.events == ["searchable_options", "save_file"]


def test_cancelling_the_options_dialog_asks_nothing_more_and_starts_nothing(qtbot: QtBot) -> None:
    dialogs, recorder = _Dialogs(None), _Recorder()
    controller = _controller(qtbot, dialogs, recorder)
    _run(qtbot, controller, lambda: bool(dialogs.events))
    assert dialogs.saved == 0 and recorder.requests == [] and not controller.is_running


def test_a_pdf_without_scanned_pages_warns_before_options_and_destination(qtbot: QtBot) -> None:
    dialogs, recorder = _Dialogs(SearchableChoice(None), confirm=True), _Recorder()
    controller = _controller(qtbot, dialogs, recorder, scanned=())
    _run(qtbot, controller, lambda: bool(recorder.requests))
    assert dialogs.events == ["confirm", "save_file"]  # el selector de páginas ni se abre
    assert dialogs.asked == []
    assert dialogs.confirms[0][0] == strings_es.FileDialogs.NO_SCANNED_TITLE
    assert "no tiene páginas escaneadas" in dialogs.confirms[0][1]
    request = recorder.requests[0]
    assert request.continue_without_scanned is True and request.range_text is None


def test_cancelling_the_no_scanned_warning_asks_no_destination_and_runs_nothing(qtbot: QtBot) -> None:
    dialogs, recorder = _Dialogs(SearchableChoice(None), confirm=False), _Recorder()
    controller = _controller(qtbot, dialogs, recorder, scanned=())
    _run(qtbot, controller, lambda: bool(dialogs.events))
    assert dialogs.events == ["confirm"]
    assert dialogs.saved == 0 and recorder.requests == [] and not controller.is_running


def test_a_range_without_scanned_pages_warns_before_the_destination(qtbot: QtBot) -> None:
    dialogs, recorder = _Dialogs(SearchableChoice("1"), confirm=True), _Recorder()
    controller = _controller(qtbot, dialogs, recorder, scanned=(2,))
    _run(qtbot, controller, lambda: bool(recorder.requests))
    assert dialogs.events == ["searchable_options", "confirm", "save_file"]
    request = recorder.requests[0]
    assert request.range_text == "1" and request.continue_without_scanned is True


def test_cancelling_the_warning_for_a_range_without_scanned_pages_stops(qtbot: QtBot) -> None:
    dialogs, recorder = _Dialogs(SearchableChoice("1"), confirm=False), _Recorder()
    controller = _controller(qtbot, dialogs, recorder, scanned=(2,))
    _run(qtbot, controller, lambda: bool(dialogs.events) and "confirm" in dialogs.events)
    assert dialogs.events == ["searchable_options", "confirm"] and recorder.requests == []


def test_a_range_that_includes_a_scanned_page_does_not_warn(qtbot: QtBot) -> None:
    dialogs, recorder = _Dialogs(SearchableChoice("2-3")), _Recorder()
    controller = _controller(qtbot, dialogs, recorder, scanned=(2,))
    _run(qtbot, controller, lambda: bool(recorder.requests))
    assert dialogs.confirms == [] and recorder.requests[0].continue_without_scanned is False


def test_the_analysis_failure_shows_a_message_and_opens_nothing(qtbot: QtBot) -> None:
    from domain.errors import InputUnreadableError
    from domain.file_policy import InputProblem

    messages: list[str] = []
    dialogs, recorder = _Dialogs(SearchableChoice(None)), _Recorder()
    dialogs.message = messages.append  # type: ignore[method-assign]
    analyzer = _Analyzer(InputUnreadableError("doc.pdf", InputProblem.NOT_FOUND))
    controller = _controller(qtbot, dialogs, recorder, analyzer=analyzer)
    controller.make_searchable()
    qtbot.waitUntil(lambda: bool(messages) and not controller.is_running, timeout=5000)
    assert dialogs.events == [] and recorder.requests == []


# -- el diálogo de opciones ---------------------------------------------------------------------


def test_the_dialog_summarises_the_scanned_pages(qtbot: QtBot) -> None:
    dialog = SearchableOptionsDialog(40, [11, 12, 13, 14, 20])
    qtbot.addWidget(dialog)
    dialog.show()
    assert dialog.scanned_summary_label.text() == "Se detectaron 5 páginas escaneadas: 12-15, 21"
    assert dialog.select_scanned_button.text() == "Elegir escaneadas"
    assert not dialog.select_scanned_button.isHidden()


def test_the_dialog_summary_for_a_single_page(qtbot: QtBot) -> None:
    dialog = SearchableOptionsDialog(10, [4])
    qtbot.addWidget(dialog)
    assert dialog.scanned_summary_label.text() == "Se detectó 1 página escaneada: 5"


def test_without_scanned_pages_the_summary_and_button_are_hidden(qtbot: QtBot) -> None:
    dialog = SearchableOptionsDialog(10)
    qtbot.addWidget(dialog)
    dialog.show()
    assert dialog.scanned_summary_label.isHidden() and dialog.select_scanned_button.isHidden()
    dialog.select_scanned()  # sin escaneadas no hace nada
    assert dialog.range_text() == ""


def test_the_pick_scanned_button_marks_them_in_the_picker_and_the_field(qtbot: QtBot) -> None:
    dialog = SearchableOptionsDialog(10, [3, 4, 7])
    qtbot.addWidget(dialog)
    dialog.show()
    assert dialog.range_text() == ""  # al abrir no se marca nada por su cuenta
    dialog.select_scanned_button.click()
    assert dialog.page_picker.selected_pages() == [3, 4, 7]
    assert dialog.range_text() == "4-5, 8"
    assert dialog.choice() == SearchableChoice("4-5, 8")


def test_initial_pages_from_the_side_panel_are_kept_until_the_button_is_pressed(qtbot: QtBot) -> None:
    dialog = SearchableOptionsDialog(10, [3, 4, 7], initial_pages=[0, 1, 2])
    qtbot.addWidget(dialog)
    assert dialog.range_text() == "1-3" and dialog.page_picker.selected_pages() == [0, 1, 2]
    dialog.select_scanned_button.click()
    assert dialog.page_picker.selected_pages() == [3, 4, 7]


def test_scanned_pages_outside_the_document_are_ignored(qtbot: QtBot) -> None:
    dialog = SearchableOptionsDialog(5, [2, 9, -1])
    qtbot.addWidget(dialog)
    assert dialog.scanned_pages == [2]


def test_the_controller_passes_scanned_pages_to_the_real_dialog(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    from ui.qt_dialogs import QtDialogs

    parent = MainWindow()
    qtbot.addWidget(parent)
    seen: dict[str, Any] = {}

    def fake_exec(self: SearchableOptionsDialog) -> int:
        seen["scanned"] = self.scanned_pages
        return 0

    monkeypatch.setattr(SearchableOptionsDialog, "exec", fake_exec)
    assert QtDialogs(parent).searchable_options(Path("d.pdf"), 10, (1, 2)) is None
    assert seen["scanned"] == [1, 2]


def test_suggested_file_name_uses_the_new_wording() -> None:
    assert strings_es.FileDialogs.SUFFIX_SEARCHABLE == "copiable"


def test_viewer_thumbnail_selection_feeds_the_dialogs_initial_pages(
    qtbot: QtBot, tmp_path: Path
) -> None:
    from tests.unit.ui.test_search_and_toc import TIMEOUT_MS, _ready
    from ui.qt_dialogs import QtDialogs

    window = _ready(qtbot, tmp_path)
    assert window.thumbnails is not None
    qtbot.waitUntil(lambda: window.thumbnails is not None and window.thumbnails.count() == 4, timeout=TIMEOUT_MS)
    window.thumbnails.set_selected_pages([1, 2])
    assert window.selected_thumbnail_pages() == [1, 2]
    dialogs = QtDialogs(
        window,
        selected_pages=window.selected_thumbnail_pages,
        document_path=lambda: window.document_path,
    )
    assert list(dialogs._initial_pages()) == [1, 2]
    assert dialogs._current_source() == window.document_path

def test_long_label_fits_the_convert_tab_without_widening_the_window(qtbot: QtBot) -> None:
    from PySide6.QtWidgets import QApplication

    from ui.main_window import MIN_WINDOW_WIDTH, MainWindow
    from ui.styles.loader import apply_stylesheet

    app = QApplication.instance()
    assert isinstance(app, QApplication)
    assert apply_stylesheet(app)
    try:
        window = MainWindow()
        qtbot.addWidget(window)
        window.resize(MIN_WINDOW_WIDTH, 700)
        window.show()
        window.ribbon.setCurrentWidget(window.convert_tab)
        QApplication.processEvents()
        assert window.minimumWidth() == MIN_WINDOW_WIDTH
        tab = window.convert_tab
        assert tab.minimumSizeHint().width() < MIN_WINDOW_WIDTH
        button = tab.make_searchable_button
        metrics = button.fontMetrics()
        for line in button.text().split("\n"):  # cada línea cabe entera: sin «…»
            assert metrics.horizontalAdvance(line) < button.width()
        assert button.height() >= button.sizeHint().height()  # las 2 líneas caben en alto
        buttons = (
            tab.to_word_button,
            tab.to_markdown_button,
            button,
            tab.to_images_button,
            tab.from_images_button,
        )
        assert len({b.height() for b in buttons}) == 1 and len({b.y() for b in buttons}) == 1
        lefts = [b.x() for b in buttons]
        assert lefts == sorted(lefts)
        # Los 5 botones caben dentro de la pestaña (y esta dentro del ancho mínimo de la ventana).
        assert buttons[-1].geometry().right() < tab.width() <= MIN_WINDOW_WIDTH
        for each in buttons:
            for part in each.text().split("\n"):
                assert each.fontMetrics().horizontalAdvance(part) < each.width()  # sin «…»
        # Con el mismo icono en los 5, el icono empieza en la misma fila de píxeles.
        icon = tab.to_word_button.icon()
        for other in buttons[1:]:
            other.setIcon(icon)
        QApplication.processEvents()
        assert len({_first_ink_row(b) for b in buttons}) == 1
        # La cinta no crece: la pestaña «Unir» sigue siendo la más alta.
        assert tab.sizeHint().height() <= window.merge_tab.sizeHint().height()
    finally:
        app.setStyleSheet("")

def _first_ink_row(button: QWidget) -> int:
    image = button.grab().toImage()
    background = image.pixelColor(1, 1)
    for y in range(image.height()):
        if any(image.pixelColor(x, y) != background for x in range(image.width())):
            return y
    return -1


def test_reserved_label_lines_only_add_height_to_one_line_buttons(qtbot: QtBot) -> None:
    from ui.ribbon.tool_button import RibbonToolButton

    single = RibbonToolButton(strings_es.Ribbon.TO_WORD, "word")
    double = RibbonToolButton(strings_es.Ribbon.MAKE_SEARCHABLE, "searchable")
    for widget in (single, double):
        qtbot.addWidget(widget)
    natural = single.sizeHint().height()
    single.reserve_label_lines(2)
    double.reserve_label_lines(2)
    assert single.sizeHint().height() == natural + single.fontMetrics().lineSpacing()
    assert single.minimumSizeHint().height() == single.sizeHint().height()  # sin sumar dos veces
    assert double.sizeHint().height() == single.sizeHint().height()
    widest = max(double.fontMetrics().horizontalAdvance(line) for line in double.text().split("\n"))
    assert double.sizeHint().width() < double.fontMetrics().horizontalAdvance(double.text())
    assert double.sizeHint().width() >= widest