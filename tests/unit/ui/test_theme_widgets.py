"""Widgets pintados a mano: usan los tokens del tema activo y respetan los colores reales del PDF."""
from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QImage
from PySide6.QtWidgets import QApplication, QLabel, QWidget
from pytestqt.qtbot import QtBot

from domain.config import AppearanceConfig
from domain.theme import ThemeTokens, default_light_tokens, resolve_theme_tokens
from tests.unit.ui.test_final_ux_polish import _toc_panel
from tests.unit.ui.test_search_and_toc import TIMEOUT_MS, _ready
from ui.printing.print_preview import PrintPreview, SheetGeometry
from ui.styles.loader import apply_light_theme, apply_theme, current_tokens
from ui.viewer.panel_splitter import PanelSplitter, PanelSplitterHandle
from ui.viewer.side_panels import EdgeTab, PagesHeader, show_pages_icon
from ui.viewer.thumbnail_panel import ThumbnailPanel
from ui.widgets.merge_list_widget import MergeListWidget
from ui.widgets.page_picker_widget import PagePickerWidget
from ui.widgets.scanned_pages_picker import ScannedPagesPicker
from ui.widgets.stamp_preview import PageNumberPreview

LIGHT = default_light_tokens()
DARK = resolve_theme_tokens(AppearanceConfig(theme_mode="dark"))
BOTH = [pytest.param(LIGHT, id="claro"), pytest.param(DARK, id="oscuro")]


@pytest.fixture
def app(qapp: QApplication) -> Iterator[QApplication]:
    yield qapp
    qapp.setStyleSheet("")
    apply_light_theme(qapp)


def use(app: QApplication, tokens: ThemeTokens) -> None:
    assert apply_theme(app, tokens=tokens)
    app.processEvents()


def pixel(widget: QWidget, x: int, y: int) -> str:
    return widget.grab().toImage().pixelColor(x, y).name()


def icon_pixel(icon: QIcon, x: int = 3, y: int = 3) -> str:
    return icon.pixmap(QSize(16, 16)).toImage().pixelColor(x, y).name()


# -- índice ------------------------------------------------------------------------------------


@pytest.mark.parametrize("tokens", BOTH)
def test_toc_separator_follows_the_theme(qtbot: QtBot, app: QApplication, tokens: ThemeTokens) -> None:
    use(app, tokens)
    panel = _toc_panel(qtbot)
    image = panel.tree.viewport().grab().toImage()
    item = panel.tree.topLevelItem(0)
    assert item is not None
    rect = panel.tree.visualItemRect(item)
    assert image.pixelColor(rect.left() + 30, rect.bottom()) == QColor(tokens.border_subtle)


# -- divisor y paneles laterales -------------------------------------------------------------------


@pytest.mark.parametrize("tokens", BOTH)
def test_splitter_grip_uses_theme_colors(qtbot: QtBot, app: QApplication, tokens: ThemeTokens) -> None:
    use(app, tokens)
    splitter = PanelSplitter(100)
    splitter.addWidget(QLabel("a"))
    splitter.addWidget(QLabel("b"))
    qtbot.addWidget(splitter)
    splitter.resize(400, 200)
    splitter.show()
    splitter.setSizes([100, 300])
    handle = splitter.handle(1)
    assert isinstance(handle, PanelSplitterHandle) and handle.grip_visible()
    center = handle.grip_rect().center()
    image = handle.grab().toImage()
    assert image.pixelColor(round(center.x()), round(center.y())) == QColor(tokens.border_strong)
    handle._hovered = True
    handle.update()
    assert handle.grab().toImage().pixelColor(round(center.x()), round(center.y())) == QColor(tokens.accent)


@pytest.mark.parametrize("tokens", BOTH)
def test_collapsed_splitter_background_follows_the_theme(
    qtbot: QtBot, app: QApplication, tokens: ThemeTokens
) -> None:
    use(app, tokens)
    splitter = PanelSplitter(100)
    splitter.addWidget(QLabel("a"))
    splitter.addWidget(QLabel("b"))
    qtbot.addWidget(splitter)
    splitter.resize(400, 200)
    splitter.show()
    splitter.setSizes([0, 400])
    handle = splitter.handle(1)
    assert not handle.grip_visible()  # type: ignore[attr-defined]
    assert handle.grab().toImage().pixelColor(2, 50) == QColor(tokens.surface_alt)


