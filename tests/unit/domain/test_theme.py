"""Tema: validación de hex, contraste WCAG 2.1, acentos accesibles y resolución de tokens."""
from __future__ import annotations

import dataclasses

import pytest
from hypothesis import given
from hypothesis import strategies as st

from domain.config import AppearanceConfig
from domain.theme import (
    ACCENT_PRESETS,
    DARK_ACCENT_SURFACE,
    DEFAULT_ACCENT_HEX,
    DEFAULT_ACCENT_PRESET,
    LIGHT_ACCENT_SURFACE,
    SystemAppearance,
    ThemeTokens,
    contrast_ratio,
    default_light_tokens,
    ensure_accessible_accent,
    is_valid_rgba,
    normalize_hex,
    pick_on_accent,
    relative_luminance,
    resolve_theme_tokens,
)

COLOR_FIELDS = [
    f.name
    for f in dataclasses.fields(ThemeTokens)
    if f.name not in {"resolved_theme", "accent_adjusted"}
]


def appearance(**values: str) -> AppearanceConfig:
    return AppearanceConfig.model_validate(values)


# --- hex ------------------------------------------------------------------------------------


def test_normalize_hex_uppercases_valid_values() -> None:
    assert normalize_hex("#1d4ed8") == "#1D4ED8"
    assert normalize_hex("#AbCdEf") == "#ABCDEF"


@pytest.mark.parametrize(
    "value",
    ["1D4ED8", "#1D4ED", "#1D4ED88", "#GGGGGG", "#1D4ED8\n", " #1D4ED8", "", "rgb(1,2,3)", None, 123, True],
)
def test_normalize_hex_rejects_anything_else(value: object) -> None:
    assert normalize_hex(value) is None


def test_rgba_validation_is_strict() -> None:
    assert is_valid_rgba("rgba(29, 78, 216, 40)")
    assert not is_valid_rgba("rgba(256, 0, 0, 1)")
    assert not is_valid_rgba("rgba(1, 2, 3, 4); }")
    assert not is_valid_rgba("rgba(1,2,3,4)")
    assert not is_valid_rgba(None)


# --- WCAG -----------------------------------------------------------------------------------


def test_contrast_matches_wcag_reference_values() -> None:
    assert contrast_ratio("#000000", "#FFFFFF") == pytest.approx(21.0)
    assert contrast_ratio("#FFFFFF", "#FFFFFF") == pytest.approx(1.0)
    assert contrast_ratio("#767676", "#FFFFFF") == pytest.approx(4.54, abs=0.01)  # límite clásico AA
    assert relative_luminance("#FFFFFF") == pytest.approx(1.0)
    assert relative_luminance("#000000") == pytest.approx(0.0)
    assert relative_luminance("#FF0000") == pytest.approx(0.2126)


@given(st.from_regex(r"#[0-9A-F]{6}", fullmatch=True), st.from_regex(r"#[0-9A-F]{6}", fullmatch=True))
def test_contrast_is_symmetric_and_bounded(a: str, b: str) -> None:
    ratio = contrast_ratio(a, b)
    assert ratio == pytest.approx(contrast_ratio(b, a))
    assert 1.0 <= ratio <= 21.0


def test_contrast_rejects_malformed_colors() -> None:
    with pytest.raises(ValueError):
        contrast_ratio("rojo", "#FFFFFF")


def test_pick_on_accent_chooses_the_higher_contrast() -> None:
    assert pick_on_accent("#1D4ED8") == "#FFFFFF"
    assert pick_on_accent("#FDE047") == "#0F172A"
    assert pick_on_accent("#6B8CEB") == "#0F172A"


@given(st.from_regex(r"#[0-9A-F]{6}", fullmatch=True))
def test_pick_on_accent_is_always_the_better_of_the_two(accent: str) -> None:
    chosen = pick_on_accent(accent)
    other = "#0F172A" if chosen == "#FFFFFF" else "#FFFFFF"
    assert contrast_ratio(accent, chosen) >= contrast_ratio(accent, other)


# --- acento accesible -----------------------------------------------------------------------


def test_accessible_accent_is_left_untouched() -> None:
    assert ensure_accessible_accent("#1d4ed8", LIGHT_ACCENT_SURFACE) == ("#1D4ED8", False)


