"""Diálogo «Imprimir» (2B): subconjunto, páginas por hoja, escala, doble cara y caché de vista previa."""
from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtPrintSupport import QPrinter
from PySide6.QtWidgets import QWidget
from pytestqt.qtbot import QtBot

from domain.printing import (
    PagesPerSheet,
    PrintDuplex,
    PrintPageSubset,
    PrintScale,
)
from ui import strings_es
from ui.printing.print_dialog import PrintDialog, SystemPrinterCatalog
from ui.printing.print_preview import PreviewPage, PrintPreview

from tests.support.printers import fast_printer_info

from .test_print_dialog import FakeCatalog, make_dialog
from .test_print_flow import LANDSCAPE, PORTRAIT


class DuplexPrinter(QPrinter):
    """El motor PDF de Qt ignora el dúplex: este doble lo recuerda para probar la sincronización."""

    def __init__(self) -> None:
        super().__init__(fast_printer_info(), QPrinter.PrinterMode.HighResolution)
        self.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        self.mode = QPrinter.DuplexMode.DuplexNone

    def setDuplex(self, duplex: QPrinter.DuplexMode) -> None:  # noqa: N802 - firma de Qt
        self.mode = duplex

    def duplex(self) -> QPrinter.DuplexMode:
        return self.mode


class DuplexCatalog(FakeCatalog):
    def __init__(self, supported: tuple[PrintDuplex, ...]) -> None:
        super().__init__(["Impresora A", "Impresora B"], "Impresora A")
        self.supported = {"Impresora A": supported, "Impresora B": (PrintDuplex.NONE,)}
        self.printers: list[DuplexPrinter] = []

    def supported_duplex(self, name: str) -> tuple[PrintDuplex, ...]:
        return self.supported[name]

    def create(self, name: str) -> QPrinter:
        printer = DuplexPrinter()
        self.printers.append(printer)
        return printer


def select(combo: object, value: object) -> None:
    from PySide6.QtWidgets import QComboBox

    assert isinstance(combo, QComboBox)
    index = combo.findData(value)
    assert index >= 0
    combo.setCurrentIndex(index)


# -- valores por defecto ---------------------------------------------------------------------


def test_defaults_keep_the_previous_behaviour(qtbot: QtBot, tmp_path: Path) -> None:
    dialog, _ = make_dialog(qtbot, tmp_path, current=3)
    assert dialog.sheets == tuple((p,) for p in range(5))
    assert dialog.preview_position == 2 and dialog.preview_page == 2
    assert dialog.position_label.text() == "Página 3 de 5 (hoja 3 del documento)"
    assert dialog.scale_combo.isEnabled() and dialog.duplex_combo.isEnabled()
    assert dialog.duplex_hint.isHidden()
    request = dialog.request()
    assert request is not None
    settings = request.settings
    assert settings.pages_per_sheet is PagesPerSheet.ONE
    assert settings.scale is PrintScale.FIT
    assert settings.duplex is PrintDuplex.NONE
    assert settings.page_subset is PrintPageSubset.ALL


# -- subconjunto ------------------------------------------------------------------------------


def test_odd_and_even_filter_by_real_page_number(qtbot: QtBot, tmp_path: Path) -> None:
    dialog, _ = make_dialog(qtbot, tmp_path)
    select(dialog.subset_combo, PrintPageSubset.ODD)
    assert dialog.selected_pages == (0, 2, 4)
    assert dialog.pages_status.text() == "Se imprimirán 3 páginas"
    select(dialog.subset_combo, PrintPageSubset.EVEN)
    assert dialog.selected_pages == (1, 3)
    request = dialog.request()
    assert request is not None
    assert request.settings.pages == (1, 3)
    assert request.settings.page_subset is PrintPageSubset.EVEN


def test_subset_applies_to_a_custom_range(qtbot: QtBot, tmp_path: Path) -> None:
    dialog, _ = make_dialog(qtbot, tmp_path)
    dialog.custom_radio.setChecked(True)
    dialog.custom_edit.setText("2-5")
    select(dialog.subset_combo, PrintPageSubset.ODD)
    assert dialog.selected_pages == (2, 4)