@pytest.mark.parametrize("tokens", BOTH)
def test_edge_tab_badge_follows_the_theme(qtbot: QtBot, app: QApplication, tokens: ThemeTokens) -> None:
    use(app, tokens)
    tab = EdgeTab(False, "mostrar", "edgeTabLeft", show_pages_icon(), badge_factory=show_pages_icon)
    qtbot.addWidget(tab)
    tab.resize(32, 200)
    tab.show()
    rect = tab.badge_rect()
    inside = tab.grab().toImage().pixelColor(round(rect.left()) + 3, round(rect.center().y()))
    assert inside == QColor(tokens.surface)


def test_header_and_edge_icons_regenerate_when_the_theme_changes(qtbot: QtBot, app: QApplication) -> None:
    header = PagesHeader()
    tab = EdgeTab(False, "mostrar", "edgeTabLeft", show_pages_icon(), badge_factory=show_pages_icon)
    for widget in (header, tab):
        qtbot.addWidget(widget)
        widget.show()
    before_header = header.hide_button.icon().pixmap(QSize(16, 16)).toImage()
    before_tab = tab.icon().pixmap(QSize(8, 14)).toImage()
    before_badge = tab.badge_icon.pixmap(QSize(16, 16)).toImage()
    use(app, DARK)
    assert header.hide_button.icon().pixmap(QSize(16, 16)).toImage() != before_header
    assert tab.icon().pixmap(QSize(8, 14)).toImage() != before_tab
    assert tab.badge_icon.pixmap(QSize(16, 16)).toImage() != before_badge


# -- tarjetas -------------------------------------------------------------------------------------


