"""Fase 8: cinta alineada, número legible en la vista previa, «Comprimir» más ligero y
«Buscar actualizaciones» en «Acerca de» (sin ninguna conexión de red)."""
from __future__ import annotations

from collections.abc import Iterator

import pytest
from PySide6.QtWidgets import QApplication, QLabel, QWidget
from pytestqt.qtbot import QtBot

from domain.project_links import RELEASES_URL, REPOSITORY_URL, is_allowed_github_url
from folio_app import __version__
from ui import strings_es
from ui.dialogs.about_dialog import AboutDialog
from ui.dialogs.compress_options_dialog import CompressOptionsDialog
from ui.dialogs.page_numbers_dialog import PageNumbersDialog
from ui.main_window import MIN_WINDOW_WIDTH
from ui.ribbon.tool_button import RibbonToolButton
from ui.styles.loader import apply_stylesheet
from ui.widgets import stamp_preview
from ui.widgets.stamp_preview import PageNumberPreview, number_visual_size

from tests.unit.ui.test_about_dialog import make

MIB = 1024 * 1024


@pytest.fixture
def styled() -> Iterator[None]:
    app = QApplication.instance()
    assert isinstance(app, QApplication) and apply_stylesheet(app)
    try:
        yield
    finally:
        app.setStyleSheet("")


# -- Cinta: misma línea vertical en las cinco pestañas ---------------------------------------


@pytest.mark.parametrize("index", range(5))
def test_every_tab_centers_its_buttons_on_the_same_vertical_axis(
    qtbot: QtBot, styled: None, index: int
) -> None:
    window = make(qtbot)
    window.resize(window.minimumSize())
    assert window.width() == MIN_WINDOW_WIDTH
    window.ribbon.setCurrentIndex(index)
    qtbot.wait(20)
    page = window.ribbon.widget(index)
    assert page is not None
    buttons = [
        b for b in page.findChildren(RibbonToolButton) if b.objectName() == "ribbonButton" and b.isVisible()
    ]
    assert buttons
    for button in buttons:
        top = button.mapTo(page, button.rect().topLeft()).y()
        bottom = button.mapTo(page, button.rect().bottomLeft()).y()
        assert abs((top + bottom) / 2 - page.height() / 2) <= 2, button.text()
        assert top >= 0 and bottom < page.height()  # sin desbordes
        assert button.mapTo(page, button.rect().topRight()).x() <= page.width()


def test_all_tabs_share_the_same_ribbon_height(qtbot: QtBot, styled: None) -> None:
    window = make(qtbot)
    window.resize(window.minimumSize())
    heights = set()
    for index in range(window.ribbon.count()):
        window.ribbon.setCurrentIndex(index)
        qtbot.wait(20)
        page = window.ribbon.widget(index)
        assert page is not None
        heights.add(page.height())
    assert len(heights) == 1


# -- Numerar páginas: número legible en miniatura ---------------------------------------------


def test_visual_number_has_a_readable_floor_and_grows_from_8_to_24() -> None:
    assert number_visual_size(10) * stamp_preview._SCALE >= 11  # al menos ~11 px en pantalla
    sizes = [number_visual_size(pt) for pt in range(8, 25)]
    assert sizes == sorted(set(sizes))  # estrictamente creciente
    assert sizes[-1] / sizes[0] >= 1.6


def test_the_real_default_size_stays_10_pt(qtbot: QtBot) -> None:
    dialog = PageNumbersDialog("a.pdf", 5)
    qtbot.addWidget(dialog)
    assert dialog.size_spin.value() == 10
    assert dialog._current_options().font_size == 10
    assert dialog.preview.font_size == 10


def _dark_pixels(preview: PageNumberPreview) -> int:
    """Píxeles de tinta oscura dentro de la hoja (sin borde ni franja sin pintar)."""
    image = preview.grab().toImage()
    return sum(
        1
        for y in range(7, image.height() - 12)
        for x in range(7, image.width() - 14)
        if image.pixelColor(x, y).lightness() < 160
    )


def test_preview_number_is_dark_and_bigger_with_a_bigger_size(qtbot: QtBot) -> None:
    preview = PageNumberPreview()
    qtbot.addWidget(preview)
    preview.set_options(preview.position, "1", 10)
    at_default = _dark_pixels(preview)
    assert at_default >= 15  # se distingue de inmediato (tinta casi negra sobre hoja blanca)
    preview.set_options(preview.position, "1", 8)
    smallest = _dark_pixels(preview)
    preview.set_options(preview.position, "1", 24)
    largest = _dark_pixels(preview)
    assert smallest < at_default < largest


