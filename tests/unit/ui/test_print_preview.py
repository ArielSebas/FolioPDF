"""Vista previa de impresión: 1 página ajustada, 100 % recortado al área imprimible y N-up."""
from __future__ import annotations

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage
from pytestqt.qtbot import QtBot

from domain.printing import PagesPerSheet, PrintScale
from ui.printing.print_preview import PreviewPage, PrintPreview, SheetGeometry

SHEET = SheetGeometry(595.0, 842.0, QRectF(40, 40, 515, 762))
RED = QColor(220, 0, 0)


def image(width: int, height: int) -> QImage:
    picture = QImage(width, height, QImage.Format.Format_RGB32)
    picture.fill(RED)
    return picture


def make_preview(qtbot: QtBot) -> PrintPreview:
    preview = PrintPreview()
    qtbot.addWidget(preview)
    preview.resize(420, 560)
    preview.show()
    return preview


def contains(outer: QRectF, inner: QRectF) -> bool:
    return outer.adjusted(-0.01, -0.01, 0.01, 0.01).contains(inner)


def overlap(a: QRectF, b: QRectF) -> bool:
    inter = a.intersected(b)
    return inter.width() > 0.01 and inter.height() > 0.01


def test_show_page_keeps_working_as_one_page_fit(qtbot: QtBot) -> None:
    preview = make_preview(qtbot)
    picture = image(200, 300)
    preview.show_page(SHEET, picture)
    assert preview.image is picture
    printable = preview.printable_rect()
    assert printable is not None
    rects = preview.page_rects()
    assert len(rects) == 1 and preview.image_rect() == rects[0]
    assert contains(printable, rects[0])
    assert rects[0].width() / rects[0].height() == pytest.approx(200 / 300)
    touches = abs(rects[0].width() - printable.width()) < 0.5 or abs(rects[0].height() - printable.height()) < 0.5
    assert touches  # ajustada: ocupa todo el ancho o todo el alto
    assert preview.cell_rects() == []


def test_message_clears_the_pages(qtbot: QtBot) -> None:
    preview = make_preview(qtbot)
    preview.show_page(SHEET, image(10, 10))
    preview.show_message("Sin impresora", SHEET)
    assert preview.image is None and preview.page_rects() == []


def test_actual_size_does_not_enlarge_a_small_page(qtbot: QtBot) -> None:
    preview = make_preview(qtbot)
    page = PreviewPage(image(100, 150), 200.0, 300.0)
    preview.show_sheet(SHEET, [page], scale=PrintScale.ACTUAL_SIZE)
    sheet_rect, printable = preview.sheet_rect(), preview.printable_rect()
    assert sheet_rect is not None and printable is not None
    (rect,) = preview.page_rects()
    px_per_pt = sheet_rect.width() / SHEET.width
    assert rect.width() == pytest.approx(200 * px_per_pt)
    assert rect.height() == pytest.approx(300 * px_per_pt)
    assert rect.center().x() == pytest.approx(printable.center().x())
    assert rect.center().y() == pytest.approx(printable.center().y())
    fit_preview = make_preview(qtbot)
    fit_preview.show_sheet(SHEET, [page], scale=PrintScale.FIT)
    assert fit_preview.page_rects()[0].width() > rect.width()  # ajustar sí la agranda


def test_actual_size_of_a_large_page_is_clipped_to_the_printable_area(qtbot: QtBot) -> None:
    preview = make_preview(qtbot)
    preview.show_sheet(
        SHEET, [PreviewPage(image(300, 400), 1000.0, 1300.0)], scale=PrintScale.ACTUAL_SIZE
    )
    sheet_rect, printable = preview.sheet_rect(), preview.printable_rect()
    assert sheet_rect is not None and printable is not None
    (rect,) = preview.page_rects()
    assert rect.width() > printable.width() and rect.x() < printable.x()  # sobresale
    grabbed = preview.grab().toImage()
    inside = grabbed.pixelColor(int(printable.center().x()), int(printable.center().y()))
    assert inside.red() > 200 and inside.green() < 60
    margin_x = int(sheet_rect.x() + 4)  # entre el borde de la hoja y el área imprimible
    margin = grabbed.pixelColor(margin_x, int(printable.center().y()))
    assert (margin.red(), margin.green(), margin.blue()) == (255, 255, 255)  # recortado


@pytest.mark.parametrize(
    ("per_sheet", "count", "grid"),
    [
        (PagesPerSheet.TWO, 2, (2, 1)),
        (PagesPerSheet.FOUR, 4, (2, 2)),
        (PagesPerSheet.SIX, 6, (2, 3)),
    ],
)
def test_nup_cells_are_ordered_and_do_not_overlap(
    qtbot: QtBot, per_sheet: PagesPerSheet, count: int, grid: tuple[int, int]
) -> None:
    preview = make_preview(qtbot)
    pages = [PreviewPage(image(100, 140), 595.0, 842.0) for _ in range(count)]
    preview.show_sheet(SHEET, pages, pages_per_sheet=per_sheet, scale=PrintScale.ACTUAL_SIZE)
    printable = preview.printable_rect()
    assert printable is not None
    cells, rects = preview.cell_rects(), preview.page_rects()
    expected_cols, expected_rows = (2, 1) if per_sheet is PagesPerSheet.TWO else grid
    if per_sheet is PagesPerSheet.TWO:  # hoja vertical: una sobre otra
        expected_cols, expected_rows = 1, 2
    assert len(cells) == count and len(rects) == count
    assert len({round(c.x()) for c in cells}) == expected_cols
    assert len({round(c.y()) for c in cells}) == expected_rows
    keys = [(round(c.y()), round(c.x())) for c in cells]
    assert keys == sorted(keys)
    for index, cell in enumerate(cells):
        assert contains(printable, cell) and contains(cell, rects[index])
        assert not any(overlap(cell, other) for other in cells[index + 1 :])
        assert not any(overlap(rects[index], other) for other in rects[index + 1 :])
    assert rects[0].width() < 595 * (preview.sheet_rect() or QRectF()).width() / 595  # reducida


def test_landscape_sheet_uses_the_wide_grid(qtbot: QtBot) -> None:
    preview = make_preview(qtbot)
    landscape = SheetGeometry(842.0, 595.0, QRectF(30, 30, 782, 535))
    pages = [PreviewPage(image(100, 140), 595.0, 842.0) for _ in range(6)]
    preview.show_sheet(landscape, pages, pages_per_sheet=PagesPerSheet.SIX)
    cells = preview.cell_rects()
    assert len({round(c.x()) for c in cells}) == 3 and len({round(c.y()) for c in cells}) == 2


def test_fewer_pages_than_cells_leave_the_last_cells_empty(qtbot: QtBot) -> None:
    preview = make_preview(qtbot)
    pages = [PreviewPage(image(100, 140), 595.0, 842.0) for _ in range(3)]
    preview.show_sheet(SHEET, pages, pages_per_sheet=PagesPerSheet.FOUR)
    assert len(preview.cell_rects()) == 4 and len(preview.page_rects()) == 3
