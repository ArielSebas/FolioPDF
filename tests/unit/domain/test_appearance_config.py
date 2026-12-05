"""``AppearanceConfig``: valores válidos y caída por subcampo sin afectar al resto."""
from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from domain.config import AppearanceConfig, AppConfig


def test_defaults() -> None:
    cfg = AppearanceConfig()
    assert (cfg.theme_mode, cfg.accent_mode, cfg.accent_preset, cfg.accent_custom) == (
        "system",
        "default",
        "blue",
        "#1D4ED8",
    )
    assert AppConfig().appearance == cfg


def test_valid_values_are_kept_and_custom_hex_is_normalized() -> None:
    cfg = AppearanceConfig.model_validate(
        {"theme_mode": "dark", "accent_mode": "custom", "accent_preset": "rose", "accent_custom": "#aabbcc"}
    )
    assert (cfg.theme_mode, cfg.accent_mode, cfg.accent_preset, cfg.accent_custom) == (
        "dark",
        "custom",
        "rose",
        "#AABBCC",
    )


@pytest.mark.parametrize(
    ("field", "bad", "default"),
    [
        ("theme_mode", "Dark", "system"),
        ("theme_mode", "auto", "system"),
        ("theme_mode", True, "system"),
        ("theme_mode", 1, "system"),
        ("theme_mode", None, "system"),
        ("accent_mode", "rainbow", "default"),
        ("accent_mode", ["preset"], "default"),
        ("accent_preset", "fucsia", "blue"),
        ("accent_preset", False, "blue"),
        ("accent_preset", 3, "blue"),
        ("accent_custom", "#12345", "#1D4ED8"),
        ("accent_custom", "#GGGGGG", "#1D4ED8"),
        ("accent_custom", "#112233\n", "#1D4ED8"),
        ("accent_custom", True, "#1D4ED8"),
        ("accent_custom", 0x112233, "#1D4ED8"),
    ],
)
def test_invalid_subfield_falls_back_without_touching_the_others(field: str, bad: Any, default: str) -> None:
    valid: dict[str, Any] = {
        "theme_mode": "dark",
        "accent_mode": "preset",
        "accent_preset": "teal",
        "accent_custom": "#ABCDEF",
    }
    cfg = AppearanceConfig.model_validate({**valid, field: bad})
    dumped = cfg.model_dump()
    assert dumped[field] == default
    assert {k: v for k, v in dumped.items() if k != field} == {k: v for k, v in valid.items() if k != field}


def test_non_dict_appearance_in_app_config_falls_back() -> None:
    for value in ("oscuro", 3, None, ["dark"], True):
        assert AppConfig.model_validate({"appearance": value}).appearance == AppearanceConfig()


def test_invalid_appearance_does_not_invalidate_the_rest_of_app_config() -> None:
    cfg = AppConfig.model_validate(
        {"max_pages": 77, "appearance": {"theme_mode": "x", "accent_mode": "custom", "accent_custom": "#010203"}}
    )
    assert cfg.max_pages == 77
    assert cfg.appearance.theme_mode == "system" and cfg.appearance.accent_custom == "#010203"


def test_unknown_subkeys_are_ignored_and_model_is_frozen() -> None:
    assert AppearanceConfig.model_validate({"futuro": 1}) == AppearanceConfig()
    with pytest.raises(ValidationError):
        AppearanceConfig().theme_mode = "dark"  # type: ignore[misc]