def test_empty_subset_disables_printing_and_explains_it(qtbot: QtBot, tmp_path: Path) -> None:
    dialog, _ = make_dialog(qtbot, tmp_path, current=1)
    dialog.current_radio.setChecked(True)
    select(dialog.subset_combo, PrintPageSubset.EVEN)
    assert dialog.selected_pages == () and dialog.sheets == ()
    assert not dialog.print_button.isEnabled()
    assert dialog.request() is None
    assert dialog.pages_status.text() == strings_es.Print.SUBSET_EMPTY_EVEN
    assert dialog.pages_status.property("state") == "hint"
    assert dialog.preview.message == strings_es.Print.PREVIEW_NO_PAGES
    assert dialog.preview.page_rects() == []
    assert dialog.position_label.text() == ""
    select(dialog.subset_combo, PrintPageSubset.ALL)
    assert dialog.print_button.isEnabled() and dialog.preview.message == ""


def test_empty_odd_subset_has_its_own_message(qtbot: QtBot, tmp_path: Path) -> None:
    dialog, _ = make_dialog(qtbot, tmp_path, current=2)
    dialog.current_radio.setChecked(True)
    select(dialog.subset_combo, PrintPageSubset.ODD)
    assert dialog.pages_status.text() == strings_es.Print.SUBSET_EMPTY_ODD


def test_changing_the_subset_keeps_the_viewed_page_when_it_still_belongs(
    qtbot: QtBot, tmp_path: Path
) -> None:
    dialog, _ = make_dialog(qtbot, tmp_path, sizes=[PORTRAIT] * 8, current=5)
    assert dialog.preview_page == 4
    select(dialog.subset_combo, PrintPageSubset.ODD)
    assert dialog.preview_page == 4
    select(dialog.subset_combo, PrintPageSubset.EVEN)
    assert dialog.preview_page == 5  # la página 5 ya no está: sigue la siguiente


# -- varias páginas por hoja -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("per_sheet", "total", "sheets", "first", "last"),
    [
        (PagesPerSheet.TWO, 5, 3, 2, 1),
        (PagesPerSheet.FOUR, 5, 2, 4, 1),
        (PagesPerSheet.SIX, 13, 3, 6, 1),
        (PagesPerSheet.FOUR, 8, 2, 4, 4),
    ],
)
def test_nup_groups_sheets_and_draws_the_expected_pages(
    qtbot: QtBot,
    tmp_path: Path,
    per_sheet: PagesPerSheet,
    total: int,
    sheets: int,
    first: int,
    last: int,
) -> None:
    dialog, _ = make_dialog(qtbot, tmp_path, sizes=[PORTRAIT] * total)
    select(dialog.pages_per_sheet_combo, per_sheet)
    assert len(dialog.sheets) == sheets
    assert [p for sheet in dialog.sheets for p in sheet] == list(range(total))
    assert len(dialog.preview.page_rects()) == first
    assert len(dialog.preview.cell_rects()) == per_sheet.value
    assert dialog.preview_position == 0 and dialog.preview_page == 0
    for _ in range(sheets - 1):
        dialog.next_button.click()
    assert dialog.preview_position == sheets - 1
    assert len(dialog.preview.page_rects()) == last
    assert not dialog.next_button.isEnabled() and dialog.previous_button.isEnabled()
    dialog.previous_button.click()
    assert dialog.preview_position == sheets - 2


def test_nup_summary_and_position_texts(qtbot: QtBot, tmp_path: Path) -> None:
    dialog, _ = make_dialog(qtbot, tmp_path, sizes=[PORTRAIT] * 6)
    select(dialog.pages_per_sheet_combo, PagesPerSheet.TWO)
    assert dialog.pages_status.text() == "Se imprimirán 6 páginas en 3 hojas"
    assert dialog.position_label.text() == "Hoja 1 de 3 (páginas 1–2)"
    dialog.custom_radio.setChecked(True)
    dialog.custom_edit.setText("1, 4, 6")
    dialog.flush_preview()
    assert dialog.pages_status.text() == "Se imprimirán 3 páginas en 2 hojas"
    assert dialog.position_label.text() == "Hoja 1 de 2 (páginas 1, 4)"
    dialog.next_button.click()
    assert dialog.position_label.text() == "Hoja 2 de 2 (página 6)"
    dialog.custom_edit.setText("3")
    assert dialog.pages_status.text() == "Se imprimirá 1 página en 1 hoja"
    select(dialog.pages_per_sheet_combo, PagesPerSheet.ONE)
    assert dialog.pages_status.text() == "Se imprimirá 1 página"


def test_nup_auto_orientation_follows_the_page_shape(qtbot: QtBot, tmp_path: Path) -> None:
    dialog, _ = make_dialog(qtbot, tmp_path, sizes=[PORTRAIT, PORTRAIT, LANDSCAPE, LANDSCAPE])
    select(dialog.pages_per_sheet_combo, PagesPerSheet.TWO)
    sheet = dialog.preview.sheet
    assert sheet is not None and sheet.width > sheet.height  # 2 verticales: hoja horizontal
    dialog.next_button.click()
    sheet = dialog.preview.sheet
    assert sheet is not None and sheet.width < sheet.height  # 2 horizontales: hoja vertical
    select(dialog.orientation_combo, dialog.orientation_combo.itemData(2))  # Horizontal forzada
    sheet = dialog.preview.sheet
    assert sheet is not None and sheet.width > sheet.height


