"""«Unir» con páginas elegidas por archivo: botón, tarjetas, reordenamiento y controlador."""
from __future__ import annotations

from collections.abc import Iterator, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QColor, QFontMetrics, QImage
from pytestqt.qtbot import QtBot

from application.messages_es import MessageCatalog
from application.operation_registry import OperationRegistry
from application.ports.pdf_engine import PdfInfo
from application.use_cases.common import OperationResult
from application.use_cases.merge_pdfs import MergeRequest
from domain.config import AppearanceConfig
from domain.errors import (
    EncryptedMergeNotAllowedError,
    NotAPdfError,
    PasswordProtectedError,
)
from domain.theme import resolve_theme_tokens
from ui import strings_es
from ui.main_window import MainWindow
from ui.operation_controller import FeedbackServices, OperationController
from ui.ribbon.tab_merge import MergeTab
from ui.styles.loader import apply_theme
from ui.workers.qt_operation_runner import QtOperationRunner

A = Path("C:/docs/a.pdf")
B = Path("C:/docs/b.pdf")
C = Path("C:/docs/c.pdf")
OUT = Path("C:/out/unido.pdf")
CATALOG = MessageCatalog()


def tab_with(qtbot: QtBot, *paths: Path) -> MergeTab:
    tab = MergeTab()
    qtbot.addWidget(tab)
    tab.add_files(list(paths))
    return tab


def select_rows(tab: MergeTab, *rows: int) -> None:
    tab.list_widget.clearSelection()
    for row in rows:
        tab.list_widget.item(row).setSelected(True)


# -- botón «Páginas» -------------------------------------------------------------------------------------------


def test_the_pages_button_follows_the_selection(qtbot: QtBot) -> None:
    tab = MergeTab()
    qtbot.addWidget(tab)
    button = tab.pages_button
    assert button.text() == strings_es.Ribbon.MERGE_PAGES.label and button.icon_name == "merge_pages"
    assert not button.isEnabled()  # ninguna tarjeta
    assert button.blocked_reason == strings_es.Ribbon.MERGE_PAGES_NEEDS_ONE
    tab.add_files([A, B, C])
    assert not button.isEnabled()  # hay tarjetas pero ninguna elegida
    select_rows(tab, 1)
    assert button.isEnabled() and button.blocked_reason is None
    select_rows(tab, 0, 2)
    assert not button.isEnabled()
    select_rows(tab, 2)
    assert button.isEnabled()
    tab.remove_selected()
    assert not button.isEnabled()


def test_the_tooltip_of_the_button_reflects_the_chosen_pages(qtbot: QtBot) -> None:
    tab = tab_with(qtbot, A, B)
    select_rows(tab, 0)
    assert tab.pages_button.toolTip() == "Elige qué páginas de «a.pdf» se unen (ahora: todas)"
    tab.set_file_pages(0, (0, 1, 2), 9)
    assert tab.pages_button.toolTip() == "Elige qué páginas de «a.pdf» se unen (ahora: Págs. 1-3)"
    select_rows(tab, 1)
    assert tab.pages_button.toolTip() == "Elige qué páginas de «b.pdf» se unen (ahora: todas)"
    tab.set_file_pages(0, None)
    select_rows(tab, 0)
    assert "ahora: todas" in tab.pages_button.toolTip()


def test_the_button_and_the_double_click_ask_for_the_row(qtbot: QtBot) -> None:
    tab = tab_with(qtbot, A, B, C)
    tab.resize(900, 200)
    tab.show()
    asked: list[int] = []
    tab.pages_requested.connect(asked.append)
    select_rows(tab, 1)
    tab.pages_button.click()
    assert asked == [1]
    item = tab.list_widget.item(2)
    tab.list_widget.itemDoubleClicked.emit(item)
    assert asked == [1, 2]


def test_a_disabled_button_does_not_ask(qtbot: QtBot) -> None:
    tab = tab_with(qtbot, A, B)
    asked: list[int] = []
    tab.pages_requested.connect(asked.append)
    tab.pages_button.click()
    select_rows(tab, 0, 1)
    tab.pages_button.click()
    assert asked == []


