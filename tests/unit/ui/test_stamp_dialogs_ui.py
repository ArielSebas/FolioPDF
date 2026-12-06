"""«Numerar páginas» y «Marca de agua» en la interfaz: pestaña, diálogos y flujo del controlador."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QApplication, QWidget
from pytestqt.qtbot import QtBot

from application.messages_es import MessageCatalog
from application.operation_registry import OperationRegistry
from application.ports.pdf_engine import PdfInfo
from application.use_cases.add_page_numbers import PageNumbersRequest
from application.use_cases.add_watermark import WatermarkRequest
from domain.page_numbers import (
    PageNumberFormat,
    PageNumberOptions,
    PageNumberPosition,
    PageNumberResult,
    PageNumberScope,
)
from domain.watermark import (
    WatermarkColor,
    WatermarkLayout,
    WatermarkOptions,
    WatermarkResult,
    WatermarkScope,
    WatermarkSize,
)
from ui import strings_es
from ui.dialogs.page_numbers_dialog import DIALOG_WIDTH as NUMBERS_WIDTH
from ui.dialogs.page_numbers_dialog import PageNumbersDialog
from ui.dialogs.watermark_dialog import DIALOG_WIDTH as WATERMARK_WIDTH
from ui.dialogs.watermark_dialog import WatermarkDialog
from ui.main_window import MIN_WINDOW_WIDTH, MainWindow
from ui.operation_controller import FeedbackServices, OperationController
from ui.ribbon.icons import ICON_NAMES, make_icon
from ui.ribbon.tab_tools import ToolsTab
from ui.ribbon.tool_button import RibbonToolButton
from ui.styles.loader import apply_stylesheet
from ui.workers.qt_operation_runner import QtOperationRunner

DOC = Path("C:/docs/informe.pdf")


# --- pestaña ---------------------------------------------------------------------------------


def test_the_tools_tab_has_five_buttons_with_short_tooltips(qtbot: QtBot) -> None:
    tab = ToolsTab()
    qtbot.addWidget(tab)
    buttons = [
        tab.compress_button,
        tab.protect_button,
        tab.unlock_button,
        tab.number_pages_button,
        tab.watermark_button,
    ]
    assert [b.text() for b in buttons] == [
        "Comprimir PDF",
        "Proteger PDF",
        "Quitar contraseña",
        "Numerar páginas",
        "Marca de agua",
    ]
    assert {"number_pages", "watermark"} <= ICON_NAMES
    for button in buttons:
        assert not button.icon().isNull() and 0 < len(button.toolTip()) <= 80
    for name in ("number_pages", "watermark"):
        assert not make_icon(name).isNull()
    for tool in (strings_es.Ribbon.NUMBER_PAGES, strings_es.Ribbon.WATERMARK):
        assert tool in strings_es.Ribbon.TOOLS and len(tool.tooltip_with_shortcut()) <= 80


def test_the_new_buttons_need_a_document_and_wait_for_operations(qtbot: QtBot) -> None:
    window = MainWindow(validate_pdf=lambda path: PdfInfo(3, False, False, True))
    qtbot.addWidget(window)
    tab = window.tools_tab
    assert not tab.number_pages_button.isEnabled() and not tab.watermark_button.isEnabled()
    assert tab.number_pages_button.toolTip() == strings_es.Ribbon.NEEDS_DOCUMENT_TOOLTIP
    assert window.open_pdf(DOC)
    assert tab.number_pages_button.isEnabled() and tab.watermark_button.isEnabled()
    window.set_operation_running(True)
    assert not tab.number_pages_button.isEnabled() and not tab.watermark_button.isEnabled()
    window.set_operation_running(False)
    assert tab.number_pages_button.isEnabled()


def test_the_new_buttons_trigger_their_actions(qtbot: QtBot) -> None:
    window = MainWindow(validate_pdf=lambda path: PdfInfo(3, False, False, True))
    qtbot.addWidget(window)
    assert window.open_pdf(DOC)
    calls: list[str] = []
    names = (
        "add_merge_files", "merge", "split", "extract", "delete", "rotate", "to_word", "to_markdown",
        "make_searchable", "to_images", "from_images", "feedback", "shutdown", "compress",
        "protect", "unlock",
    )  # fmt: skip
    actions = SimpleNamespace(
        **{name: (lambda *a, **k: None) for name in names},
        number_pages=lambda: calls.append("numbers"),
        watermark=lambda: calls.append("watermark"),
    )
    window.bind_operations(actions)  # type: ignore[arg-type]
    window.tools_tab.number_pages_button.click()
    window.tools_tab.watermark_button.click()
    assert calls == ["numbers", "watermark"]


def test_five_tools_keep_the_ribbon_height_and_fit_at_960(qtbot: QtBot) -> None:
    app = QApplication.instance()
    assert isinstance(app, QApplication) and apply_stylesheet(app)
    try:
        window = MainWindow(validate_pdf=lambda path: PdfInfo(7, False, False, True))
        qtbot.addWidget(window)
        assert window.open_pdf(DOC)
        window.resize(MIN_WINDOW_WIDTH, 700)
        window.show()
        heights: set[int] = set()
        for index in range(window.ribbon.count()):
            window.ribbon.setCurrentIndex(index)
            qtbot.wait(10)
            heights.add(window.ribbon.height())
        assert len(heights) == 1
        window.resize(window.minimumSize())
        window.ribbon.setCurrentWidget(window.tools_tab)
        qtbot.wait(30)
        tab = window.tools_tab
        buttons = tab.findChildren(RibbonToolButton)
        assert len(buttons) == 5
        assert len({b.height() for b in buttons}) == 1
        assert [b.text() for b in buttons if b.width() < b.minimumSizeHint().width()] == []
        assert max(b.mapTo(window, b.rect().topRight()).x() for b in buttons) <= window.width()
        assert tab.sizeHint().height() <= window.merge_tab.sizeHint().height()
    finally:
        app.setStyleSheet("")


# --- ventanas fantasma --------------------------------------------------------------------------


class _WindowSpy(QObject):
    def __init__(self) -> None:
        super().__init__()
        self.shown: list[str] = []

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.Show and isinstance(watched, QWidget) and watched.isWindow():
            self.shown.append(type(watched).__name__)
        return False


@pytest.mark.parametrize("protected", [False, True])
def test_the_dialogs_never_create_extra_top_level_windows(qtbot: QtBot, protected: bool) -> None:
    app = QApplication.instance()
    assert isinstance(app, QApplication)
    before = set(app.topLevelWidgets())
    spy = _WindowSpy()
    app.installEventFilter(spy)
    try:
        for dialog in (
            PageNumbersDialog("a.pdf", 10, source_is_protected=protected),
            WatermarkDialog("a.pdf", 10, source_is_protected=protected),
        ):
            qtbot.addWidget(dialog)
            assert spy.shown == []
            dialog.show()
            if isinstance(dialog, WatermarkDialog):
                dialog.text_edit.setText("€")
                dialog.custom_radio.setChecked(True)
                dialog.range_edit.setText("99")
                dialog.accept()
            else:
                dialog.custom_radio.setChecked(True)
                dialog.range_edit.setText("99")
                dialog.accept()
            qtbot.wait(50)
            extra = [w for w in app.topLevelWidgets() if w not in before and w is not dialog and w.isVisible()]
            assert extra == []
            assert spy.shown == [type(dialog).__name__]
            spy.shown.clear()
            dialog.close()
    finally:
        app.removeEventFilter(spy)


# --- PageNumbersDialog -------------------------------------------------------------------------


def numbers_dialog(qtbot: QtBot, pages: int = 34, protected: bool = False) -> PageNumbersDialog:
    dialog = PageNumbersDialog("informe largo.pdf", pages, source_is_protected=protected)
    qtbot.addWidget(dialog)
    return dialog


def test_numbers_dialog_defaults_and_file_info(qtbot: QtBot) -> None:
    dialog = numbers_dialog(qtbot)
    assert dialog.file_label.text() == "informe largo.pdf · 34 páginas"
    assert dialog.position_combo.count() == 6
    assert dialog.position() is PageNumberPosition.BOTTOM_CENTER
    assert dialog.number_format() is PageNumberFormat.NUMBER
    assert (dialog.size_spin.value(), dialog.start_spin.value()) == (10, 1)
    assert dialog.scope() is PageNumberScope.ALL and not dialog.range_edit.isEnabled()
    assert [dialog.format_combo.itemText(i) for i in range(4)] == ["1", "1 / 34", "Página 1", "Página 1 de 34"]
    dialog.accept()
    assert dialog.options() == PageNumberOptions()


def test_numbers_dialog_returns_the_chosen_options(qtbot: QtBot) -> None:
    dialog = numbers_dialog(qtbot)
    dialog.position_combo.setCurrentIndex(2)
    dialog.format_combo.setCurrentIndex(3)
    dialog.size_spin.setValue(14)
    dialog.start_spin.setValue(5)
    dialog.skip_radio.setChecked(True)
    dialog.accept()
    assert dialog.options() == PageNumberOptions(
        position=PageNumberPosition.TOP_RIGHT,
        number_format=PageNumberFormat.PAGE_OF_TOTAL,
        start_number=5,
        scope=PageNumberScope.SKIP_FIRST,
        font_size=14,
    )


def test_numbers_dialog_range_validation_is_inline(qtbot: QtBot) -> None:
    dialog = numbers_dialog(qtbot, pages=10)
    dialog.show()
    dialog.custom_radio.setChecked(True)
    assert dialog.range_edit.isEnabled()
    dialog.accept()  # vacío
    assert dialog.options() is None and dialog.range_edit.property("state") == "error"
    assert dialog.error_label.isVisible() and "rango" in dialog.error_label.text()
    dialog.range_edit.setText("3-40")
    assert dialog.range_edit.property("state") == ""  # editar limpia el error
    assert not dialog.error_label.isVisible()
    dialog.accept()
    assert dialog.range_edit.property("state") == "error" and "no existe" in dialog.error_label.text()
    assert dialog.width() == NUMBERS_WIDTH
    dialog.range_edit.setText("2-4")
    dialog.accept()
    assert dialog.options() is not None and dialog.options().range_text == "2-4"  # type: ignore[union-attr]


def test_numbers_dialog_cannot_skip_the_cover_of_a_single_page(qtbot: QtBot) -> None:
    assert not numbers_dialog(qtbot, pages=1).skip_radio.isEnabled()
    assert numbers_dialog(qtbot, pages=2).skip_radio.isEnabled()


def test_numbers_preview_updates_live(qtbot: QtBot) -> None:
    dialog = numbers_dialog(qtbot)
    preview = dialog.preview
    assert preview.text == "1" and preview.position is PageNumberPosition.BOTTOM_CENTER
    x_center, y_bottom = preview.origin()
    dialog.format_combo.setCurrentIndex(3)
    assert preview.text == "Página 1 de 34"
    dialog.skip_radio.setChecked(True)
    assert preview.text == "Página 1 de 33"
    dialog.start_spin.setValue(3)
    assert preview.text == "Página 3 de 35"
    dialog.position_combo.setCurrentIndex(0)
    x_left, y_top = preview.origin()
    assert preview.position is PageNumberPosition.TOP_LEFT
    assert x_left < x_center and y_top < y_bottom
    dialog.position_combo.setCurrentIndex(2)
    assert preview.origin()[0] > x_left  # misma muestra: a la derecha queda más a la derecha
    preview.grab()  # se pinta sin errores


def test_numbers_dialog_protected_banner_only_when_protected(qtbot: QtBot) -> None:
    for protected in (False, True):
        dialog = numbers_dialog(qtbot, protected=protected)
        dialog.show()
        assert dialog.protection_box.objectName() == "protectionBanner"
        assert dialog.protection_box.isVisible() is protected
        assert "sin contraseña" in dialog.protection_label.text()


def test_numbers_dialog_has_a_stable_fixed_width(qtbot: QtBot) -> None:
    dialog = numbers_dialog(qtbot, protected=True)
    dialog.show()
    assert 480 <= dialog.width() == NUMBERS_WIDTH <= 520
    dialog.custom_radio.setChecked(True)
    dialog.accept()
    assert dialog.width() == NUMBERS_WIDTH and dialog.minimumWidth() == dialog.maximumWidth()


# --- WatermarkDialog -------------------------------------------------------------------------------


def watermark_dialog(qtbot: QtBot, pages: int = 12, protected: bool = False) -> WatermarkDialog:
    dialog = WatermarkDialog("contrato.pdf", pages, source_is_protected=protected)
    qtbot.addWidget(dialog)
    return dialog


def test_watermark_dialog_defaults(qtbot: QtBot) -> None:
    dialog = watermark_dialog(qtbot)
    assert dialog.file_label.text() == "contrato.pdf · 12 páginas"
    assert dialog.text_edit.placeholderText() == "Ej: CONFIDENCIAL o BORRADOR"
    assert dialog.watermark_layout() is WatermarkLayout.DIAGONAL
    assert dialog.watermark_size() is WatermarkSize.MEDIUM
    assert dialog.watermark_color() is WatermarkColor.GRAY
    assert dialog.opacity_slider.value() == 25 and dialog.opacity_label.text() == "25 %"
    assert dialog.scope() is WatermarkScope.ALL


def test_watermark_dialog_returns_the_chosen_options(qtbot: QtBot) -> None:
    dialog = watermark_dialog(qtbot)
    dialog.text_edit.setText("  BORRADOR ")
    dialog.layout_combo.setCurrentIndex(2)
    dialog.size_combo.setCurrentIndex(2)
    dialog.color_combo.setCurrentIndex(1)
    dialog.opacity_slider.setValue(40)
    dialog.custom_radio.setChecked(True)
    dialog.range_edit.setText("1-3")
    dialog.accept()
    assert dialog.options() == WatermarkOptions(
        "BORRADOR",
        layout=WatermarkLayout.TILED,
        opacity=40,
        size=WatermarkSize.LARGE,
        color=WatermarkColor.SOFT_RED,
        scope=WatermarkScope.CUSTOM,
        range_text="1-3",
    )


def test_watermark_text_validation_is_inline(qtbot: QtBot) -> None:
    dialog = watermark_dialog(qtbot)
    dialog.show()
    dialog.accept()  # vacío
    assert dialog.options() is None and dialog.text_edit.property("state") == "error"
    assert "Escribe el texto" in dialog.error_label.text()
    dialog.text_edit.setText("BORRADOR")
    assert dialog.text_edit.property("state") == "" and not dialog.error_label.isVisible()
    dialog.text_edit.setText("A" * 81)  # aviso en el acto
    assert dialog.text_edit.property("state") == "error" and "demasiado largo" in dialog.error_label.text()
    dialog.text_edit.setText("€")
    assert "no se pueden dibujar" in dialog.error_label.text()
    dialog.text_edit.setText("OK")
    dialog.custom_radio.setChecked(True)
    dialog.range_edit.setText("50")
    dialog.accept()
    assert dialog.options() is None and dialog.range_edit.property("state") == "error"
    assert dialog.text_edit.property("state") == "" and dialog.width() == WATERMARK_WIDTH


def test_watermark_preview_updates_live(qtbot: QtBot) -> None:
    dialog = watermark_dialog(qtbot)
    preview = dialog.preview
    assert preview.shown_text == "MARCA DE AGUA"  # muestra mientras no hay texto
    dialog.text_edit.setText("BORRADOR")
    assert preview.shown_text == "BORRADOR"
    (stamp,) = preview.stamps()
    assert stamp.angle == 45.0
    dialog.layout_combo.setCurrentIndex(1)
    assert preview.stamps()[0].angle == 0.0
    dialog.layout_combo.setCurrentIndex(2)
    assert len(preview.stamps()) > 3
    dialog.opacity_slider.setValue(60)
    assert preview.opacity == 60 and dialog.opacity_label.text() == "60 %"
    dialog.color_combo.setCurrentIndex(2)
    assert preview.color is WatermarkColor.BLUE
    dialog.size_combo.setCurrentIndex(0)
    assert preview.size_kind is WatermarkSize.SMALL
    preview.grab()


def test_watermark_dialog_protected_banner_and_fixed_width(qtbot: QtBot) -> None:
    for protected in (False, True):
        dialog = watermark_dialog(qtbot, protected=protected)
        dialog.show()
        assert dialog.protection_box.objectName() == "protectionBanner"
        assert dialog.protection_box.isVisible() is protected
        assert 480 <= dialog.width() == WATERMARK_WIDTH <= 520
        assert dialog.minimumWidth() == dialog.maximumWidth()


# --- flujo del controlador -----------------------------------------------------------------------


class _Opener:
    def open_path(self, path: Path) -> None: ...
    def reveal_in_folder(self, path: Path) -> None: ...


class _Dialogs:
    def __init__(self, options: Any, destination: Path | None = Path("C:/out/r.pdf")) -> None:
        self.options = options
        self.destination = destination
        self.suggested: list[Path] = []
        self.asked: list[tuple[Path, int]] = []

    def page_number_options(self, source: Path, total_pages: int) -> Any:
        self.asked.append((source, total_pages))
        return self.options

    watermark_options = page_number_options

    def save_file(self, title: str, suggested: Path, file_filter: str) -> Path | None:
        self.suggested.append(suggested)
        return self.destination

    def __getattr__(self, name: str) -> Any:
        return lambda *args, **kwargs: None


class _Recorder:
    def __init__(self, result: Any) -> None:
        self.result = result
        self.requests: list[Any] = []

    def execute(self, request: Any, progress: Any, token: Any) -> Any:
        self.requests.append(request)
        return self.result


def make_controller(
    qtbot: QtBot, dialogs: _Dialogs, cases: Any, *, protected: bool = False
) -> tuple[MainWindow, OperationController]:
    window = MainWindow(
        validate_pdf=lambda path: PdfInfo(7, protected, False, True),
        shell_opener=_Opener(),  # type: ignore[arg-type]
    )
    qtbot.addWidget(window)
    assert window.open_pdf(DOC)
    runner = QtOperationRunner(OperationRegistry(), MessageCatalog(), parent=window)
    feedback = FeedbackServices(send=None, copy=None, app_version="0", mail_configured=False)  # type: ignore[arg-type]
    return window, OperationController(window, runner, cases, SimpleNamespace(), feedback, dialogs)  # type: ignore[arg-type]


@pytest.mark.parametrize("protected", [False, True])
def test_numbering_flow(qtbot: QtBot, protected: bool) -> None:
    options = PageNumberOptions(scope=PageNumberScope.SKIP_FIRST)
    recorder = _Recorder(PageNumberResult(Path("C:/out/r.pdf"), 6, 7))
    dialogs = _Dialogs(options)
    window, controller = make_controller(
        qtbot, dialogs, SimpleNamespace(add_page_numbers=recorder), protected=protected
    )
    controller.number_pages()
    qtbot.waitUntil(lambda: bool(recorder.requests) and not controller.is_running, timeout=5000)
    request = recorder.requests[0]
    assert isinstance(request, PageNumbersRequest)
    assert (request.source, request.destination, request.options) == (DOC, Path("C:/out/r.pdf"), options)
    assert dialogs.asked == [(DOC, 7)]
    assert dialogs.suggested == [Path("C:/docs/informe_numerado.pdf")]
    panel = window.confirmation_panel
    assert panel is not None and panel.isVisibleTo(window)
    assert panel.summary_label.text() == "Se numeró 6 páginas. Tu PDF original no cambió."
    assert panel.open_file_button.isEnabled() and panel.open_folder_button.isEnabled()
    assert panel.protection_box.isVisibleTo(window) is protected


@pytest.mark.parametrize("protected", [False, True])
def test_watermark_flow(qtbot: QtBot, protected: bool) -> None:
    options = WatermarkOptions("BORRADOR")
    recorder = _Recorder(WatermarkResult(Path("C:/out/r.pdf"), 1, 7))
    dialogs = _Dialogs(options)
    window, controller = make_controller(
        qtbot, dialogs, SimpleNamespace(add_watermark=recorder), protected=protected
    )
    controller.watermark()
    qtbot.waitUntil(lambda: bool(recorder.requests) and not controller.is_running, timeout=5000)
    request = recorder.requests[0]
    assert isinstance(request, WatermarkRequest) and request.options is options
    assert dialogs.suggested == [Path("C:/docs/informe_marca_agua.pdf")]
    panel = window.confirmation_panel
    assert panel is not None
    assert panel.summary_label.text() == "Se agregó la marca de agua en 1 página. Tu PDF original no cambió."
    assert panel.protection_box.isVisibleTo(window) is protected
    if protected:
        assert "no la conserva" in panel.protection_label.text()


def test_cancelling_a_dialog_starts_nothing(qtbot: QtBot) -> None:
    for destination, options in ((Path("C:/x.pdf"), None), (None, WatermarkOptions("X"))):
        recorder = _Recorder(None)
        cases = SimpleNamespace(add_page_numbers=recorder, add_watermark=recorder)
        _window, controller = make_controller(qtbot, _Dialogs(options, destination), cases)
        controller.watermark()
        controller.number_pages()
        assert recorder.requests == [] and not controller.is_running
