"""Flechas del ``QSpinBox``: variantes clara y oscura, geometría idéntica y empaquetado."""
from __future__ import annotations

import dataclasses
import sys
from pathlib import Path

import pytest
from PySide6.QtGui import QImage

from domain.config import AppearanceConfig
from domain.theme import default_light_tokens, resolve_theme_tokens
from ui.app_icon import RESOURCES_DIR
from ui.styles.loader import read_stylesheet, render_stylesheet, spin_variant

ROOT = Path(__file__).resolve().parents[3]
DARK = resolve_theme_tokens(AppearanceConfig(theme_mode="dark"))
LIGHT_NAMES = [
    f"spin_{d}{s}{x}.png" for d in ("up", "down") for s in ("", "_disabled") for x in ("", "@2x")
]
DARK_NAMES = [
    f"spin_{d}_dark{s}{x}.png" for d in ("up", "down") for s in ("", "_disabled") for x in ("", "@2x")
]


def _images(sheet: str) -> list[str]:
    return [line.strip() for line in sheet.splitlines() if "image: url(" in line and "spin_" in line]


def test_light_stylesheet_points_to_the_light_arrows() -> None:
    lines = _images(read_stylesheet(tokens=default_light_tokens()))
    assert len(lines) == 6  # 4 del cuadro numérico + 2 de la lista desplegable
    text = "\n".join(lines)
    for name in ("spin_up.png", "spin_down.png", "spin_up_disabled.png", "spin_down_disabled.png"):
        assert name in text
    assert "_dark" not in text


def test_dark_stylesheet_points_to_the_dark_arrows() -> None:
    lines = _images(read_stylesheet(tokens=DARK))
    assert len(lines) == 6  # 4 del cuadro numérico + 2 de la lista desplegable
    text = "\n".join(lines)
    for name in (
        "spin_up_dark.png",
        "spin_down_dark.png",
        "spin_up_dark_disabled.png",
        "spin_down_dark_disabled.png",
    ):
        assert name in text
    assert "@" not in text.replace("@2x", "")
    for line in lines:  # cada ruta existe, también la versión @2x
        path = Path(line.split('url("')[1].split('")')[0])
        assert path.is_file() and path.with_name(path.name.replace(".png", "@2x.png")).is_file()


def test_spin_variant_accepts_only_known_themes() -> None:
    assert spin_variant(default_light_tokens()) == ""
    assert spin_variant(DARK) == "_dark"
    evil = dataclasses.replace(DARK, resolved_theme="dark; } * { x: y")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        spin_variant(evil)
    with pytest.raises(ValueError):
        render_stylesheet('a { image: url("@RESOURCES@/spin_up@SPIN_VARIANT@.png"); }', evil)


def test_unknown_theme_falls_back_to_the_light_stylesheet() -> None:
    evil = dataclasses.replace(DARK, resolved_theme="../../x")  # type: ignore[arg-type]
    assert read_stylesheet(tokens=evil) == read_stylesheet()


@pytest.mark.parametrize("name", DARK_NAMES)
def test_dark_png_has_the_geometry_of_its_light_counterpart(name: str) -> None:
    light = QImage(str(RESOURCES_DIR / name.replace("_dark", "")))
    dark = QImage(str(RESOURCES_DIR / name))
    assert not dark.isNull() and dark.size() == light.size() and dark.hasAlphaChannel()
    expected = "#cbd5e1" if "disabled" not in name else "#64748b"
    for y in range(dark.height()):
        for x in range(dark.width()):
            a, b = light.pixelColor(x, y), dark.pixelColor(x, y)
            assert a.alpha() == b.alpha()  # misma transparencia, mismo dibujo
            if b.alpha() > 0:
                assert b.name() == expected


def test_all_sixteen_arrows_exist() -> None:
    assert len(set(LIGHT_NAMES + DARK_NAMES)) == 16
    for name in LIGHT_NAMES + DARK_NAMES:
        assert (RESOURCES_DIR / name).is_file(), name


def test_dark_arrows_travel_in_the_bundle() -> None:
    sys.path.insert(0, str(ROOT / "packaging"))
    try:
        import bundle_files
    finally:
        sys.path.remove(str(ROOT / "packaging"))
    assert set(DARK_NAMES) <= set(bundle_files.ICON_FILES)
    assert set(LIGHT_NAMES) <= set(bundle_files.ICON_FILES)
    destinations = {dest.as_posix() for _src, dest in bundle_files.resource_files(ROOT)}
    for name in DARK_NAMES:
        assert f"ui/resources/{name}" in destinations

def _combo_rules(sheet: str) -> dict[str, str]:
    """Cuerpo de cada regla ``QComboBox::...`` del estilo."""
    rules: dict[str, str] = {}
    for chunk in sheet.split("}"):
        head, _, body = chunk.partition("{")
        selector = head.strip().splitlines()[-1].strip() if head.strip() else ""
        if selector.startswith("QComboBox::") or selector == "QComboBox":
            rules[selector] = rules.get(selector, "") + body
    return rules


@pytest.mark.parametrize(("tokens", "variant"), [(default_light_tokens(), ""), (DARK, "_dark")])
def test_combo_box_arrow_and_drop_down_are_styled_in_both_themes(tokens: object, variant: str) -> None:
    sheet = read_stylesheet(tokens=tokens)  # type: ignore[arg-type]
    rules = _combo_rules(sheet)
    drop = rules["QComboBox::drop-down"]
    assert "border: none" in drop and "background: transparent" in drop
    assert "subcontrol-position: top right" in drop and "width: 24px" in drop
    assert "padding-right: 26px" in rules["QComboBox"] and "min-height: 22px" in rules["QComboBox"]
    normal, disabled = rules["QComboBox::down-arrow"], rules["QComboBox::down-arrow:disabled"]
    assert f"spin_down{variant}.png" in normal and f"spin_down{variant}_disabled.png" in disabled
    assert "width: 10px" in normal and "height: 6px" in normal
    assert "@" not in sheet.replace("@2x", "")  # ningún @TOKEN@ sin resolver
    for body in (normal, disabled):
        path = Path(body.split('url("')[1].split('")')[0])
        assert path.is_file() and path.with_name(path.name.replace(".png", "@2x.png")).is_file()
