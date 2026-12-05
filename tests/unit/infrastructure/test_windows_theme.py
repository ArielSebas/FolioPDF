"""``WindowsSystemThemeAdapter`` con un lector de registro falso (nunca toca el registro real)."""
from __future__ import annotations

import sys

import pytest

from domain.theme import SystemAppearance
from infrastructure.system.windows_theme import (
    ACCENT_COLOR,
    APPS_USE_LIGHT_THEME,
    DWM_KEY,
    PERSONALIZE_KEY,
    REG_DWORD,
    WindowsSystemThemeAdapter,
    accent_from_colorref,
    read_hkcu_value,
)


def fake_registry(light: object = 1, accent: object = 0xFFD8504D, kind: int = REG_DWORD):  # type: ignore[no-untyped-def]
    calls: list[tuple[str, str]] = []

    def reader(subkey: str, name: str) -> tuple[object, int]:
        calls.append((subkey, name))
        if (subkey, name) == (PERSONALIZE_KEY, APPS_USE_LIGHT_THEME):
            value = light
        elif (subkey, name) == (DWM_KEY, ACCENT_COLOR):
            value = accent
        else:
            raise AssertionError("clave inesperada")
        if isinstance(value, Exception):
            raise value
        return value, kind

    return reader, calls


def adapter(reader) -> WindowsSystemThemeAdapter:  # type: ignore[no-untyped-def]
    return WindowsSystemThemeAdapter(reader, platform="win32")


def test_colorref_is_decoded_as_aabbggrr() -> None:
    assert accent_from_colorref(0xFFD8504D) == "#4D50D8"  # R=0x4D, G=0x50, B=0xD8
    assert accent_from_colorref(0x00FF0000) == "#0000FF"
    assert accent_from_colorref(0x000000FF) == "#FF0000"
    assert accent_from_colorref(0x0000FF00) == "#00FF00"


def test_dark_apps_theme_and_accent() -> None:
    reader, calls = fake_registry(light=0, accent=0xFFD8504D)
    result = adapter(reader).read_system_appearance()
    assert result == SystemAppearance(prefers_dark=True, accent_hex="#4D50D8")
    assert (PERSONALIZE_KEY, APPS_USE_LIGHT_THEME) in calls and (DWM_KEY, ACCENT_COLOR) in calls


@pytest.mark.parametrize("light", [1, 2, 0xFFFFFFFF])
def test_any_nonzero_value_means_light(light: int) -> None:
    reader, _ = fake_registry(light=light)
    assert adapter(reader).read_system_appearance().prefers_dark is False


def test_missing_keys_give_defaults() -> None:
    reader, _ = fake_registry(light=FileNotFoundError(), accent=FileNotFoundError())
    assert adapter(reader).read_system_appearance() == SystemAppearance()


def test_permission_errors_are_swallowed_independently() -> None:
    reader, _ = fake_registry(light=0, accent=PermissionError())
    assert adapter(reader).read_system_appearance() == SystemAppearance(prefers_dark=True, accent_hex=None)
    reader, _ = fake_registry(light=PermissionError(), accent=0x00FF0000)
    assert adapter(reader).read_system_appearance() == SystemAppearance(prefers_dark=False, accent_hex="#0000FF")


@pytest.mark.parametrize("bad", ["0", b"\x00", None, 1.0, True, -1, 2**32])
def test_corrupt_values_are_ignored(bad: object) -> None:
    reader, _ = fake_registry(light=bad, accent=bad)
    assert adapter(reader).read_system_appearance() == SystemAppearance()


def test_wrong_registry_type_is_ignored() -> None:
    reader, _ = fake_registry(light=0, accent=0x00FF0000, kind=1)  # REG_SZ
    assert adapter(reader).read_system_appearance() == SystemAppearance()


def test_unexpected_reader_exceptions_never_escape() -> None:
    reader, _ = fake_registry(light=RuntimeError("boom"), accent=ValueError("boom"))
    assert adapter(reader).read_system_appearance() == SystemAppearance()


def test_other_platforms_do_not_read_anything() -> None:
    def reader(subkey: str, name: str) -> tuple[object, int]:
        raise AssertionError("no debe leerse")

    result = WindowsSystemThemeAdapter(reader, platform="linux").read_system_appearance()
    assert result == SystemAppearance()


@pytest.mark.skipif(sys.platform != "win32", reason="solo Windows")
def test_real_reader_is_read_only_and_never_raises() -> None:
    result = WindowsSystemThemeAdapter().read_system_appearance()
    assert isinstance(result, SystemAppearance)
    with pytest.raises(OSError):
        read_hkcu_value(r"Software\FolioPDF\ClaveQueNoExiste", "x")