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


# --- compresión personalizada ------------------------------------------------------------------

from domain.compression import (  # noqa: E402
    AGGRESSIVE_FROM_STRENGTH,
    DEFAULT_CUSTOM_STRENGTH,
    HIGH_RISK_FROM_STRENGTH,
    custom_profile,
    map_custom_strength,
    parse_custom_strength,
    resolve_profile,
)
from domain.errors import InvalidCompressionStrengthError  # noqa: E402


def test_custom_mapping_at_the_extremes() -> None:
    soft, extreme = map_custom_strength(1), map_custom_strength(100)
    assert (soft.max_dpi, soft.jpeg_quality) == (220, 85)
    assert (extreme.max_dpi, extreme.jpeg_quality) == (72, 25)
    assert not soft.aggressive_images and not soft.is_high_risk
    assert extreme.aggressive_images and extreme.is_high_risk
    assert DEFAULT_CUSTOM_STRENGTH == 75 and map_custom_strength(75).aggressive_images


def test_custom_thresholds() -> None:
    assert not map_custom_strength(AGGRESSIVE_FROM_STRENGTH - 1).aggressive_images
    assert map_custom_strength(AGGRESSIVE_FROM_STRENGTH).aggressive_images
    assert not map_custom_strength(HIGH_RISK_FROM_STRENGTH - 1).is_high_risk
    assert map_custom_strength(HIGH_RISK_FROM_STRENGTH).is_high_risk


def test_custom_mapping_is_monotonic_over_the_whole_range() -> None:
    settings = [map_custom_strength(value) for value in range(1, 101)]
    dpis = [s.max_dpi for s in settings]
    qualities = [s.jpeg_quality for s in settings]
    assert all(a >= b for a, b in zip(dpis, dpis[1:], strict=False)) and dpis[0] > dpis[-1]
    assert all(a >= b for a, b in zip(qualities, qualities[1:], strict=False))
    flags = [s.aggressive_images for s in settings]
    assert flags == sorted(flags)  # una vez activo, sigue activo


def test_the_extreme_custom_profile_is_stronger_than_high() -> None:
    high, extreme = profile_for(CompressionLevel.HIGH), custom_profile(100)
    assert extreme.target_dpi < high.target_dpi and extreme.jpeg_quality < high.jpeg_quality
    assert extreme.aggressive_images and extreme.level is None
    assert all(not profile_for(level).aggressive_images for level in CompressionLevel)


@pytest.mark.parametrize("value", [0, -1, 101, 1000, 50.5, "75", None, True, False, [50]])
def test_custom_strength_outside_1_to_100_or_not_an_int_is_rejected(value: object) -> None:
    with pytest.raises(InvalidCompressionStrengthError) as info:
        map_custom_strength(value)
    assert info.value.code is ErrorCode.INVALID_COMPRESSION_STRENGTH
    with pytest.raises(InvalidCompressionStrengthError):
        parse_custom_strength(value)


@given(st.integers(1, 100))
def test_property_every_valid_strength_gives_a_valid_profile(value: int) -> None:
    settings = map_custom_strength(value)
    assert 72 <= settings.max_dpi <= 220 and 25 <= settings.jpeg_quality <= 85
    assert custom_profile(value).target_dpi == settings.max_dpi


def test_resolve_profile_prefers_the_custom_strength() -> None:
    assert resolve_profile(CompressionLevel.LOW) is profile_for(CompressionLevel.LOW)
    assert resolve_profile(CompressionLevel.LOW, 100).aggressive_images


# --- peso objetivo -------------------------------------------------------------------------------

from domain.compression import (  # noqa: E402
    next_strength_to_probe,
    parse_target_size_bytes,
)
from domain.errors import ErrorCode as _Code  # noqa: E402
from domain.errors import InvalidTargetSizeError  # noqa: E402


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1 MB", MIB),
        ("1MB", MIB),
        ("1,5 MB", int(1.5 * MIB)),
        ("1.5 MB", int(1.5 * MIB)),
        ("1.5MB", int(1.5 * MIB)),
        ("875 KB", 875 * 1024),
        ("875 kb", 875 * 1024),
        ("800KB", 800 * 1024),
        ("  2   mB  ", 2 * MIB),
        ("0,5 MB", MIB // 2),
        ("1 GB", 1024 * MIB),
        ("12.25 MB", int(12.25 * MIB)),
    ],
)
def test_target_sizes_in_natural_formats(text: str, expected: int) -> None:
    assert parse_target_size_bytes(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "", "   ", "0", "0 MB", "0,0 KB", "-5 MB", "abc", "MB", "1", "1 TB", "1 MB MB", "1,5,5 MB",
        "1.000,5 MB", "1.500 MB", "0,875 MB", "uno MB", "1e3 KB", "99999 GB", "1 M B",
    ],
)
def test_invalid_or_ambiguous_target_sizes_are_rejected(text: str) -> None:
    with pytest.raises(InvalidTargetSizeError) as info:
        parse_target_size_bytes(text)
    assert info.value.code is _Code.INVALID_TARGET_SIZE


def _search(sizes_by_strength: dict[int, int], target: int) -> tuple[list[int], dict[int, int]]:
    known: dict[int, int] = {}
    probed: list[int] = []
    while (probe := next_strength_to_probe(known, target)) is not None:
        assert probe not in known
        probed.append(probe)
        known[probe] = sizes_by_strength[probe]
    return probed, known


@given(
    st.lists(st.integers(0, 1000), min_size=100, max_size=100),
    st.integers(0, 120_000),
)
def test_property_binary_search_finds_the_smallest_strength_in_at_most_eight_probes(
    drops: list[int], target: int
) -> None:
    sizes: dict[int, int] = {}
    total = 100_000
    for strength in range(1, 101):  # pesos que no suben al aumentar la intensidad
        total -= drops[strength - 1] // 10
        sizes[strength] = max(total, 0)
    probed, known = _search(sizes, target)
    assert len(probed) <= 8
    passing = [s for s in range(1, 101) if sizes[s] <= target]
    if not passing:
        assert probed == [100]  # inalcanzable: falla rápido con una sola medición
    else:
        best = min(s for s, size in known.items() if size <= target)
        assert best == min(passing)


def test_the_search_starts_at_100_and_stops_when_it_does_not_fit() -> None:
    assert next_strength_to_probe({}, 500) == 100
    assert next_strength_to_probe({100: 900}, 500) is None
    assert next_strength_to_probe({100: 400}, 500) == 50
    assert next_strength_to_probe({100: 400, 50: 600}, 500) == 75
    assert next_strength_to_probe({100: 400, 99: 600}, 500) is None
    assert next_strength_to_probe({100: 400, 1: 450}, 500) is None  # nada por debajo de 1