def test_changing_pages_per_sheet_keeps_the_viewed_page_visible(
    qtbot: QtBot, tmp_path: Path
) -> None:
    dialog, _ = make_dialog(qtbot, tmp_path, sizes=[PORTRAIT] * 9, current=7)
    assert dialog.preview_page == 6
    select(dialog.pages_per_sheet_combo, PagesPerSheet.FOUR)
    assert dialog.sheets[dialog.preview_position] == (4, 5, 6, 7)
    select(dialog.pages_per_sheet_combo, PagesPerSheet.ONE)
    assert dialog.preview_page == 4  # vuelve a la primera página de esa hoja


def test_scope_change_places_the_sheet_that_contains_the_current_page(
    qtbot: QtBot, tmp_path: Path
) -> None:
    dialog, _ = make_dialog(qtbot, tmp_path, sizes=[PORTRAIT] * 9, current=6)
    select(dialog.pages_per_sheet_combo, PagesPerSheet.FOUR)
    dialog.next_button.click()
    dialog.next_button.click()
    dialog.custom_radio.setChecked(True)
    dialog.all_radio.setChecked(True)  # reinicia la posición
    assert dialog.sheets[dialog.preview_position] == (4, 5, 6, 7)


# -- escala ------------------------------------------------------------------------------------


def test_scale_is_disabled_with_nup_and_the_choice_is_restored(
    qtbot: QtBot, tmp_path: Path
) -> None:
    dialog, _ = make_dialog(qtbot, tmp_path)
    select(dialog.scale_combo, PrintScale.ACTUAL_SIZE)
    select(dialog.pages_per_sheet_combo, PagesPerSheet.FOUR)
    assert not dialog.scale_combo.isEnabled()
    assert dialog.scale_combo.currentData() is PrintScale.FIT
    assert dialog.scale_combo.currentText() == strings_es.Print.SCALE_FIT
    assert dialog.scale_combo.toolTip() == strings_es.Print.SCALE_NUP_TOOLTIP
    request = dialog.request()
    assert request is not None and request.settings.scale is PrintScale.FIT
    select(dialog.pages_per_sheet_combo, PagesPerSheet.ONE)
    assert dialog.scale_combo.isEnabled()
    assert dialog.scale_combo.currentData() is PrintScale.ACTUAL_SIZE
    assert dialog.scale_combo.toolTip() == strings_es.Print.SCALE_TOOLTIP
    request = dialog.request()
    assert request is not None and request.settings.scale is PrintScale.ACTUAL_SIZE


def test_actual_size_reaches_the_preview_with_the_physical_page_size(
    qtbot: QtBot, tmp_path: Path
) -> None:
    dialog, _ = make_dialog(qtbot, tmp_path, sizes=[(300.0, 400.0)])
    calls: list[tuple[list[PreviewPage], PagesPerSheet, PrintScale]] = []
    original = dialog.preview.show_sheet

    def spy(sheet: object, pages: list[PreviewPage], **kwargs: object) -> None:
        calls.append((list(pages), kwargs["pages_per_sheet"], kwargs["scale"]))  # type: ignore[arg-type]
        original(sheet, pages, **kwargs)  # type: ignore[arg-type]

    dialog.preview.show_sheet = spy  # type: ignore[method-assign]
    select(dialog.scale_combo, PrintScale.ACTUAL_SIZE)
    pages, per_sheet, scale = calls[-1]
    assert scale is PrintScale.ACTUAL_SIZE and per_sheet is PagesPerSheet.ONE
    assert (pages[0].width_pt, pages[0].height_pt) == (300.0, 400.0)
    (rect,) = dialog.preview.page_rects()
    sheet_rect = dialog.preview.sheet_rect()
    assert sheet_rect is not None
    assert rect.width() / sheet_rect.width() == pytest.approx(300 / 595, rel=0.02)
    select(dialog.pages_per_sheet_combo, PagesPerSheet.TWO)
    assert calls[-1][2] is PrintScale.FIT


