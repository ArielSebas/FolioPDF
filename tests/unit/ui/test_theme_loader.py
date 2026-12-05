"""Cargador del tema: QSS parametrizado, paleta, seguridad anti-inyección y esquema de color."""
from __future__ import annotations

import dataclasses
import re
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from domain.config import AppearanceConfig
from domain.theme import ThemeTokens, default_light_tokens, resolve_theme_tokens
from ui.styles import loader
from ui.styles.loader import (
    STYLESHEET_PATH,
    apply_light_theme,
    apply_stylesheet,
    apply_theme,
    build_palette,
    light_palette,
    read_stylesheet,
    render_stylesheet,
    token_values,
)

DARK = resolve_theme_tokens(AppearanceConfig(theme_mode="dark"))
MARKER = re.compile(r"@[A-Za-z][A-Za-z0-9_]*@")


def app() -> QApplication:
    instance = QApplication.instance()
    assert isinstance(instance, QApplication)
    return instance


@pytest.fixture
def clean_app(qapp: QApplication) -> object:
    yield qapp
    qapp.setStyleSheet("")
    apply_light_theme(qapp)


@pytest.fixture
def schemes(monkeypatch: pytest.MonkeyPatch) -> list[Qt.ColorScheme]:
    """Esquemas pedidos a Qt (la plataforma offscreen no refleja ``setColorScheme``)."""
    requested: list[Qt.ColorScheme] = []
    monkeypatch.setattr(loader, "_set_color_scheme", lambda app, *, dark: requested.append(Qt.ColorScheme.Dark if dark else Qt.ColorScheme.Light))
    return requested


def test_template_uses_only_known_markers_and_no_fixed_colors() -> None:
    raw = STYLESHEET_PATH.read_text(encoding="utf-8")
    known = set(token_values(default_light_tokens())) | {"@RESOURCES@", "@SPIN_VARIANT@"}
    assert set(MARKER.findall(raw)) <= known
    code = re.sub(r"/\*.*?\*/", "", raw, flags=re.S)
    assert not re.search(r"#[0-9A-Fa-f]{3,8}\b|rgba?\(", code)


def test_removed_duplicates_stay_removed() -> None:
    raw = STYLESHEET_PATH.read_text(encoding="utf-8")
    assert raw.count("QTabBar {") == 1
    assert "QTabWidget#ribbonTabs > QTabWidget#ribbonTabs" not in raw


@pytest.mark.parametrize("tokens", [default_light_tokens(), DARK], ids=["claro", "oscuro"])
def test_full_stylesheet_renders_without_unresolved_markers(tokens: ThemeTokens) -> None:
    sheet = read_stylesheet(tokens=tokens)
    assert sheet and not MARKER.search(sheet)
    assert tokens.accent.lower() in sheet
    assert tokens.window_bg.lower() in sheet


def test_default_rendering_keeps_the_v020_colors() -> None:
    sheet = read_stylesheet()
    for color in ("#1d4ed8", "#e8effc", "#fffbeb", "#fde68a", "#92400e", "#dc2626", "#ffffff", "#1e293b"):
        assert color in sheet
    assert "rgba(29, 78, 216, 40)" in sheet


def test_dark_rendering_differs_and_has_no_light_window_color() -> None:
    light, dark = read_stylesheet(), read_stylesheet(tokens=DARK)
    assert light != dark
    assert default_light_tokens().window_bg.lower() not in dark


def test_resources_placeholder_is_still_resolved() -> None:
    sheet = read_stylesheet()
    assert "@RESOURCES@" not in sheet and "spin_up.png" in sheet


@pytest.mark.parametrize(
    "evil",
    [
        "#FFFFFF; } * { background: red",
        "#FFFFFF}",
        "#FFF",
        "url(http://x/y.png)",
        "#FFFFFF\nQWidget { color: red }",
        "red",
        "rgba(1, 2, 3, 400)",
        "rgba(1, 2, 3, 4); }",
        "",
        "#GGGGGG",
        "@TEXT_PRIMARY@",
    ],
)
def test_unsafe_token_values_are_blocked(evil: str) -> None:
    tokens = dataclasses.replace(default_light_tokens(), accent=evil)
    with pytest.raises(ValueError):
        token_values(tokens)
    with pytest.raises(ValueError):
        render_stylesheet("QWidget { color: @ACCENT@; }", tokens)