def test_the_merge_signal_still_carries_only_the_paths(qtbot: QtBot) -> None:
    tab = tab_with(qtbot, A, B)
    tab.set_file_pages(0, (1,), 4)
    sent: list[object] = []
    tab.merge_requested.connect(sent.append)
    tab.merge_button.click()
    assert sent == [[A, B]]


def test_the_merge_tab_keeps_its_narrow_layout(qtbot: QtBot) -> None:
    tab = MergeTab()
    qtbot.addWidget(tab)
    assert tab.minimumSizeHint().width() < 960  # el límite de ventana de la aplicación


# -- tarjetas -------------------------------------------------------------------------------------------------


def test_every_card_starts_with_all_the_pages(qtbot: QtBot) -> None:
    tab = tab_with(qtbot, A, B)
    assert tab.page_selections() == [None, None]
    assert [tab.list_widget.selection_label_at(row) for row in range(2)] == ["Todas", "Todas"]
    assert tab.list_widget.item(0).data(Qt.ItemDataRole.UserRole + 3) in (None, "")


def test_saving_a_partial_selection_updates_the_card_label_and_tooltip(qtbot: QtBot) -> None:
    tab = tab_with(qtbot, A, B)
    widget = tab.list_widget
    tab.set_file_pages(0, (0, 1, 2, 4), 9)
    assert widget.selection_at(0) == (0, 1, 2, 4) and widget.selection_at(1) is None
    assert widget.selection_label_at(0) == "Págs. 1-3,5"
    assert widget.item(0).data(Qt.ItemDataRole.UserRole + 3) == "Págs. 1-3,5"
    assert widget.item(0).toolTip() == f"{A}\nSelección: 4 de 9 págs. (1-3, 5)"
    tab.set_file_pages(1, (1,), 3)
    assert widget.selection_label_at(1) == "Pág. 2"
    assert widget.item(1).toolTip().endswith("Selección: 1 de 3 págs. (2)")


def test_choosing_all_pages_again_clears_the_selection(qtbot: QtBot) -> None:
    tab = tab_with(qtbot, A, B)
    tab.set_file_pages(0, (0,), 5)
    tab.set_file_pages(0, None, 5)
    widget = tab.list_widget
    assert widget.selection_at(0) is None and widget.selection_label_at(0) == "Todas"
    assert widget.item(0).data(Qt.ItemDataRole.UserRole + 3) == ""
    assert widget.item(0).toolTip() == f"{A}\nPáginas: Todas"
    assert tab.page_selections() == [None, None]


def test_an_empty_selection_is_a_programming_error(qtbot: QtBot) -> None:
    tab = tab_with(qtbot, A)
    with pytest.raises(ValueError):
        tab.set_file_pages(0, (), 3)


def test_the_label_works_without_knowing_the_total(qtbot: QtBot) -> None:
    tab = tab_with(qtbot, A)
    tab.set_file_pages(0, (3, 4, 5))
    assert tab.list_widget.selection_label_at(0) == "Págs. 4-6"


def test_the_card_with_a_badge_paints_in_every_theme_and_selection(qtbot: QtBot) -> None:
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    assert isinstance(app, QApplication)
    tab = tab_with(qtbot, A, B)
    tab.resize(900, 200)
    tab.show()
    plain = tab.list_widget.viewport().grab().toImage()
    tab.set_file_pages(0, (0, 1), 6)
    badged = tab.list_widget.viewport().grab().toImage()
    assert not badged.isNull() and badged != plain  # la insignia se dibuja
    try:
        for mode in ("dark", "light"):
            apply_theme(app, tokens=resolve_theme_tokens(AppearanceConfig(theme_mode=mode)))  # type: ignore[arg-type]
            for selected in (False, True):
                if selected:
                    select_rows(tab, 0)
                else:
                    tab.list_widget.clearSelection()
                assert not tab.list_widget.viewport().grab().isNull()
    finally:
        app.setStyleSheet("")