def test_pending_rotation_swaps_the_physical_size(qtbot: QtBot, tmp_path: Path) -> None:
    dialog, _ = make_dialog(qtbot, tmp_path, sizes=[(300.0, 400.0)], rotations={0: 90})
    select(dialog.scale_combo, PrintScale.ACTUAL_SIZE)
    (rect,) = dialog.preview.page_rects()
    assert rect.width() > rect.height()


# -- doble cara --------------------------------------------------------------------------------


def test_duplex_is_disabled_with_a_hint_when_the_printer_cannot_do_it(
    qtbot: QtBot, tmp_path: Path
) -> None:
    catalog = DuplexCatalog((PrintDuplex.NONE,))
    dialog, _ = make_dialog(qtbot, tmp_path, printers=catalog)
    assert not dialog.duplex_combo.isEnabled()
    assert dialog.duplex_combo.currentData() is PrintDuplex.NONE
    assert not dialog.duplex_hint.isHidden()
    assert dialog.duplex_hint.wordWrap() and dialog.duplex_hint.objectName() == "hintText"
    assert dialog.duplex_hint.text() == strings_es.Print.DUPLEX_UNSUPPORTED
    request = dialog.request()
    assert request is not None and request.settings.duplex is PrintDuplex.NONE


def test_duplex_is_enabled_and_reflected_in_the_request(qtbot: QtBot, tmp_path: Path) -> None:
    catalog = DuplexCatalog(_ALL := (PrintDuplex.NONE, PrintDuplex.LONG_EDGE, PrintDuplex.SHORT_EDGE))
    dialog, _ = make_dialog(qtbot, tmp_path, printers=catalog)
    assert dialog.duplex_combo.isEnabled() and dialog.duplex_hint.isHidden()
    assert [dialog.duplex_combo.itemData(i) for i in range(dialog.duplex_combo.count())] == list(_ALL)
    select(dialog.duplex_combo, PrintDuplex.SHORT_EDGE)
    request = dialog.request()
    assert request is not None and request.settings.duplex is PrintDuplex.SHORT_EDGE


def test_changing_printer_updates_duplex_support_and_falls_back_to_one_side(
    qtbot: QtBot, tmp_path: Path
) -> None:
    catalog = DuplexCatalog((PrintDuplex.NONE, PrintDuplex.LONG_EDGE))
    dialog, _ = make_dialog(qtbot, tmp_path, printers=catalog)
    select(dialog.duplex_combo, PrintDuplex.LONG_EDGE)
    dialog.printer_combo.setCurrentIndex(1)  # solo una cara
    assert not dialog.duplex_combo.isEnabled() and not dialog.duplex_hint.isHidden()
    assert dialog.duplex_combo.currentData() is PrintDuplex.NONE
    dialog.printer_combo.setCurrentIndex(0)
    assert dialog.duplex_combo.isEnabled() and dialog.duplex_hint.isHidden()
    assert dialog.duplex_combo.currentData() is PrintDuplex.NONE  # no se recupera sola


def test_a_catalog_without_duplex_support_query_assumes_full_support(
    qtbot: QtBot, tmp_path: Path
) -> None:
    dialog, _ = make_dialog(qtbot, tmp_path)  # FakeCatalog no define supported_duplex
    assert dialog.duplex_combo.isEnabled() and dialog.duplex_hint.isHidden()
    assert dialog.duplex_combo.count() == 3


def test_a_failing_duplex_query_does_not_break_the_dialog(qtbot: QtBot, tmp_path: Path) -> None:
    class Failing(FakeCatalog):
        def supported_duplex(self, name: str) -> tuple[PrintDuplex, ...]:
            raise RuntimeError("fallo")

    dialog, _ = make_dialog(qtbot, tmp_path, printers=Failing(["A"], "A"))
    assert dialog.duplex_combo.count() == 3 and dialog.request() is not None


def test_system_catalog_always_includes_one_side(qapp: object) -> None:
    modes = SystemPrinterCatalog().supported_duplex("impresora que no existe")
    assert PrintDuplex.NONE in modes
    assert set(modes) <= set(PrintDuplex)


def test_more_options_syncs_the_duplex_mode_from_the_printer(qtbot: QtBot, tmp_path: Path) -> None:
    catalog = DuplexCatalog((PrintDuplex.NONE, PrintDuplex.LONG_EDGE, PrintDuplex.SHORT_EDGE))

    def options(printer: QPrinter, parent: QWidget) -> bool:
        printer.setDuplex(QPrinter.DuplexMode.DuplexLongSide)
        return True

    dialog, _ = make_dialog(qtbot, tmp_path, printers=catalog, options=options)
    dialog.more_button.click()
    assert dialog.duplex_combo.currentData() is PrintDuplex.LONG_EDGE


