"""Iconos del Ribbon que siguen el tema: colores, icono ``appearance`` y refresco automático."""
from __future__ import annotations

from collections.abc import Iterator

import pytest
from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QIcon, QImage
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from domain.config import AppearanceConfig
from domain.theme import default_light_tokens, resolve_theme_tokens
from ui import strings_es
from ui.ribbon.icons import ICON_NAMES, LOGICAL_SIZE, make_icon
from ui.ribbon.tool_button import RibbonToolButton
from ui.styles.loader import apply_light_theme, apply_theme

LIGHT = default_light_tokens()
DARK = resolve_theme_tokens(AppearanceConfig(theme_mode="dark"))
VIOLET = resolve_theme_tokens(
    AppearanceConfig(theme_mode="light", accent_mode="preset", accent_preset="violet")
)
CUSTOM = resolve_theme_tokens(
    AppearanceConfig(theme_mode="light", accent_mode="custom", accent_custom="#7C2D12")
)


def image(icon: QIcon, mode: QIcon.Mode = QIcon.Mode.Normal) -> QImage:
    return icon.pixmap(QSize(LOGICAL_SIZE, LOGICAL_SIZE), mode).toImage()


def has_color(img: QImage, hex_color: str, *, tolerance: int = 6) -> bool:
    """Hay píxeles bastante opacos del color indicado (los trazos suavizados no llegan a alfa 255)."""
    wanted = QColor(hex_color)
    for x in range(img.width()):
        for y in range(img.height()):
            pixel = img.pixelColor(x, y)
            if pixel.alpha() >= 120 and all(
                abs(a - b) <= tolerance
                for a, b in ((pixel.red(), wanted.red()), (pixel.green(), wanted.green()), (pixel.blue(), wanted.blue()))
            ):
                return True
    return False


@pytest.fixture
def app(qapp: QApplication) -> Iterator[QApplication]:
    yield qapp
    qapp.setStyleSheet("")
    apply_light_theme(qapp)


def test_every_icon_renders_in_every_theme() -> None:
    for tokens in (LIGHT, DARK, VIOLET, CUSTOM):
        for name in ICON_NAMES:
            icon = make_icon(name, tokens)
            assert not icon.isNull() and not image(icon).isNull()
            assert not image(icon, QIcon.Mode.Disabled).isNull()


def test_appearance_icon_exists_and_is_drawn() -> None:
    assert "appearance" in ICON_NAMES
    img = image(make_icon("appearance", LIGHT))
    assert any(img.pixelColor(x, y).alpha() > 0 for x in range(img.width()) for y in range(img.height()))
    assert has_color(img, LIGHT.accent)


@pytest.mark.parametrize("tokens", [LIGHT, DARK], ids=["claro", "oscuro"])
def test_markdown_icon_exists_and_follows_the_theme(tokens: object) -> None:
    assert "markdown" in ICON_NAMES
    icon = make_icon("markdown", tokens)  # type: ignore[arg-type]
    img = image(icon)
    assert any(img.pixelColor(x, y).alpha() > 0 for x in range(img.width()) for y in range(img.height()))
    assert has_color(img, tokens.accent)  # type: ignore[attr-defined]
    assert has_color(img, tokens.text_secondary)  # type: ignore[attr-defined]
    assert has_color(image(icon, QIcon.Mode.Disabled), tokens.text_disabled)  # type: ignore[attr-defined]


def test_markdown_icon_is_a_different_drawing_from_word() -> None:
    assert image(make_icon("markdown", LIGHT)) != image(make_icon("word", LIGHT))
    assert image(make_icon("markdown", LIGHT)) != image(make_icon("markdown", VIOLET))


@pytest.mark.parametrize("tokens", [LIGHT, DARK], ids=["claro", "oscuro"])
def test_markdown_icon_exists_and_follows_the_theme(tokens: object) -> None:
    assert "markdown" in ICON_NAMES
    icon = make_icon("markdown", tokens)  # type: ignore[arg-type]
    img = image(icon)
    assert any(img.pixelColor(x, y).alpha() > 0 for x in range(img.width()) for y in range(img.height()))
    assert has_color(img, tokens.accent)  # type: ignore[attr-defined]
    assert has_color(img, tokens.text_secondary)  # type: ignore[attr-defined]
    assert has_color(image(icon, QIcon.Mode.Disabled), tokens.text_disabled)  # type: ignore[attr-defined]


def test_markdown_icon_is_a_different_drawing_from_word() -> None:
    assert image(make_icon("markdown", LIGHT)) != image(make_icon("word", LIGHT))
    assert image(make_icon("markdown", LIGHT)) != image(make_icon("markdown", VIOLET))


def test_unknown_icon_is_an_error() -> None:
    with pytest.raises(KeyError):
        make_icon("no_existe")


def test_icon_colors_change_between_light_and_dark() -> None:
    light, dark = image(make_icon("merge", LIGHT)), image(make_icon("merge", DARK))
    assert light != dark
    assert has_color(light, LIGHT.text_secondary) and has_color(dark, DARK.text_secondary)
    assert has_color(light, LIGHT.accent) and has_color(dark, DARK.accent)
    assert not has_color(light, DARK.accent) and not has_color(dark, LIGHT.accent)