def test_unsafe_tokens_fall_back_to_the_default_theme(caplog: pytest.LogCaptureFixture) -> None:
    bad = dataclasses.replace(DARK, surface="#FFFFFF; } QWidget { x: y")
    sheet = read_stylesheet(tokens=bad)
    assert sheet == read_stylesheet()
    assert "x: y" not in sheet


def test_unresolved_marker_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="sin resolver"):
        render_stylesheet("QWidget { color: @NO_EXISTE@; }", default_light_tokens())
    broken = tmp_path / "roto.qss"
    broken.write_text("QWidget { color: @NO_EXISTE@; }", encoding="utf-8")
    assert read_stylesheet(broken) == ""


def test_missing_stylesheet_returns_empty(tmp_path: Path) -> None:
    assert read_stylesheet(tmp_path / "no_existe.qss") == ""


def test_render_lowercases_hex_but_keeps_rgba() -> None:
    out = render_stylesheet("a { c: @ACCENT@; o: @SELECTION_OVERLAY@; }", default_light_tokens())
    assert out == "a { c: #1d4ed8; o: rgba(29, 78, 216, 40); }"


def test_light_palette_is_unchanged_and_matches_the_tokens() -> None:
    palette = light_palette()
    assert palette.color(QPalette.ColorRole.Window).name() == "#f8fafc"
    assert palette.color(QPalette.ColorRole.Highlight).name() == "#1d4ed8"
    assert palette.color(QPalette.ColorRole.HighlightedText).name() == "#ffffff"
    assert palette.color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text).name() == "#94a3b8"
    assert palette.color(QPalette.ColorRole.LinkVisited).name() == "#6d28d9"
    assert palette == build_palette(default_light_tokens())


def test_dark_palette_uses_dark_tokens() -> None:
    palette = build_palette(DARK)
    assert palette.color(QPalette.ColorRole.Window) == QColor(DARK.window_bg)
    assert palette.color(QPalette.ColorRole.Text) == QColor(DARK.text_primary)
    assert palette.color(QPalette.ColorRole.Highlight) == QColor(DARK.accent)
    assert palette.color(QPalette.ColorRole.HighlightedText) == QColor(DARK.on_accent)


def test_apply_theme_defaults_to_light(clean_app: QApplication, schemes: list[Qt.ColorScheme]) -> None:
    assert apply_theme(clean_app) is True
    assert schemes == [Qt.ColorScheme.Light]
    assert clean_app.palette().color(QPalette.ColorRole.Window).name() == "#f8fafc"
    assert not MARKER.search(clean_app.styleSheet())


def test_apply_theme_dark_sets_scheme_palette_and_stylesheet(
    clean_app: QApplication, schemes: list[Qt.ColorScheme]
) -> None:
    assert apply_theme(clean_app, tokens=DARK) is True
    assert schemes == [Qt.ColorScheme.Dark]
    assert clean_app.palette().color(QPalette.ColorRole.Window) == QColor(DARK.window_bg)
    assert DARK.accent.lower() in clean_app.styleSheet()
    assert apply_theme(clean_app) is True  # volver a claro
    assert schemes == [Qt.ColorScheme.Dark, Qt.ColorScheme.Light]


def test_apply_theme_without_stylesheet_returns_false(clean_app: QApplication, tmp_path: Path) -> None:
    assert apply_theme(clean_app, tmp_path / "no_existe.qss", tokens=DARK) is False


def test_backward_compatible_helpers(clean_app: QApplication, schemes: list[Qt.ColorScheme]) -> None:
    apply_light_theme(clean_app)
    assert schemes == [Qt.ColorScheme.Light]
    assert apply_stylesheet(clean_app) is True
    assert "#1d4ed8" in clean_app.styleSheet()
    assert loader.STYLE_NAME == "Fusion"