@pytest.mark.parametrize("bad", ["#FDE047", "#FFFF00", "#CCCCCC"])
def test_unreadable_accent_on_light_surface_is_darkened(bad: str) -> None:
    fixed, adjusted = ensure_accessible_accent(bad, LIGHT_ACCENT_SURFACE)
    assert adjusted and fixed != bad
    assert contrast_ratio(fixed, LIGHT_ACCENT_SURFACE) >= 4.5
    assert relative_luminance(fixed) < relative_luminance(bad)


@pytest.mark.parametrize("bad", ["#1D4ED8", "#000000", "#333333"])
def test_unreadable_accent_on_dark_surface_is_lightened(bad: str) -> None:
    fixed, adjusted = ensure_accessible_accent(bad, DARK_ACCENT_SURFACE)
    assert adjusted
    assert contrast_ratio(fixed, DARK_ACCENT_SURFACE) >= 4.5
    assert relative_luminance(fixed) > relative_luminance(bad)


def test_adjustment_keeps_the_hue_family() -> None:
    fixed, _ = ensure_accessible_accent("#1D4ED8", DARK_ACCENT_SURFACE)
    r, g, b = (int(fixed[i : i + 2], 16) for i in (1, 3, 5))
    assert b > r and b > g  # sigue siendo azul


@given(st.from_regex(r"#[0-9A-F]{6}", fullmatch=True))
def test_adjusted_accent_reaches_the_minimum_on_both_surfaces(accent: str) -> None:
    for surface in (LIGHT_ACCENT_SURFACE, DARK_ACCENT_SURFACE):
        fixed, adjusted = ensure_accessible_accent(accent, surface)
        assert contrast_ratio(fixed, surface) >= 4.5
        assert adjusted == (fixed != accent)


def test_adjustment_rejects_malformed_accent() -> None:
    with pytest.raises(ValueError):
        ensure_accessible_accent("azul", "#FFFFFF")


# --- presets --------------------------------------------------------------------------------


def test_preset_catalog_is_closed_and_stable() -> None:
    assert list(ACCENT_PRESETS) == ["blue", "teal", "emerald", "violet", "amber", "rose", "slate"]
    assert ACCENT_PRESETS[DEFAULT_ACCENT_PRESET] == DEFAULT_ACCENT_HEX == "#1D4ED8"
    assert all(normalize_hex(v) == v for v in ACCENT_PRESETS.values())
    with pytest.raises(TypeError):
        ACCENT_PRESETS["x"] = "#000000"  # type: ignore[index]


@pytest.mark.parametrize("key", list(ACCENT_PRESETS))
def test_every_preset_is_accessible_in_light_and_usable_in_dark(key: str) -> None:
    light = resolve_theme_tokens(appearance(theme_mode="light", accent_mode="preset", accent_preset=key))
    assert not light.accent_adjusted and light.accent == ACCENT_PRESETS[key]
    assert contrast_ratio(light.accent, light.window_bg) >= 4.5
    assert contrast_ratio(light.accent, light.on_accent) >= 4.5
    dark = resolve_theme_tokens(appearance(theme_mode="dark", accent_mode="preset", accent_preset=key))
    assert contrast_ratio(dark.accent, dark.surface) >= 4.5
    assert contrast_ratio(dark.accent, dark.on_accent) >= 4.5


# --- resolución -----------------------------------------------------------------------------


def test_default_light_tokens_reproduce_the_v020_palette() -> None:
    t = default_light_tokens()
    assert (t.window_bg, t.surface, t.ribbon_bg, t.border) == ("#F8FAFC", "#FFFFFF", "#EEF2F6", "#CBD5E1")
    assert (t.text_primary, t.text_secondary, t.text_disabled) == ("#1E293B", "#334155", "#94A3B8")
    assert (t.accent, t.accent_hover, t.accent_soft, t.accent_soft_border) == (
        "#1D4ED8",
        "#1E40AF",
        "#E8EFFC",
        "#BFD0F5",
    )
    assert t.on_accent == "#FFFFFF"
    assert (t.warn_bg, t.warn_border, t.warn) == ("#FFFBEB", "#FDE68A", "#92400E")
    assert (t.error_bg, t.error_border, t.error_strong) == ("#FEF2F2", "#FECACA", "#DC2626")
    assert t.selection_overlay == "rgba(29, 78, 216, 40)"
    assert t.resolved_theme == "light" and t.accent_hex == "#1D4ED8" and not t.accent_adjusted
    assert resolve_theme_tokens(AppearanceConfig(theme_mode="light")) == t


