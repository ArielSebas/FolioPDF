"""«PDF buscable» pasa a «Detectar texto (escaneados)»: etiqueta, tooltip y flujo con diálogo
y rango opcional."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PySide6.QtWidgets import QWidget
from pytestqt.qtbot import QtBot

from application.messages_es import MessageCatalog
from application.operation_registry import OperationRegistry
from application.ports.pdf_engine import PdfInfo
from application.use_cases.common import OperationResult
from application.use_cases.make_searchable import SearchableRequest
from ui import strings_es
from ui.dialogs.searchable_choice import SearchableChoice
from ui.main_window import MainWindow
from ui.operation_controller import FeedbackServices, OperationController
from ui.ribbon.tab_convert import ConvertTab
from ui.workers.qt_operation_runner import QtOperationRunner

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
    def __init__(self, choice: SearchableChoice | None, destination: str = "C:/s/out.pdf") -> None:
        self.choice = choice
        self.destination = destination
        self.asked: list[tuple[Path, int]] = []
        self.saved = 0

    def searchable_options(self, source: Path, total_pages: int) -> SearchableChoice | None:
        self.asked.append((source, total_pages))
        return self.choice

    def save_file(self, title: str, suggested: Path, file_filter: str) -> Path | None:
        self.saved += 1
        return Path(self.destination)

    def __getattr__(self, name: str) -> Any:
        return lambda *args, **kwargs: None


class _Recorder:
    def __init__(self) -> None:
        self.requests: list[Any] = []

    def execute(self, request: Any, progress: Any, token: Any) -> OperationResult:
        self.requests.append(request)
        return OperationResult((request.destination,), (3,), ())


def _controller(
    qtbot: QtBot, dialogs: _Dialogs, recorder: _Recorder
) -> OperationController:
    window = MainWindow(validate_pdf=lambda path: PdfInfo(3, False, False, True))
    qtbot.addWidget(window)
    assert window.open_pdf(Path("doc.pdf"))
    runner = QtOperationRunner(OperationRegistry(), MessageCatalog(), parent=window)
    feedback = FeedbackServices(send=None, copy=None, app_version="0", mail_configured=False)  # type: ignore[arg-type]
    cases = SimpleNamespace(make_searchable=recorder)
    return OperationController(window, runner, cases, object(), feedback, dialogs)  # type: ignore[arg-type]


@pytest.mark.parametrize("range_text", [None, "1-2, 3"])
def test_make_searchable_passes_the_chosen_range_to_the_use_case(
    qtbot: QtBot, range_text: str | None
) -> None:
    dialogs, recorder = _Dialogs(SearchableChoice(range_text)), _Recorder()
    controller = _controller(qtbot, dialogs, recorder)
    controller.make_searchable()
    qtbot.waitUntil(lambda: bool(recorder.requests) and not controller.is_running, timeout=5000)
    request = recorder.requests[0]
    assert isinstance(request, SearchableRequest)
    assert request.range_text == range_text
    assert request.source == Path("doc.pdf") and request.destination == Path("C:/s/out.pdf")
    assert dialogs.asked == [(Path("doc.pdf"), 3)]


def test_cancelling_the_options_dialog_asks_nothing_more_and_starts_nothing(qtbot: QtBot) -> None:
    dialogs, recorder = _Dialogs(None), _Recorder()
    controller = _controller(qtbot, dialogs, recorder)
    controller.make_searchable()
    assert dialogs.saved == 0 and recorder.requests == [] and not controller.is_running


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