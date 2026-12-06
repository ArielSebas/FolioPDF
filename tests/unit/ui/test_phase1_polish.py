"""Detalles de la Fase 1: altura del diálogo de Word y flechas del QSpinBox."""
from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QSpinBox, QWidget
from pytestqt.qtbot import QtBot

from domain.images import ImageFormat
from ui import strings_es
from ui.dialogs.image_export_dialog import ImageExportDialog
from ui.dialogs.word_options_dialog import WordOptionsDialog
from ui.styles.loader import STYLESHEET_PATH, apply_stylesheet, read_stylesheet

# -- diálogo de Word ----------------------------------------------------------------------
def _heights(widgets: list[QWidget]) -> list[int]:
    return [widget.height() for widget in widgets]


def _stretch_widgets(dialog: WordOptionsDialog) -> list[QWidget]:
    """Todo lo que NO es la cuadrícula del selector: debe quedar compacto al estirar."""
    widgets: list[QWidget] = [
        dialog.range_edit,
        dialog.error_label,
        dialog.advanced_toggle,
        dialog.buttons,
        dialog.page_picker.all_button,
        dialog.page_picker.clear_button,
    ]
    if dialog.picker is not None:
        widgets.append(dialog.picker)
    return widgets


def test_word_dialog_only_the_page_grid_absorbs_extra_height(qtbot: QtBot) -> None:
    dialog = WordOptionsDialog(10, [1, 2, 3])
    qtbot.addWidget(dialog)
    dialog.show()
    QApplication.processEvents()
    before = _heights(_stretch_widgets(dialog))
    grid_before = dialog.page_picker.grid.height()
    dialog.resize(dialog.width(), dialog.height() + 120)
    QApplication.processEvents()
    assert _heights(_stretch_widgets(dialog)) == before  # nada se separa ni se estira
    assert dialog.page_picker.grid.height() >= grid_before + 100
    dialog.resize(dialog.width(), dialog.height() - 60)
    QApplication.processEvents()
    assert _heights(_stretch_widgets(dialog)) == before  # al encoger, igual
    assert dialog.page_picker.grid.height() < grid_before + 100


def test_word_dialog_switching_options_does_not_leave_gaps(qtbot: QtBot) -> None:
    dialog = WordOptionsDialog(10, [1, 2, 3])
    qtbot.addWidget(dialog)
    dialog.show()
    assert dialog.ocr_radio is not None and dialog.keep_radio is not None
    assert dialog.picker is not None
    QApplication.processEvents()
    grid_before = dialog.page_picker.grid.height()
    total = dialog.height()
    dialog.keep_radio.setChecked(True)
    QApplication.processEvents()
    assert not dialog.picker.isVisible()
    assert dialog.height() == total  # la ventana no se redimensiona sola
    assert dialog.page_picker.grid.height() > grid_before  # el hueco lo toma la cuadrícula
    dialog.ocr_radio.setChecked(True)
    QApplication.processEvents()
    assert dialog.picker.isVisible()
    assert dialog.page_picker.grid.height() == grid_before


def test_word_dialog_without_scanned_pages_keeps_controls_grouped(qtbot: QtBot) -> None:
    dialog = WordOptionsDialog(5)
    qtbot.addWidget(dialog)
    dialog.show()
    QApplication.processEvents()
    before = _heights(_stretch_widgets(dialog))
    dialog.advanced_toggle.setChecked(True)
    dialog.advanced_toggle.setChecked(False)
    dialog.resize(dialog.width(), dialog.height() + 200)
    QApplication.processEvents()
    assert _heights(_stretch_widgets(dialog)) == before
    layout = dialog.layout()
    assert layout is not None
    stretches = [layout.itemAt(i).widget() for i in range(layout.count()) if layout.stretch(i)]  # type: ignore[attr-defined]
    assert stretches == [dialog.page_picker]  # única zona elástica


def test_image_export_dialog_only_the_page_grid_stretches(qtbot: QtBot) -> None:
    dialog = ImageExportDialog(12)
    qtbot.addWidget(dialog)
    dialog.show()
    QApplication.processEvents()
    controls: list[QWidget] = [
        dialog.format_combo,
        dialog.quality_combo,
        dialog.jpg_quality_spin,
        dialog.range_edit,
        dialog.buttons,
        dialog.page_picker.all_button,
    ]
    before = _heights(controls)
    grid_before = dialog.page_picker.grid.height()
    dialog.resize(dialog.width() + 80, dialog.height() + 150)
    QApplication.processEvents()
    assert _heights(controls) == before
    assert dialog.page_picker.grid.height() >= grid_before + 120

# -- QSpinBox -----------------------------------------------------------------------------


def test_stylesheet_defines_spinbox_buttons_and_arrow_images(qtbot: QtBot) -> None:
    raw = STYLESHEET_PATH.read_text(encoding="utf-8")
    for selector in (
        "QSpinBox::up-button",
        "QSpinBox::down-button",
        "QSpinBox::up-arrow",
        "QSpinBox::down-arrow",
    ):
        assert selector in raw
    sheet = read_stylesheet()
    assert "@RESOURCES@" not in sheet  # el cargador rellena la ruta
    images = [line for line in sheet.splitlines() if "image: url(" in line and "spin_" in line]
    assert len(images) == 6  # 4 del cuadro numérico + 2 de la lista desplegable
    for line in images:
        path = Path(line.split('url("')[1].split('")')[0])
        assert path.is_file(), path
        assert Path(str(path).replace(".png", "@2x.png")).is_file()


def test_jpg_spinbox_is_a_global_style_with_visible_arrows(qtbot: QtBot) -> None:
    app = QApplication.instance()
    assert isinstance(app, QApplication)
    assert apply_stylesheet(app)
    try:
        dialog = ImageExportDialog(5)
        qtbot.addWidget(dialog)
        dialog.format_combo.setCurrentIndex(dialog.format_combo.findData(ImageFormat.JPG))
        dialog.show()
        spin = dialog.jpg_quality_spin
        assert isinstance(spin, QSpinBox) and spin.isEnabled()
        assert spin.suffix() == " %" and spin.value() == 85
        assert spin.toolTip() == strings_es.ImageExportDialog.JPG_QUALITY_TOOLTIP
        image: QImage = spin.grab().toImage()
        right = image.width() - 22
        dark = sum(
            1
            for x in range(right, image.width() - 2)
            for y in range(2, image.height() - 2)
            if image.pixelColor(x, y).lightness() < 120
        )
        assert dark >= 10  # las dos flechas se dibujan (antes quedaban vacías)
        spin.setValue(50)
        spin.stepUp()
        assert spin.value() == 51
    finally:
        app.setStyleSheet("")


@pytest.mark.parametrize("name", ["spin_up", "spin_down", "spin_up_disabled", "spin_down_disabled"])
def test_spinbox_arrows_travel_in_the_bundle(name: str) -> None:
    import sys

    root = Path(__file__).resolve().parents[3]
    sys.path.insert(0, str(root / "packaging"))
    try:
        import bundle_files
    finally:
        sys.path.remove(str(root / "packaging"))
    destinations = {dest.as_posix() for _src, dest in bundle_files.resource_files(root)}
    assert f"ui/resources/{name}.png" in destinations
    assert f"ui/resources/{name}@2x.png" in destinations