def test_every_token_is_a_safe_color() -> None:
    for tokens in (default_light_tokens(), resolve_theme_tokens(appearance(theme_mode="dark"))):
        for name in COLOR_FIELDS:
            value = getattr(tokens, name)
            assert normalize_hex(value) == value or is_valid_rgba(value), name


def test_tokens_are_immutable() -> None:
    with pytest.raises(dataclasses.FrozenInstanceError):
        default_light_tokens().accent = "#000000"  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        SystemAppearance().prefers_dark = True  # type: ignore[misc]


@pytest.mark.parametrize(
    ("mode", "prefers_dark", "expected"),
    [
        ("system", True, "dark"),
        ("system", False, "light"),
        ("light", True, "light"),
        ("dark", False, "dark"),
    ],
)
def test_theme_mode_resolution(mode: str, prefers_dark: bool, expected: str) -> None:
    tokens = resolve_theme_tokens(appearance(theme_mode=mode), SystemAppearance(prefers_dark=prefers_dark))
    assert tokens.resolved_theme == expected


def test_system_mode_without_system_information_is_light() -> None:
    assert resolve_theme_tokens(AppearanceConfig()).resolved_theme == "light"


def test_dark_theme_has_dark_surfaces_and_readable_text() -> None:
    t = resolve_theme_tokens(appearance(theme_mode="dark"))
    assert relative_luminance(t.window_bg) < 0.05 and relative_luminance(t.text_primary) > 0.6
    for text in (t.text_primary, t.text_secondary, t.text_muted, t.text_hint, t.good, t.warn, t.error, t.info):
        assert contrast_ratio(text, t.window_bg) >= 4.5
    assert t.titlebar_bg != default_light_tokens().titlebar_bg


def test_default_accent_in_dark_is_lightened_and_flagged() -> None:
    t = resolve_theme_tokens(appearance(theme_mode="dark"))
    assert t.accent_adjusted and t.accent != DEFAULT_ACCENT_HEX
    assert contrast_ratio(t.accent, DARK_ACCENT_SURFACE) >= 4.5
    assert t.accent_hex == t.accent


def test_accent_modes() -> None:
    system = SystemAppearance(accent_hex="#0F766E")
    assert resolve_theme_tokens(appearance(theme_mode="light"), system).accent == "#1D4ED8"  # default
    by_system = resolve_theme_tokens(appearance(theme_mode="light", accent_mode="system"), system)
    assert by_system.accent_hex.startswith("#") and by_system.accent_hex != "#1D4ED8"
    preset = resolve_theme_tokens(appearance(theme_mode="light", accent_mode="preset", accent_preset="violet"))
    assert preset.accent == "#6D28D9"
    custom = resolve_theme_tokens(appearance(theme_mode="light", accent_mode="custom", accent_custom="#7c2d12"))
    assert custom.accent == "#7C2D12"


def test_system_accent_falls_back_to_default_when_unavailable() -> None:
    config = appearance(theme_mode="light", accent_mode="system")
    assert resolve_theme_tokens(config, None).accent == "#1D4ED8"
    assert resolve_theme_tokens(config, SystemAppearance()).accent == "#1D4ED8"
    assert resolve_theme_tokens(config, SystemAppearance(accent_hex="no-es-color")).accent == "#1D4ED8"


def test_unreadable_custom_accent_is_adjusted() -> None:
    t = resolve_theme_tokens(appearance(theme_mode="light", accent_mode="custom", accent_custom="#FFFF00"))
    assert t.accent_adjusted and t.accent != "#FFFF00"
    assert contrast_ratio(t.accent, t.window_bg) >= 4.5


def test_derived_accent_family_for_custom_accent_in_light() -> None:
    t = resolve_theme_tokens(appearance(theme_mode="light", accent_mode="custom", accent_custom="#7C2D12"))
    assert relative_luminance(t.accent_hover) < relative_luminance(t.accent)
    assert relative_luminance(t.accent_soft) > relative_luminance(t.accent_soft_border) > relative_luminance(
        t.accent_border
    )
    assert t.selection_overlay == "rgba(124, 45, 18, 40)"


def test_resolver_survives_an_unvalidated_appearance() -> None:
    broken = AppearanceConfig.model_construct(
        theme_mode="dark", accent_mode="preset", accent_preset="inexistente", accent_custom="x"
    )
    assert resolve_theme_tokens(broken).resolved_theme == "dark"
    custom = AppearanceConfig.model_construct(
        theme_mode="light", accent_mode="custom", accent_preset="blue", accent_custom="x"
    )
    assert resolve_theme_tokens(custom).accent == "#1D4ED8"