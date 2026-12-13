"""Diálogo «Imprimir»: impresoras, páginas con validación en vivo y vista previa real."""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QPageSize
from PySide6.QtPrintSupport import QPrinter
from PySide6.QtWidgets import QDialog, QWidget
from pytestqt.qtbot import QtBot

from application.messages_es import MessageCatalog
from domain.printing import PREVIEW_DPI, PrintColor, PrintOrientation, zoom_key_for_dpi
from ui import strings_es
from ui.printing.print_dialog import PrintContext, PrintDialog
from ui.printing.print_preview import PrintPreview, SheetGeometry

from tests.support.printers import pdf_printer

from .test_print_flow import LANDSCAPE, PORTRAIT, SpyEngine, make_pdf


class FakeCatalog:
    """Impresoras de mentira: papel A4 o Carta, siempre con salida PDF (sin cola de Windows)."""

    def __init__(self, names: list[str], default: str | None = None) -> None:
        self._names = names
        self._default = default
        self.created: list[str] = []

    def names(self) -> list[str]:
        return list(self._names)

    def default_name(self) -> str | None:
        return self._default

    def create(self, name: str) -> QPrinter:
        self.created.append(name)
        printer = pdf_printer()  # sin arrancar el driver de la impresora predeterminada
        size = QPageSize.PageSizeId.Letter if name.endswith("Carta") else QPageSize.PageSizeId.A4
        printer.setPageSize(QPageSize(size))
        return printer


def make_dialog(
    qtbot: QtBot,
    tmp_path: Path,
    *,
    sizes: list[tuple[float, float]] | None = None,
    printers: FakeCatalog | None = None,
    current: int = 1,
    rotations: Mapping[int, int] | None = None,
    engine: SpyEngine | None = None,
    options: object = None,
) -> tuple[PrintDialog, SpyEngine]:
    spy = engine if engine is not None else SpyEngine()
    pages = sizes if sizes is not None else [PORTRAIT] * 5
    path = make_pdf(tmp_path / "doc.pdf", pages)
    context = PrintContext(
        engine=spy,
        path=path,
        total_pages=len(pages),
        current_page=current,
        rotations=dict(rotations or {}),
        catalog=MessageCatalog(),
    )
    catalog = printers if printers is not None else FakeCatalog(["Impresora A", "Impresora B"], "Impresora B")
    dialog = PrintDialog(context, catalog, options)  # type: ignore[arg-type]
    qtbot.addWidget(dialog)
    return dialog, spy