def test_the_list_keeps_its_fixed_height(qtbot: QtBot) -> None:
    from ui.widgets.merge_list_widget import MERGE_LIST_HEIGHT

    tab = tab_with(qtbot, A, B)
    tab.set_file_pages(0, (0,), 3)
    assert tab.list_widget.height() == MERGE_LIST_HEIGHT or tab.list_widget.maximumHeight() == MERGE_LIST_HEIGHT


def card_image(tab: MergeTab, row: int) -> QImage:
    widget = tab.list_widget
    return widget.viewport().grab(widget.visualItemRect(widget.item(row))).toImage()


def has_rgb(image: QImage, color: str, area: QRect) -> bool:
    wanted = QColor(color)
    for x in range(area.left(), area.right() + 1):
        for y in range(area.top(), area.bottom() + 1):
            pixel = image.pixelColor(x, y)
            if pixel.alpha() > 200 and (pixel.red(), pixel.green(), pixel.blue()) == (
                wanted.red(), wanted.green(), wanted.blue()
            ):
                return True
    return False


def test_the_card_is_a_horizontal_sheet_with_room_for_the_pages() -> None:
    from ui.widgets.merge_list_widget import MERGE_CARD, MERGE_LIST_HEIGHT

    assert (MERGE_CARD.width, MERGE_CARD.height) == (176, 84) and not MERGE_CARD.wrapping
    assert MERGE_CARD.icon == QSize(32, 32)
    assert MERGE_LIST_HEIGHT == MERGE_CARD.height + 26  # el alto del Ribbon no cambia


def test_nothing_is_painted_over_the_pdf_icon(qtbot: QtBot) -> None:
    tab = tab_with(qtbot, A, B)
    tab.resize(900, 200)
    tab.show()
    qtbot.waitExposed(tab)
    before = card_image(tab, 0)
    tab.set_file_pages(0, (0, 1, 2, 3, 4, 7), 12)
    after = card_image(tab, 0)
    icon_column = QRect(0, 0, 48, before.height())  # número de orden e icono
    assert before.copy(icon_column) == after.copy(icon_column)  # la etiqueta no pisa el icono
    text_column = QRect(52, 0, before.width() - 52, before.height())
    assert before.copy(text_column) != after.copy(text_column)  # y sí cambia a la derecha


