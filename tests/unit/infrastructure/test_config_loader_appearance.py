"""``appearance`` en ``config.json``: retrocompatibilidad con la v0.2.0 y registro sin valores."""
from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from domain.config import AppearanceConfig
from infrastructure.config.config_loader import load_config

SECRET = "valor-secreto-del-usuario"


def write(path: Path, data: object) -> Path:
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_v020_config_without_appearance_loads_without_issues(tmp_path: Path) -> None:
    path = write(
        tmp_path / "config.json",
        {"developer_email": "dev@ejemplo.test", "max_pages": 500, "zoom": {"min_centi_percent": 5000}},
    )
    result = load_config(path)
    assert result.issues == ()
    assert result.config.appearance == AppearanceConfig()
    assert result.config.max_pages == 500


def test_valid_appearance_is_loaded_without_issues(tmp_path: Path) -> None:
    path = write(
        tmp_path / "config.json",
        {"appearance": {"theme_mode": "dark", "accent_mode": "preset", "accent_preset": "amber"}},
    )
    result = load_config(path)
    assert result.issues == ()
    assert result.config.appearance.theme_mode == "dark"
    assert result.config.appearance.accent_preset == "amber"


def test_lowercase_custom_hex_is_not_reported(tmp_path: Path) -> None:
    result = load_config(write(tmp_path / "c.json", {"appearance": {"accent_custom": "#aabbcc"}}))
    assert result.issues == ()
    assert result.config.appearance.accent_custom == "#AABBCC"


def test_invalid_subfield_falls_back_individually_and_is_reported(tmp_path: Path) -> None:
    path = write(
        tmp_path / "config.json",
        {
            "max_pages": 321,
            "appearance": {"theme_mode": "dark", "accent_mode": "nope", "accent_preset": True, "accent_custom": SECRET},
        },
    )
    result = load_config(path)
    appearance = result.config.appearance
    assert (appearance.theme_mode, appearance.accent_mode) == ("dark", "default")
    assert (appearance.accent_preset, appearance.accent_custom) == ("blue", "#1D4ED8")
    assert result.config.max_pages == 321
    assert [i.field for i in result.issues] == ["appearance"]
    assert SECRET not in repr(result.issues)


@pytest.mark.parametrize("value", ["oscuro", 3, True, None, ["dark"]])
def test_non_object_appearance_is_reported_and_defaults_apply(tmp_path: Path, value: object) -> None:
    result = load_config(write(tmp_path / "c.json", {"appearance": value}))
    assert result.config.appearance == AppearanceConfig()
    assert [i.field for i in result.issues] == ["appearance"]


def test_logs_never_print_user_values(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    path = write(tmp_path / "c.json", {"appearance": {"theme_mode": SECRET, "accent_custom": SECRET}})
    with caplog.at_level(logging.DEBUG, logger="foliopdf.config"):
        load_config(path)
    assert caplog.records and SECRET not in caplog.text