def test_more_options_without_changes_keeps_the_chosen_duplex(
    qtbot: QtBot, tmp_path: Path
) -> None:
    catalog = DuplexCatalog((PrintDuplex.NONE, PrintDuplex.LONG_EDGE, PrintDuplex.SHORT_EDGE))
    dialog, _ = make_dialog(
        qtbot, tmp_path, printers=catalog, options=lambda printer, parent: True
    )
    select(dialog.duplex_combo, PrintDuplex.SHORT_EDGE)
    dialog.more_button.click()
    assert dialog.duplex_combo.currentData() is PrintDuplex.SHORT_EDGE
    assert catalog.printers[0].mode == QPrinter.DuplexMode.DuplexShortSide  # el controlador la ve


# -- caché de la vista previa -------------------------------------------------------------------


def test_color_and_orientation_do_not_render_again_in_nup(qtbot: QtBot, tmp_path: Path) -> None:
    dialog, engine = make_dialog(qtbot, tmp_path, sizes=[PORTRAIT] * 5)
    select(dialog.pages_per_sheet_combo, PagesPerSheet.FOUR)
    renders = len(engine.render_keys)
    assert renders == 4  # la primera ya estaba en caché de la hoja de 1 página
    dialog.color_combo.setCurrentIndex(1)
    dialog.orientation_combo.setCurrentIndex(2)
    dialog.color_combo.setCurrentIndex(0)
    dialog.printer_combo.setCurrentIndex(0)
    select(dialog.pages_per_sheet_combo, PagesPerSheet.ONE)
    select(dialog.scale_combo, PrintScale.ACTUAL_SIZE)
    select(dialog.scale_combo, PrintScale.FIT)
    assert len(engine.render_keys) == renders


def test_cache_is_bounded_and_released_with_the_document(qtbot: QtBot, tmp_path: Path) -> None:
    dialog, engine = make_dialog(qtbot, tmp_path, sizes=[PORTRAIT] * 40)
    for _ in range(35):
        dialog.next_button.click()
    assert 0 < len(dialog._cache) <= 18
    dialog.close_resources()
    assert len(dialog._cache) == 0
    assert id(engine.opened[0]) in engine.closed_ids


def test_close_event_and_done_release_everything(qtbot: QtBot, tmp_path: Path) -> None:
    dialog, engine = make_dialog(qtbot, tmp_path)
    dialog.show()
    dialog.close()
    assert len(dialog._cache) == 0 and id(engine.opened[0]) in engine.closed_ids
    dialog2, engine2 = make_dialog(qtbot, tmp_path)
    dialog2.accept()
    assert len(dialog2._cache) == 0 and id(engine2.opened[0]) in engine2.closed_ids


# -- diseño compacto ---------------------------------------------------------------------------


def test_compact_window_scrolls_the_options_and_keeps_the_buttons_visible(
    qtbot: QtBot, tmp_path: Path
) -> None:
    dialog, _ = make_dialog(qtbot, tmp_path)
    dialog.resize(760, 520)
    dialog.show()
    qtbot.waitUntil(lambda: dialog.isVisible(), timeout=2000)
    qtbot.wait(30)
    assert (dialog.width(), dialog.height()) == (760, 520)
    scroll = dialog.options_scroll
    assert 315 <= scroll.width() <= 320 and scroll.minimumWidth() == scroll.maximumWidth()
    assert scroll.frameShape().name == "NoFrame"
    assert scroll.horizontalScrollBar().maximum() == 0  # nada se corta a los lados
    content = scroll.widget()
    assert content.width() <= scroll.viewport().width()
    assert dialog.rect().contains(dialog.print_button.geometry())
    assert dialog.rect().contains(dialog.cancel_button.geometry())
    assert dialog.print_button.geometry().top() > scroll.geometry().bottom() - 1
    assert dialog.preview.width() > 280 and dialog.preview.height() > 100
    # Todo control se alcanza: el desplazamiento cubre lo que no cabe.
    bar = scroll.verticalScrollBar()
    bar.setValue(bar.maximum())
    qtbot.wait(10)
    bottom = dialog.duplex_hint if not dialog.duplex_hint.isHidden() else dialog.duplex_combo
    mapped = bottom.mapTo(scroll.viewport(), bottom.rect().bottomLeft())
    assert mapped.y() <= scroll.viewport().height() + 1


def test_preview_widget_type_is_unchanged(qtbot: QtBot, tmp_path: Path) -> None:
    dialog, _ = make_dialog(qtbot, tmp_path)
    assert isinstance(dialog.preview, PrintPreview)
    assert isinstance(dialog, PrintDialog)
