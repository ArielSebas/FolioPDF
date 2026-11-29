from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from domain.compression import (
    DEFAULT_COMPRESSION_LEVEL,
    RESAMPLE_TOLERANCE,
    CompressionLevel,
    CompressionProfile,
    CompressionResult,
    parse_compression_level,
    plan_image_scale,
    profile_for,
    reduction_percent,
)
from domain.errors import ErrorCode, InvalidCompressionLevelError

OUT = Path("C:/docs/out.pdf")
MIB = 1024 * 1024


def result(original: int, final: int, pages: int = 3) -> CompressionResult:
    return CompressionResult(OUT, original, final, pages)


# --- niveles y perfiles ----------------------------------------------------------------------


def test_there_are_exactly_three_levels_and_balanced_is_the_default() -> None:
    assert [level.value for level in CompressionLevel] == ["LOW", "MEDIUM", "HIGH"]
    assert DEFAULT_COMPRESSION_LEVEL is CompressionLevel.MEDIUM


def test_profiles_get_stronger_with_each_level() -> None:
    low, medium, high = (profile_for(level) for level in CompressionLevel)
    assert low.target_dpi > medium.target_dpi > high.target_dpi
    assert low.jpeg_quality > medium.jpeg_quality > high.jpeg_quality
    assert 220 <= low.target_dpi <= 300
    assert medium.target_dpi == 150 and 75 <= medium.jpeg_quality <= 80
    assert 100 <= high.target_dpi <= 110 and 55 <= high.jpeg_quality <= 60
    assert not low.recompress_within_dpi  # «Ligera» no toca imágenes que ya están bajo su tope


def test_a_profile_rejects_unsafe_values() -> None:
    with pytest.raises(ValueError):
        CompressionProfile(CompressionLevel.LOW, 0, 80, False)
    with pytest.raises(ValueError):
        CompressionProfile(CompressionLevel.LOW, 150, 0, False)
    with pytest.raises(ValueError):
        CompressionProfile(CompressionLevel.LOW, 150, 101, False)


@pytest.mark.parametrize("level", list(CompressionLevel))
def test_levels_parse_from_the_enum_and_from_their_name(level: CompressionLevel) -> None:
    assert parse_compression_level(level) is level
    assert parse_compression_level(level.value) is level


@pytest.mark.parametrize("value", ["", "ultra", "low", None, 1, 2.5, ["HIGH"], object()])
def test_invalid_levels_are_rejected_with_a_typed_error(value: object) -> None:
    with pytest.raises(InvalidCompressionLevelError) as info:
        parse_compression_level(value)
    assert info.value.code is ErrorCode.INVALID_COMPRESSION_LEVEL


# --- escala de imágenes ----------------------------------------------------------------------


@pytest.mark.parametrize("level", list(CompressionLevel))
def test_images_at_or_near_the_target_dpi_or_unknown_are_not_resized(level: CompressionLevel) -> None:
    profile = profile_for(level)
    for dpi in (None, 0, -5, 10, profile.target_dpi, profile.target_dpi * RESAMPLE_TOLERANCE):
        assert plan_image_scale(profile, dpi) == 1.0


def test_a_sharper_image_is_scaled_down_to_the_target() -> None:
    profile = profile_for(CompressionLevel.MEDIUM)
    assert plan_image_scale(profile, 300.0) == pytest.approx(0.5)
    assert plan_image_scale(profile_for(CompressionLevel.HIGH), 400.0) == pytest.approx(0.25)


@given(st.one_of(st.none(), st.floats(allow_nan=False, allow_infinity=False)))
def test_property_the_scale_is_never_above_one_nor_non_positive(dpi: float | None) -> None:
    for level in CompressionLevel:
        scale = plan_image_scale(profile_for(level), dpi)
        assert 0.0 < scale <= 1.0


# --- ahorro y porcentaje ---------------------------------------------------------------------


def test_reduction_percent_for_a_typical_case() -> None:
    assert reduction_percent(100, 25) == pytest.approx(75.0)
    assert reduction_percent(int(12.4 * MIB), int(3.1 * MIB)) == pytest.approx(75.0, abs=0.1)


@pytest.mark.parametrize(("original", "final"), [(100, 100), (100, 150), (0, 0), (0, 50)])
def test_no_reduction_gives_zero_and_never_divides_by_zero(original: int, final: int) -> None:
    assert reduction_percent(original, final) == 0.0


def test_reduction_percent_rejects_negative_sizes() -> None:
    with pytest.raises(ValueError):
        reduction_percent(-1, 0)
    with pytest.raises(ValueError):
        reduction_percent(10, -1)


@given(st.integers(0, 10**12), st.integers(0, 10**12))
def test_property_percent_is_within_zero_and_one_hundred(original: int, final: int) -> None:
    assert 0.0 <= reduction_percent(original, final) <= 100.0


def test_result_with_savings() -> None:
    r = result(1000, 250)
    assert r.was_reduced
    assert r.bytes_saved == 750
    assert r.reduction_percent == pytest.approx(75.0)
    assert (r.output_path, r.original_bytes, r.final_bytes, r.pages_processed) == (OUT, 1000, 250, 3)


def test_result_without_reduction_is_honest() -> None:
    same = result(1000, 1000)
    assert not same.was_reduced and same.bytes_saved == 0 and same.reduction_percent == 0.0
    heavier = result(1000, 1200)
    assert not heavier.was_reduced and heavier.bytes_saved == 0 and heavier.reduction_percent == 0.0


def test_result_with_empty_original_has_no_percentage() -> None:
    zero = result(0, 0, pages=0)
    assert not zero.was_reduced and zero.bytes_saved == 0 and zero.reduction_percent == 0.0
    assert not result(0, 10).was_reduced


def test_result_to_zero_bytes_is_a_full_reduction() -> None:
    assert result(500, 0).reduction_percent == 100.0


@pytest.mark.parametrize(("original", "final", "pages"), [(-1, 0, 1), (1, -1, 1), (1, 1, -1)])
def test_result_rejects_negative_values(original: int, final: int, pages: int) -> None:
    with pytest.raises(ValueError):
        CompressionResult(OUT, original, final, pages)


def test_result_is_immutable() -> None:
    r = result(10, 5)
    with pytest.raises(dataclasses.FrozenInstanceError):
        r.final_bytes = 1  # type: ignore[misc]