def test_custom_accent_is_used() -> None:
    assert has_color(image(make_icon("add", CUSTOM)), CUSTOM.accent)
    assert has_color(image(make_icon("add", VIOLET)), VIOLET.accent)
    assert VIOLET.accent != CUSTOM.accent


def test_disabled_state_uses_the_disabled_text_color() -> None:
    for tokens in (LIGHT, DARK):
        img = image(make_icon("remove", tokens), QIcon.Mode.Disabled)
        assert has_color(img, tokens.text_disabled) and not has_color(img, tokens.accent)


def test_default_icon_uses_the_active_theme(app: QApplication) -> None:
    assert image(make_icon("add")) == image(make_icon("add", LIGHT))
    apply_theme(app, tokens=DARK)
    assert image(make_icon("add")) == image(make_icon("add", DARK))


def test_pdf_icon_sheet_follows_the_surface_but_the_label_stays_red() -> None:
    for tokens in (LIGHT, DARK):
        img = image(make_icon("pdf_document", tokens))
        assert has_color(img, tokens.surface)  # hoja del color de superficie del tema
        assert has_color(img, "#DC2626")  # etiqueta roja en cualquier tema
    disabled = image(make_icon("pdf_document", DARK), QIcon.Mode.Disabled)
    assert not has_color(disabled, "#DC2626") and has_color(disabled, DARK.text_disabled)


def test_ribbon_button_keeps_its_icon_name_and_has_one_label_line(qtbot: QtBot) -> None:
    button = RibbonToolButton(strings_es.Ribbon.RECENT, "recent")
    qtbot.addWidget(button)
    assert button.icon_name == "recent" and not button.icon().isNull()
    assert RibbonToolButton(strings_es.Ribbon.RECENT).icon_name is None
    import inspect

    from ui.ribbon import tool_button

    assert inspect.getsource(tool_button.RibbonToolButton.__init__).count("self._label_lines = 1") == 1


def test_refresh_icon_accepts_explicit_tokens(qtbot: QtBot) -> None:
    button = RibbonToolButton(strings_es.Ribbon.RECENT, "merge")
    qtbot.addWidget(button)
    before = image(button.icon())
    button.refresh_icon(DARK)
    assert image(button.icon()) != before
    assert image(button.icon()) == image(make_icon("merge", DARK))


def test_button_without_icon_refreshes_safely(qtbot: QtBot) -> None:
    button = RibbonToolButton(strings_es.Ribbon.RECENT)
    qtbot.addWidget(button)
    button.refresh_icon()
    assert button.icon().isNull()


def test_button_refreshes_when_the_application_palette_changes(qtbot: QtBot, app: QApplication) -> None:
    button = RibbonToolButton(strings_es.Ribbon.RECENT, "merge")
    qtbot.addWidget(button)
    assert image(button.icon()) == image(make_icon("merge", LIGHT))
    apply_theme(app, tokens=DARK)
    assert image(button.icon()) == image(make_icon("merge", DARK))
    apply_theme(app, tokens=CUSTOM)
    assert image(button.icon()) == image(make_icon("merge", CUSTOM))
    assert has_color(image(button.icon()), CUSTOM.accent)


@pytest.mark.parametrize("tokens", [LIGHT, DARK], ids=["claro", "oscuro"])
def test_insert_pages_icon_exists_and_follows_the_theme(tokens: object) -> None:
    assert "insert_pages" in ICON_NAMES
    img = image(make_icon("insert_pages", tokens))  # type: ignore[arg-type]
    assert any(img.pixelColor(x, y).alpha() > 0 for x in range(img.width()) for y in range(img.height()))
    assert has_color(img, tokens.accent)  # type: ignore[attr-defined]  # el «+» lleva el acento
    assert has_color(img, tokens.text_secondary)  # type: ignore[attr-defined]  # y la hoja, la tinta


def test_insert_pages_icon_is_muted_when_disabled() -> None:
    img = image(make_icon("insert_pages", LIGHT), QIcon.Mode.Disabled)
    assert has_color(img, LIGHT.text_disabled) and not has_color(img, LIGHT.accent)


@pytest.mark.parametrize("tokens", [LIGHT, DARK], ids=["claro", "oscuro"])
def test_merge_pages_icon_exists_and_follows_the_theme(tokens: object) -> None:
    assert "merge_pages" in ICON_NAMES
    img = image(make_icon("merge_pages", tokens))  # type: ignore[arg-type]
    assert any(img.pixelColor(x, y).alpha() > 0 for x in range(img.width()) for y in range(img.height()))
    assert has_color(img, tokens.accent)  # type: ignore[attr-defined]  # la marca lleva el acento
    assert has_color(img, tokens.text_secondary)  # type: ignore[attr-defined]  # y la hoja, la tinta


def test_merge_pages_icon_is_muted_when_disabled() -> None:
    img = image(make_icon("merge_pages", LIGHT), QIcon.Mode.Disabled)
    assert has_color(img, LIGHT.text_disabled) and not has_color(img, LIGHT.accent)