def test_a_partial_selection_is_highlighted_and_all_pages_is_discreet(qtbot: QtBot) -> None:
    from ui.styles.loader import current_tokens

    tab = tab_with(qtbot, A, B)
    tab.resize(900, 200)
    tab.show()
    qtbot.waitExposed(tab)
    tab.set_file_pages(0, (0, 1), 6)
    tokens = current_tokens()
    partial, whole = card_image(tab, 0), card_image(tab, 1)
    lower = QRect(52, partial.height() // 2, partial.width() - 60, partial.height() // 2 - 8)
    assert has_rgb(partial, tokens.accent_soft, lower)  # píldora de acento con las páginas
    assert not has_rgb(whole, tokens.accent_soft, lower)  # «Todas» va sin píldora


def test_the_drag_preview_uses_the_whole_horizontal_card(qtbot: QtBot) -> None:
    from ui.widgets.reorderable_file_list import drag_layout

    tab = tab_with(qtbot, A, B, C)
    tab.resize(900, 200)
    tab.show()
    widget = tab.list_widget
    card = widget.visualItemRect(widget.item(0))
    assert card.size() == QSize(176, 84)
    single = widget.build_drag_pixmap([0])
    assert single.deviceIndependentSize().toSize() == card.size()
    several = widget.build_drag_pixmap([0, 2])
    layout = drag_layout(card.size(), 2)
    assert several.deviceIndependentSize().toSize() == layout.canvas
    assert layout.card.size() == card.size()  # la ficha frontal no se encoge


@pytest.fixture
def styled(qapp: object) -> Iterator[None]:
    """La hoja de estilos real de la aplicación: la píldora se mide con la fuente que se ve."""
    from PySide6.QtWidgets import QApplication

    from ui.styles.loader import apply_stylesheet

    app = QApplication.instance()
    assert isinstance(app, QApplication) and apply_stylesheet(app)
    yield
    app.setStyleSheet("")


def test_a_short_range_that_fits_stays_as_a_range_in_the_pill(qtbot: QtBot, styled: None) -> None:
    tab = tab_with(qtbot, A, B)
    widget = tab.list_widget
    tab.set_file_pages(0, (0, 2), 9)
    assert widget.pill_text_at(0) == "Págs. 1,3"
    tab.set_file_pages(1, (1,), 3)
    assert widget.pill_text_at(1) == "Pág. 2"
    tab.set_file_pages(1, tuple(range(10)), 40)
    assert widget.pill_text_at(1) == "Págs. 1-10"
    assert widget.pill_text_at(0) != "" and all("…" not in widget.pill_text_at(r) for r in range(2))


def test_a_long_range_becomes_a_compact_summary_without_ellipsis(qtbot: QtBot, styled: None) -> None:
    from ui.widgets.merge_list_widget import PILL_TEXT_WIDTH

    tab = tab_with(qtbot, A)
    widget = tab.list_widget
    widget.ensurePolished()
    pages = (*range(0, 5), *range(55, 60), *range(115, 165))  # 1-5, 56-60, 116-165
    tab.set_file_pages(0, pages, 200)
    label = widget.selection_label_at(0)
    assert label == "Págs. 1-5,56-60,116-165"
    assert QFontMetrics(widget.font()).horizontalAdvance(label) > PILL_TEXT_WIDTH  # no cabe
    assert widget.pill_text_at(0) == "60 de 200"
    assert "…" not in widget.pill_text_at(0) and "..." not in widget.pill_text_at(0)
    assert widget.item(0).toolTip() == f"{A}\nSelección: 60 de 200 págs. (1-5, 56-60, 116-165)"


def test_the_compact_summary_without_a_known_total(qtbot: QtBot, styled: None) -> None:
    from ui.widgets.merge_list_widget import compact_pages_text, fit_pill_text

    tab = tab_with(qtbot, A)
    widget = tab.list_widget
    widget.ensurePolished()
    pages = (*range(0, 5), *range(55, 60), *range(115, 165))
    tab.set_file_pages(0, pages)  # sin total conocido
    assert widget.pill_text_at(0) == "60 págs."
    assert widget.item(0).toolTip() == f"{A}\nSelección: 60 págs. (1-5, 56-60, 116-165)"
    assert compact_pages_text(1, None) == "1 pág."
    assert compact_pages_text(3, None) == "3 págs."
    assert compact_pages_text(1, 9) == "1 de 9"
    metrics = QFontMetrics(widget.font())
    assert fit_pill_text("Págs. 1,3", 2, 9, metrics, 500) == "Págs. 1,3"
    tiny = fit_pill_text("Págs. 1-5,56-60,116-165", 60, 200, metrics, 12)  # caso extremo
    assert metrics.horizontalAdvance(tiny) <= 12  # solo aquí se recorta como respaldo


def test_the_tooltip_never_repeats_pages_pages(qtbot: QtBot) -> None:
    tab = tab_with(qtbot, A, B, C)
    tab.set_file_pages(0, (0, 1, 2), 9)
    tab.set_file_pages(1, (4,), 7)
    for row in range(3):
        tip = tab.list_widget.item(row).toolTip()
        assert "Páginas: Págs." not in tip and "Páginas: Pág." not in tip
        assert tip.startswith(str(tab.files()[row]))
    assert tab.list_widget.item(2).toolTip().endswith("Páginas: Todas")


def test_the_painted_pill_shows_the_summary_for_a_long_range(qtbot: QtBot, styled: None) -> None:
    """Pintado real: la ficha con el rango largo pinta el resumen, no el rango cortado."""
    from ui.widgets import merge_list_widget as module

    painted: list[str] = []
    real = module.fit_pill_text

    def spy(label: str, count: int, total: int | None, metrics: QFontMetrics, available: int) -> str:
        text = real(label, count, total, metrics, available)
        painted.append(text)
        return text

    module.fit_pill_text = spy  # type: ignore[assignment]
    try:
        tab = tab_with(qtbot, A)
        tab.resize(900, 200)
        tab.show()
        qtbot.waitExposed(tab)
        tab.set_file_pages(0, (*range(0, 5), *range(55, 60), *range(115, 165)), 200)
        tab.list_widget.viewport().grab()
    finally:
        module.fit_pill_text = real  # type: ignore[assignment]
    assert painted and painted[-1] == "60 de 200"


# -- reordenar --------------------------------------------------------------------------------------------------


def test_the_selection_travels_with_its_card_when_reordering(qtbot: QtBot) -> None:
    tab = tab_with(qtbot, A, B, C)
    widget = tab.list_widget
    tab.set_file_pages(0, (0, 1), 5)
    tab.set_file_pages(2, (4,), 7)
    widget.move_to(0, 2)  # a.pdf pasa al final
    assert tab.files() == [B, C, A]
    assert tab.page_selections() == [None, (4,), (0, 1)]
    widget.move_rows([2], 0)  # y vuelve al principio
    assert tab.files() == [A, B, C]
    assert tab.page_selections() == [(0, 1), None, (4,)]
    assert widget.item(0).toolTip().endswith("Selección: 2 de 5 págs. (1-2)")


def test_moving_a_block_keeps_every_selection(qtbot: QtBot) -> None:
    tab = tab_with(qtbot, A, B, C)
    tab.set_file_pages(0, (0,), 3)
    tab.set_file_pages(1, (1,), 3)
    tab.list_widget.move_rows([0, 1], 3)
    assert tab.files() == [C, A, B]
    assert tab.page_selections() == [None, (0,), (1,)]


def test_the_same_pdf_twice_keeps_independent_selections(qtbot: QtBot) -> None:
    tab = tab_with(qtbot, A, B, A)
    tab.set_file_pages(0, (0, 1), 6)
    tab.set_file_pages(2, (3,), 6)
    assert tab.files() == [A, B, A]
    assert tab.page_selections() == [(0, 1), None, (3,)]
    tab.list_widget.move_to(2, 0)
    assert tab.files() == [A, A, B]
    assert tab.page_selections() == [(3,), (0, 1), None]


def test_new_cards_start_with_all_the_pages_after_reordering(qtbot: QtBot) -> None:
    tab = tab_with(qtbot, A, B)
    tab.set_file_pages(0, (0,), 3)
    tab.list_widget.move_to(0, 1)
    tab.add_files([C])
    assert tab.page_selections() == [None, (0,), None]


# -- controlador --------------------------------------------------------------------------------------------------


class _Dialogs:
    def __init__(self, answer: tuple[bool, tuple[int, ...] | None] = (False, None)) -> None:
        self.answer = answer
        self.page_calls: list[tuple[Path, int, tuple[int, ...] | None]] = []
        self.messages: list[str] = []
        self.infos: list[str] = []
        self.saved: list[Path] = []

    def merge_file_pages(
        self, source: Path, total_pages: int, current_pages: tuple[int, ...] | None = None
    ) -> tuple[bool, tuple[int, ...] | None]:
        self.page_calls.append((source, total_pages, current_pages))
        return self.answer

    def save_file(self, title: str, suggested: Path, file_filter: str) -> Path | None:
        self.saved.append(suggested)
        return OUT

    def message(self, text: str) -> None:
        self.messages.append(text)

    def info(self, text: str) -> None:
        self.infos.append(text)


class _Validator:
    """Valida por nombre: ``Cifrado`` pide contraseña, ``restringido`` solo restringe permisos."""

    def __init__(self) -> None:
        self.calls: list[Path] = []

    def execute(self, path: Path) -> PdfInfo:
        self.calls.append(path)
        if path.name == "pide_clave.pdf":
            raise PasswordProtectedError(path.name)
        if path.name == "abierto_en_sesion.pdf":
            return PdfInfo(5, True, False, True, True)
        if path.name == "restringido.pdf":
            return PdfInfo(5, False, False, True, uses_encryption=True)
        if path.name == "roto.pdf":
            raise NotAPdfError(path.name)
        return PdfInfo(9, False, False, True)


class _Merger:
    def __init__(self) -> None:
        self.requests: list[MergeRequest] = []

    def execute(self, request: MergeRequest, progress: object, token: object) -> OperationResult:
        self.requests.append(request)
        return OperationResult((request.destination,), (3,))


def make(qtbot: QtBot, dialogs: _Dialogs, *paths: Path) -> tuple[MainWindow, OperationController, _Merger, _Validator]:
    window = MainWindow()
    qtbot.addWidget(window)
    window.merge_tab.add_files(list(paths))
    runner = QtOperationRunner(OperationRegistry(), MessageCatalog(), parent=window)
    merger, validator = _Merger(), _Validator()
    cases = SimpleNamespace(merge=merger, validate_input=validator)
    feedback = FeedbackServices(send=None, copy=None, app_version="0", mail_configured=False)  # type: ignore[arg-type]
    files = SimpleNamespace(list_names=lambda folder: frozenset())
    controller = OperationController(window, runner, cases, files, feedback, dialogs)  # type: ignore[arg-type]
    return window, controller, merger, validator


def settle(qtbot: QtBot, controller: OperationController, merger: _Merger) -> MergeRequest:
    qtbot.waitUntil(lambda: bool(merger.requests) and not controller.is_running, timeout=5000)
    return merger.requests[-1]


def test_choosing_pages_of_a_valid_pdf_updates_the_card(qtbot: QtBot) -> None:
    dialogs = _Dialogs((True, (1, 2)))
    window, controller, _merger, validator = make(qtbot, dialogs, A, B)
    controller.choose_merge_pages(0)
    assert validator.calls == [A]
    assert dialogs.page_calls == [(A, 9, None)]  # nombre, total de páginas y selección actual
    assert window.merge_tab.page_selections() == [(1, 2), None]
    assert window.merge_tab.list_widget.selection_label_at(0) == "Págs. 2-3"
    controller.choose_merge_pages(0)  # la segunda vez parte de lo ya elegido
    assert dialogs.page_calls[-1] == (A, 9, (1, 2))


def test_choosing_all_pages_clears_the_selection(qtbot: QtBot) -> None:
    dialogs = _Dialogs((True, (1,)))
    window, controller, _merger, _validator = make(qtbot, dialogs, A, B)
    controller.choose_merge_pages(1)
    assert window.merge_tab.page_selections() == [None, (1,)]
    dialogs.answer = (True, None)
    controller.choose_merge_pages(1)
    assert window.merge_tab.page_selections() == [None, None]


def test_cancelling_the_page_dialog_changes_nothing(qtbot: QtBot) -> None:
    dialogs = _Dialogs((False, None))
    window, controller, _merger, _validator = make(qtbot, dialogs, A, B)
    window.merge_tab.set_file_pages(0, (4,), 9)
    controller.choose_merge_pages(0)
    assert window.merge_tab.page_selections() == [(4,), None] and dialogs.messages == []


@pytest.mark.parametrize("name", ["pide_clave.pdf", "abierto_en_sesion.pdf", "restringido.pdf"])
def test_an_encrypted_pdf_never_opens_the_page_dialog(qtbot: QtBot, name: str) -> None:
    locked = Path("C:/docs") / name
    dialogs = _Dialogs((True, (0,)))
    window, controller, _merger, _validator = make(qtbot, dialogs, A, locked)
    controller.choose_merge_pages(1)
    assert dialogs.page_calls == []
    assert dialogs.messages == [CATALOG.message_for(EncryptedMergeNotAllowedError(name))]
    assert "Quitar contraseña" in dialogs.messages[0] and name in dialogs.messages[0]
    assert window.merge_tab.page_selections() == [None, None]


def test_another_problem_shows_its_own_message(qtbot: QtBot) -> None:
    dialogs = _Dialogs((True, (0,)))
    _window, controller, _merger, _validator = make(qtbot, dialogs, A, Path("C:/docs/roto.pdf"))
    controller.choose_merge_pages(1)
    assert dialogs.page_calls == [] and dialogs.messages == [CATALOG.message_for(NotAPdfError("roto.pdf"))]


@pytest.mark.parametrize("row", [-1, 2, 99])
def test_a_row_outside_the_list_is_ignored(qtbot: QtBot, row: int) -> None:
    dialogs = _Dialogs()
    _window, controller, _merger, validator = make(qtbot, dialogs, A, B)
    controller.choose_merge_pages(row)
    assert validator.calls == [] and dialogs.page_calls == [] and dialogs.messages == []


def test_merge_sends_no_selections_when_every_card_has_all_pages(qtbot: QtBot) -> None:
    dialogs = _Dialogs()
    window, controller, merger, _validator = make(qtbot, dialogs, A, B)
    controller.merge(window.merge_tab.files())
    request = settle(qtbot, controller, merger)
    assert request.page_selections is None and request.sources == [A, B]
    assert request.destination == OUT


def test_merge_sends_the_whole_list_when_at_least_one_card_has_a_range(qtbot: QtBot) -> None:
    dialogs = _Dialogs()
    window, controller, merger, _validator = make(qtbot, dialogs, A, B, A)
    window.merge_tab.set_file_pages(0, (0, 1), 9)
    window.merge_tab.set_file_pages(2, (3,), 9)
    controller.merge(window.merge_tab.files())
    request = settle(qtbot, controller, merger)
    assert request.sources == [A, B, A]
    assert request.page_selections == [(0, 1), None, (3,)]  # el mismo PDF dos veces, sin colisión


def test_merge_follows_the_reordered_cards(qtbot: QtBot) -> None:
    dialogs = _Dialogs()
    window, controller, merger, _validator = make(qtbot, dialogs, A, B)
    window.merge_tab.set_file_pages(0, (2,), 9)
    window.merge_tab.list_widget.move_to(0, 1)
    controller.merge(window.merge_tab.files())
    request = settle(qtbot, controller, merger)
    assert request.sources == [B, A] and request.page_selections == [None, (2,)]


def test_merge_called_directly_without_a_matching_queue_sends_no_selections(qtbot: QtBot) -> None:
    dialogs = _Dialogs()
    window, controller, merger, _validator = make(qtbot, dialogs, A, B)
    window.merge_tab.set_file_pages(0, (0,), 9)  # hay un rango, pero la lista no coincide
    controller.merge([B, C])
    request = settle(qtbot, controller, merger)
    assert request.sources == [B, C] and request.page_selections is None


def test_merge_with_an_empty_tab_does_not_fail(qtbot: QtBot) -> None:
    dialogs = _Dialogs()
    _window, controller, merger, _validator = make(qtbot, dialogs)
    controller.merge([A, B])
    assert settle(qtbot, controller, merger).page_selections is None


def test_a_retry_keeps_the_selections(qtbot: QtBot) -> None:
    from domain.ocr_selection import OperationKind
    from ui.operation_controller import _Pending

    request = MergeRequest(sources=[A, B], destination=OUT, page_selections=[(0,), None])
    pending = _Pending(OperationKind.MERGE, request, lambda r, p, t: None)
    again = pending.changed(overwrite=True)
    assert again.request.page_selections == [(0,), None] and again.request.overwrite is True


def test_the_window_binds_the_button_to_the_controller(qtbot: QtBot) -> None:
    dialogs = _Dialogs((True, (2,)))
    window, controller, _merger, _validator = make(qtbot, dialogs, A, B)
    window.bind_operations(controller)  # type: ignore[arg-type]
    select_rows(window.merge_tab, 1)
    window.merge_tab.pages_button.click()
    assert dialogs.page_calls == [(B, 9, None)]
    assert window.merge_tab.page_selections() == [None, (2,)]


def test_binding_partial_doubles_does_not_break(qtbot: QtBot) -> None:
    window = MainWindow()
    qtbot.addWidget(window)

    class Partial:
        def __getattr__(self, name: str) -> Any:
            if name == "choose_merge_pages":
                raise AttributeError(name)
            return lambda *a, **k: None

    window.bind_operations(Partial())  # type: ignore[arg-type]  # no resuelve el método hasta pulsar