@pytest.mark.parametrize("tokens", BOTH)
def test_file_cards_use_the_surface_and_border_tokens(
    qtbot: QtBot, app: QApplication, tokens: ThemeTokens
) -> None:
    use(app, tokens)
    widget = MergeListWidget()
    qtbot.addWidget(widget)
    widget.add_paths([Path("a.pdf"), Path("b.pdf")])
    widget.resize(500, widget.height())
    widget.show()
    rect = widget.visualItemRect(widget.item(0)).adjusted(4, 4, -4, -4)
    image = widget.viewport().grab().toImage()
    assert image.pixelColor(rect.left() + 6, rect.bottom() - 25) == QColor(tokens.surface)
    outside = image.pixelColor(rect.left() - 3, rect.top() + rect.height() // 2)
    assert outside != QColor(tokens.surface)  # fuera de la tarjeta se ve el fondo de la lista


def test_file_card_icons_follow_the_theme_after_it_changes(qtbot: QtBot, app: QApplication) -> None:
    widget = MergeListWidget()
    qtbot.addWidget(widget)
    widget.add_paths([Path("a.pdf")])
    widget.show()
    before = widget.item(0).icon().pixmap(QSize(32, 32)).toImage()
    use(app, DARK)
    assert widget.item(0).icon().pixmap(QSize(32, 32)).toImage() != before


# -- placeholders de miniaturas ------------------------------------------------------------------------


@pytest.mark.parametrize("tokens", BOTH)
def test_thumbnail_placeholder_and_scanned_picker_follow_the_theme(
    qtbot: QtBot, app: QApplication, tokens: ThemeTokens
) -> None:
    use(app, tokens)
    assert icon_pixel(ThumbnailPanel._placeholder_icon(), 10, 10) == QColor(tokens.surface_alt).name()
    picker = ScannedPagesPicker(None, None, [0, 1])
    qtbot.addWidget(picker)
    assert icon_pixel(picker.list.item(0).icon(), 10, 10) == QColor(tokens.surface_alt).name()


def test_placeholders_regenerate_in_open_widgets(qtbot: QtBot, app: QApplication) -> None:
    picker = ScannedPagesPicker(None, None, [0, 1])
    pages = PagePickerWidget(3)
    for widget in (picker, pages):
        qtbot.addWidget(widget)
        widget.show()
    picker.list.item(1).setCheckState(Qt.CheckState.Unchecked)  # queda como imagen
    light_bg = picker.list.item(1).background().color()
    assert light_bg == QColor(LIGHT.warn_bg)
    use(app, DARK)
    surface_alt = QColor(DARK.surface_alt).name()
    assert icon_pixel(picker.list.item(0).icon(), 10, 10) == surface_alt
    assert picker.list.item(1).background().color() == QColor(DARK.warn_bg)
    assert picker.list.item(0).background().color().alpha() == 0  # las marcadas siguen sin fondo
    assert icon_pixel(pages.grid.item(0).icon(), 10, 10) == surface_alt


# -- visor ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("tokens", BOTH)
def test_viewer_background_follows_the_theme_but_the_sheet_stays_white(
    qtbot: QtBot, app: QApplication, tmp_path: Path, tokens: ThemeTokens
) -> None:
    use(app, tokens)
    window = _ready(qtbot, tmp_path, texts=["uno", "dos"])
    viewer = window.viewer
    assert viewer is not None
    qtbot.waitUntil(lambda: viewer.has_document() and bool(viewer._images), timeout=TIMEOUT_MS)
    image: QImage = viewer.viewport().grab().toImage()
    assert image.pixelColor(2, 2) == QColor(tokens.viewer_bg)
    x = image.width() // 2
    assert image.pixelColor(x, 16) == QColor("#FFFFFF")  # hoja siempre blanca, también en oscuro


@pytest.mark.parametrize("tokens", BOTH)
def test_viewer_placeholder_page_is_white_with_readable_text(
    qtbot: QtBot, app: QApplication, tmp_path: Path, tokens: ThemeTokens
) -> None:
    use(app, tokens)
    window = _ready(qtbot, tmp_path, texts=["uno"])
    viewer = window.viewer
    assert viewer is not None
    viewer._images.clear()  # página aún sin renderizar: se dibuja el marcador sobre blanco
    image = viewer.viewport().grab().toImage()
    assert image.pixelColor(image.width() // 2, 16) == QColor("#FFFFFF")


# -- vista previa de impresión -----------------------------------------------------------------------


@pytest.mark.parametrize("tokens", BOTH)
def test_print_preview_background_follows_the_theme_but_paper_stays_white(
    qtbot: QtBot, app: QApplication, tokens: ThemeTokens
) -> None:
    use(app, tokens)
    preview = PrintPreview()
    qtbot.addWidget(preview)
    preview.resize(500, 700)
    preview.show()
    preview.show_page(
        SheetGeometry(595, 842, QRectF(0, 0, 595, 842)), _solid(QColor("#336699"), 100, 140)
    )
    image = preview.grab().toImage()
    assert image.pixelColor(2, 2) == QColor(tokens.viewer_bg)
    sheet = preview.sheet_rect()
    target = preview.image_rect()
    assert sheet is not None and target is not None
    assert image.pixelColor(round(sheet.left()) + 2, round(sheet.top()) + 2) == QColor("#FFFFFF")
    assert image.pixelColor(round(target.center().x()), round(target.center().y())) == QColor("#336699")


def _solid(color: QColor, width: int, height: int) -> QImage:
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(color)
    return image


# -- vista previa del sello: colores reales del PDF -----------------------------------------------------


@pytest.mark.parametrize("tokens", BOTH)
def test_stamp_preview_sheet_is_white_in_every_theme(
    qtbot: QtBot, app: QApplication, tokens: ThemeTokens
) -> None:
    use(app, tokens)
    preview = PageNumberPreview()
    qtbot.addWidget(preview)
    preview.show()
    image = preview.grab().toImage()
    colors = {image.pixelColor(x, y).name() for x in range(image.width()) for y in range(image.height())}
    assert "#ffffff" in colors  # la hoja de la vista previa no cambia con el tema


def test_current_tokens_default_for_isolated_widgets() -> None:
    assert current_tokens() == LIGHT
