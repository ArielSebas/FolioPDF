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
    assert len(lines) == 4
    text = "\n".join(lines)
    for name in ("spin_up.png", "spin_down.png", "spin_up_disabled.png", "spin_down_disabled.png"):
        assert name in text
    assert "_dark" not in text


def test_dark_stylesheet_points_to_the_dark_arrows() -> None:
    lines = _images(read_stylesheet(tokens=DARK))
    assert len(lines) == 4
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