# -- Comprimir PDF: textos livianos -------------------------------------------------------------


def _words(text: str) -> int:
    return len(text.split())


def test_compress_dialog_has_no_intro_and_short_descriptions(qtbot: QtBot) -> None:
    dialog = CompressOptionsDialog("informe.pdf", 7, int(12.4 * MIB))
    qtbot.addWidget(dialog)
    texts = [label.text() for label in dialog.findChildren(QLabel)]
    assert not hasattr(dialog, "intro_label")
    assert not any("Reduce el peso" in t or "Elige cuánto" in t for t in texts)
    assert dialog.file_label.text() == "informe.pdf · 7 páginas · 12,4 MB"
    assert len(dialog.descriptions) == 4
    for description in dialog.descriptions.values():
        assert 4 <= _words(description.text()) <= 7, description.text()
    assert dialog.note_label.text() == "Conserva texto e índice · tu PDF original no cambia."


def test_custom_warning_is_one_clear_line_and_the_layout_is_kept(qtbot: QtBot, styled: None) -> None:
    dialog = CompressOptionsDialog("informe.pdf", 7, int(12.4 * MIB))
    qtbot.addWidget(dialog)
    dialog.custom_radio.setChecked(True)
    dialog.show()
    qtbot.wait(20)
    warning = dialog.warning_label
    assert warning.text() == "La compresión forzada puede volver borrosas fotos y escaneos."
    assert warning.height() <= warning.fontMetrics().lineSpacing() * 1.5  # una sola línea
    assert dialog.width() == 520 and dialog.minimumSize() == dialog.maximumSize()
    assert dialog.slider.isVisibleTo(dialog)
    assert dialog.protection_box.isHidden()


def test_protected_source_keeps_the_amber_band(qtbot: QtBot) -> None:
    dialog = CompressOptionsDialog("informe.pdf", 7, MIB, source_is_protected=True)
    qtbot.addWidget(dialog)
    dialog.show()
    assert dialog.protection_box.isVisible()


# -- Acerca de: «Buscar actualizaciones» sin red -----------------------------------------------


def test_releases_url_is_the_repository_releases_page_and_is_allowed() -> None:
    assert RELEASES_URL == "https://github.com/ArielSebas/FolioPDF/releases"
    assert RELEASES_URL.startswith(REPOSITORY_URL) and is_allowed_github_url(RELEASES_URL)


def test_about_shows_the_installed_version_and_the_updates_button(qtbot: QtBot) -> None:
    assert __version__ == "0.3.0"
    dialog = AboutDialog(__version__, lambda url: True)
    qtbot.addWidget(dialog)
    text = "\n".join(label.text() for label in dialog.findChildren(QLabel))
    assert "Versión 0.3.0" in text
    button = dialog.updates_button
    assert button.text() == "Buscar actualizaciones"
    assert 0 < len(button.toolTip()) <= strings_es.RIBBON_TOOLTIP_MAX_CHARS
    assert button.parent() is dialog
    assert not button.isDefault() and dialog.close_button.isDefault()


def test_updates_button_opens_the_releases_page_without_extra_windows(qtbot: QtBot) -> None:
    opened: list[str] = []
    dialog = AboutDialog(__version__, lambda url: opened.append(url) or True)
    qtbot.addWidget(dialog)
    dialog.show()
    before = {id(w) for w in QApplication.topLevelWidgets() if w.isVisible()}
    dialog.updates_button.click()
    after = {id(w) for w in QApplication.topLevelWidgets() if w.isVisible()}
    assert opened == [RELEASES_URL]
    assert after == before
    assert dialog.status_label.text() == ""


def test_updates_button_shows_the_address_when_the_browser_cannot_open(qtbot: QtBot) -> None:
    dialog = AboutDialog(__version__, lambda url: False)
    qtbot.addWidget(dialog)
    dialog.updates_button.click()
    assert RELEASES_URL in dialog.status_label.text()


def test_about_dialog_has_no_orphan_top_level_children(qtbot: QtBot) -> None:
    dialog = AboutDialog(__version__, lambda url: True)
    qtbot.addWidget(dialog)
    for child in dialog.findChildren(QWidget):
        assert child.parent() is not None and not child.isWindow(), child