def center_color(dialog: PrintDialog) -> tuple[int, int, int]:
    image = dialog.preview.image
    assert image is not None
    pixel = image.pixelColor(image.width() // 2, image.height() // 2)
    return pixel.red(), pixel.green(), pixel.blue()


# -- impresoras --------------------------------------------------------------------------------


def test_title_and_two_column_layout(qtbot: QtBot, tmp_path: Path) -> None:
    dialog, _ = make_dialog(qtbot, tmp_path)
    assert dialog.windowTitle() == "Imprimir"
    assert isinstance(dialog.preview, PrintPreview)
    options = dialog.printer_combo.parentWidget()
    assert options is not None
    assert options.minimumWidth() == options.maximumWidth()  # columna de opciones fija
    assert dialog.preview.sizePolicy().horizontalPolicy().name == "Expanding"


def test_the_preview_column_is_the_only_one_that_grows(qtbot: QtBot, tmp_path: Path) -> None:
    dialog, _ = make_dialog(qtbot, tmp_path)
    dialog.show()
    options = dialog.printer_combo.parentWidget()
    assert isinstance(options, QWidget)
    dialog.resize(880, 600)
    qtbot.wait(20)
    small = (options.width(), dialog.preview.width())
    dialog.resize(1200, 800)
    qtbot.wait(20)
    assert options.width() == small[0]
    assert dialog.preview.width() > small[1]


def test_printers_are_listed_and_the_system_default_is_preselected(
    qtbot: QtBot, tmp_path: Path
) -> None:
    catalog = FakeCatalog(["Impresora A", "Impresora B", "Impresora Carta"], "Impresora B")
    dialog, _ = make_dialog(qtbot, tmp_path, printers=catalog)
    items = [dialog.printer_combo.itemText(i) for i in range(dialog.printer_combo.count())]
    assert items == ["Impresora A", "Impresora B", "Impresora Carta"]
    assert dialog.printer_combo.currentText() == "Impresora B"
    assert catalog.created == ["Impresora B"]
    assert dialog.printer is not None
    assert dialog.print_button.isEnabled() and dialog.printer_combo.isEnabled()
    assert dialog.no_printers_label.isHidden()


def test_without_printers_a_clear_notice_is_shown_and_printing_is_disabled(
    qtbot: QtBot, tmp_path: Path
) -> None:
    dialog, _ = make_dialog(qtbot, tmp_path, printers=FakeCatalog([]))
    assert not dialog.no_printers_label.isHidden()
    assert dialog.no_printers_label.text() == strings_es.Print.NO_PRINTERS
    assert not dialog.print_button.isEnabled()
    assert not dialog.more_button.isEnabled()
    assert dialog.request() is None
    assert dialog.preview.message == strings_es.Print.PREVIEW_NO_PRINTER


def test_changing_the_printer_changes_the_paper_in_the_preview(
    qtbot: QtBot, tmp_path: Path
) -> None:
    catalog = FakeCatalog(["Impresora A4", "Impresora Carta"], "Impresora A4")
    dialog, _ = make_dialog(qtbot, tmp_path, printers=catalog)
    sheet = dialog.preview.sheet
    assert sheet is not None and round(sheet.width) == 595
    dialog.printer_combo.setCurrentIndex(1)
    sheet = dialog.preview.sheet
    assert sheet is not None and round(sheet.width) == 612 and round(sheet.height) == 792
    assert catalog.created == ["Impresora A4", "Impresora Carta"]


def test_more_options_syncs_printer_copies_and_color_back(qtbot: QtBot, tmp_path: Path) -> None:
    calls: list[QPrinter] = []

    def options(printer: QPrinter, parent: QWidget) -> bool:
        calls.append(printer)
        printer.setCopyCount(3)
        printer.setColorMode(QPrinter.ColorMode.GrayScale)
        return True

    dialog, _ = make_dialog(qtbot, tmp_path, options=options)
    assert dialog.copies_spin.value() == 1
    dialog.more_button.click()
    assert calls == [dialog.printer]
    assert dialog.copies_spin.value() == 3
    assert dialog.color_combo.currentData() is PrintColor.GRAYSCALE
    assert strings_es.Print.MORE_OPTIONS.tooltip == dialog.more_button.toolTip()
    assert len(dialog.more_button.toolTip()) <= strings_es.RIBBON_TOOLTIP_MAX_CHARS


def test_more_options_cancelled_changes_nothing(qtbot: QtBot, tmp_path: Path) -> None:
    dialog, _ = make_dialog(qtbot, tmp_path, options=lambda printer, parent: False)
    dialog.more_button.click()
    assert dialog.copies_spin.value() == 1
    assert dialog.color_combo.currentData() is PrintColor.COLOR


# -- páginas, copias y validación en vivo --------------------------------------------------------


def test_default_is_all_pages_with_current_page_and_total_in_the_labels(
    qtbot: QtBot, tmp_path: Path
) -> None:
    dialog, _ = make_dialog(qtbot, tmp_path, current=3)
    assert dialog.all_radio.isChecked()
    assert dialog.all_radio.text() == "Todas las páginas (1–5)"
    assert dialog.current_radio.text() == "Página actual (página 3)"
    assert dialog.selected_pages == (0, 1, 2, 3, 4)
    assert dialog.pages_status.text() == "Se imprimirán 5 páginas"
    assert not dialog.custom_edit.isEnabled()


def test_switching_between_all_current_and_custom(qtbot: QtBot, tmp_path: Path) -> None:
    dialog, _ = make_dialog(qtbot, tmp_path, current=3)
    dialog.current_radio.setChecked(True)
    assert dialog.selected_pages == (2,)
    assert dialog.pages_status.text() == "Se imprimirá 1 página"
    dialog.custom_radio.setChecked(True)
    assert dialog.custom_edit.isEnabled()
    assert dialog.selected_pages == ()  # vacío: todavía no escribió nada
    assert not dialog.print_button.isEnabled()
    dialog.custom_edit.setText("1-3, 5")
    assert dialog.selected_pages == (0, 1, 2, 4)
    assert dialog.pages_status.text() == "Se imprimirán 4 páginas"
    assert dialog.print_button.isEnabled()
    dialog.all_radio.setChecked(True)
    assert dialog.selected_pages == (0, 1, 2, 3, 4)
    assert dialog.print_button.isEnabled()


@pytest.mark.parametrize("text", ["9-12", "abc", "3-1", "1-", "0", "2,,"])
def test_invalid_custom_range_disables_printing_and_explains_briefly(
    qtbot: QtBot, tmp_path: Path, text: str
) -> None:
    dialog, _ = make_dialog(qtbot, tmp_path)
    dialog.custom_radio.setChecked(True)
    dialog.custom_edit.setText(text)
    assert dialog.selected_pages == ()
    assert not dialog.print_button.isEnabled()
    assert dialog.pages_status.text() == "Rango no válido. Ejemplo: 1-3, 5 (hay 5 páginas)"
    assert dialog.pages_status.property("state") == "error"
    assert dialog.pages_status.toolTip()  # el detalle humano va en el tooltip
    assert dialog.request() is None
    dialog.custom_edit.setText("2")
    assert dialog.print_button.isEnabled()
    assert dialog.pages_status.property("state") == "ok"


def test_copies_range_is_1_to_99(qtbot: QtBot, tmp_path: Path) -> None:
    dialog, _ = make_dialog(qtbot, tmp_path)
    assert (dialog.copies_spin.minimum(), dialog.copies_spin.maximum()) == (1, 99)
    dialog.copies_spin.setValue(500)
    assert dialog.copies_spin.value() == 99


def test_request_carries_the_selection_and_options(qtbot: QtBot, tmp_path: Path) -> None:
    dialog, _ = make_dialog(qtbot, tmp_path)
    dialog.custom_radio.setChecked(True)
    dialog.custom_edit.setText("1-2, 5")
    dialog.copies_spin.setValue(4)
    dialog.orientation_combo.setCurrentIndex(2)
    dialog.color_combo.setCurrentIndex(1)
    request = dialog.request()
    assert request is not None
    assert request.printer is dialog.printer
    assert request.settings.pages == (0, 1, 4)
    assert request.settings.copies == 4
    assert request.settings.orientation is PrintOrientation.LANDSCAPE
    assert request.settings.color is PrintColor.GRAYSCALE


def test_print_and_cancel_buttons_close_the_dialog_and_release_the_document(
    qtbot: QtBot, tmp_path: Path
) -> None:
    dialog, engine = make_dialog(qtbot, tmp_path)
    assert len(engine.opened) == 1
    dialog.print_button.click()
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert id(engine.opened[0]) in engine.closed_ids
    dialog2, engine2 = make_dialog(qtbot, tmp_path)
    dialog2.cancel_button.click()
    assert dialog2.result() == QDialog.DialogCode.Rejected
    assert id(engine2.opened[0]) in engine2.closed_ids


# -- vista previa ---------------------------------------------------------------------------------


def test_preview_renders_only_the_visible_page_at_light_resolution(
    qtbot: QtBot, tmp_path: Path
) -> None:
    dialog, engine = make_dialog(qtbot, tmp_path, sizes=[PORTRAIT] * 30)
    assert engine.render_keys == [zoom_key_for_dpi(PREVIEW_DPI)]  # 1 sola página, ~120 DPI
    assert 110 <= PREVIEW_DPI <= 130
    dialog.next_button.click()
    assert len(engine.render_keys) == 2


def test_changing_color_orientation_or_printer_does_not_render_again(
    qtbot: QtBot, tmp_path: Path
) -> None:
    dialog, engine = make_dialog(qtbot, tmp_path)
    dialog.color_combo.setCurrentIndex(1)
    dialog.orientation_combo.setCurrentIndex(2)
    dialog.printer_combo.setCurrentIndex(0)
    assert len(engine.render_keys) == 1


def test_preview_starts_on_the_current_page_when_it_is_selected(
    qtbot: QtBot, tmp_path: Path
) -> None:
    dialog, _ = make_dialog(qtbot, tmp_path, current=4)
    assert dialog.preview_page == 3
    assert dialog.position_label.text() == "Página 4 de 5 (hoja 4 del documento)"


def test_navigation_walks_only_through_the_selected_pages(qtbot: QtBot, tmp_path: Path) -> None:
    dialog, _ = make_dialog(qtbot, tmp_path, sizes=[PORTRAIT] * 9)
    dialog.custom_radio.setChecked(True)
    dialog.custom_edit.setText("2, 4-5, 9")
    dialog.flush_preview()
    assert dialog.selected_pages == (1, 3, 4, 8)
    assert dialog.preview_page == 1
    assert dialog.position_label.text() == "Página 1 de 4 (hoja 2 del documento)"
    assert not dialog.previous_button.isEnabled() and dialog.next_button.isEnabled()
    seen = []
    for _ in range(3):
        dialog.next_button.click()
        seen.append(dialog.preview_page)
    assert seen == [3, 4, 8]
    assert dialog.position_label.text() == "Página 4 de 4 (hoja 9 del documento)"
    assert dialog.previous_button.isEnabled() and not dialog.next_button.isEnabled()
    dialog.next_button.click()  # ya es la última: no pasa nada
    assert dialog.preview_page == 8
    dialog.previous_button.click()
    assert dialog.preview_page == 4


def test_typing_a_custom_range_updates_the_preview_after_a_short_debounce(
    qtbot: QtBot, tmp_path: Path
) -> None:
    dialog, engine = make_dialog(qtbot, tmp_path)
    dialog.custom_radio.setChecked(True)
    renders = len(engine.render_keys)
    dialog.custom_edit.setText("3")
    dialog.custom_edit.setText("3-4")
    assert dialog.pages_status.text() == "Se imprimirán 2 páginas"  # validación inmediata
    assert dialog._debounce.isActive()  # pero la vista previa espera
    assert len(engine.render_keys) == renders
    qtbot.waitUntil(lambda: not dialog._debounce.isActive(), timeout=2000)
    assert dialog.preview_page == 2
    assert len(engine.render_keys) == renders + 1


def test_invalid_range_shows_no_pages_in_the_preview(qtbot: QtBot, tmp_path: Path) -> None:
    dialog, _ = make_dialog(qtbot, tmp_path)
    dialog.custom_radio.setChecked(True)
    dialog.custom_edit.setText("99")
    dialog.flush_preview()
    assert dialog.preview.message == strings_es.Print.PREVIEW_NO_PAGES
    assert dialog.preview.image is None
    assert not dialog.previous_button.isEnabled() and not dialog.next_button.isEnabled()


def test_preview_reflects_grayscale_and_color(qtbot: QtBot, tmp_path: Path) -> None:
    dialog, _ = make_dialog(qtbot, tmp_path)
    red, green, blue = center_color(dialog)
    assert red > 200 and green < 60 and blue < 60  # el rectángulo rojo de la página
    dialog.color_combo.setCurrentIndex(1)
    red, green, blue = center_color(dialog)
    assert red == green == blue
    dialog.color_combo.setCurrentIndex(0)
    red, green, blue = center_color(dialog)
    assert red > green


def test_preview_sheet_follows_orientation_for_each_page_shape(
    qtbot: QtBot, tmp_path: Path
) -> None:
    dialog, _ = make_dialog(qtbot, tmp_path, sizes=[PORTRAIT, LANDSCAPE])
    sheet = dialog.preview.sheet
    assert sheet is not None and sheet.width < sheet.height  # automático, página vertical
    dialog.next_button.click()
    sheet = dialog.preview.sheet
    assert sheet is not None and sheet.width > sheet.height  # automático, página horizontal
    dialog.orientation_combo.setCurrentIndex(1)  # Vertical forzada
    sheet = dialog.preview.sheet
    assert sheet is not None and sheet.width < sheet.height
    image = dialog.preview.image
    assert image is not None and image.width() > image.height()  # la página sigue horizontal
    dialog.orientation_combo.setCurrentIndex(2)  # Horizontal forzada
    sheet = dialog.preview.sheet
    assert sheet is not None and sheet.width > sheet.height


def test_preview_shows_pending_rotation_from_the_viewer(qtbot: QtBot, tmp_path: Path) -> None:
    dialog, _ = make_dialog(qtbot, tmp_path, sizes=[PORTRAIT], rotations={0: 90})
    image = dialog.preview.image
    sheet = dialog.preview.sheet
    assert image is not None and image.width() > image.height()
    assert sheet is not None and sheet.width > sheet.height  # automático: hoja horizontal


def test_preview_places_the_page_centered_inside_the_printable_area(
    qtbot: QtBot, tmp_path: Path
) -> None:
    dialog, _ = make_dialog(qtbot, tmp_path, sizes=[LANDSCAPE])
    dialog.orientation_combo.setCurrentIndex(1)  # vertical forzada: sobra papel arriba y abajo
    dialog.resize(900, 640)
    dialog.show()
    qtbot.wait(20)
    sheet_rect = dialog.preview.sheet_rect()
    image_rect = dialog.preview.image_rect()
    assert sheet_rect is not None and image_rect is not None
    assert sheet_rect.contains(image_rect)
    assert abs((image_rect.center().x()) - sheet_rect.center().x()) < 1.5
    assert abs((image_rect.center().y()) - sheet_rect.center().y()) < 1.5
    assert abs(image_rect.width() / image_rect.height() - 842 / 595) < 0.01


def test_preview_widget_geometry_keeps_the_real_paper_proportions(qtbot: QtBot) -> None:
    preview = PrintPreview()
    qtbot.addWidget(preview)
    preview.resize(500, 700)
    preview.show_message("x", SheetGeometry(595, 842, QRectF(0, 0, 595, 842)))
    rect = preview.sheet_rect()
    assert rect is not None
    assert abs(rect.width() / rect.height() - 595 / 842) < 0.01
    assert rect.left() >= 0 and rect.right() <= preview.width()


def test_a_page_that_cannot_be_rendered_does_not_block_printing(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Broken(SpyEngine):
        def render_page(self, doc, page_index, zoom_key):  # type: ignore[no-untyped-def]
            raise RuntimeError("fallo")

    dialog, _ = make_dialog(qtbot, tmp_path, engine=Broken())
    assert dialog.preview.message == strings_es.Print.PREVIEW_FAILED
    assert dialog.print_button.isEnabled()
    assert dialog.request() is not None

