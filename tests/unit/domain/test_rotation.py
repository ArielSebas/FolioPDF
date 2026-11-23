from __future__ import annotations

from typing import Any

import pytest

from domain.errors import ALLOWED_ANGLES_TEXT, ErrorCode, InvalidAngleError
from domain.rotation import apply_rotation, normalize_angle


@pytest.mark.parametrize(
    "angle,expected",
    [
        (-90, 270),
        (-180, 180),
        (-270, 90),
        (0, 0),
        (360, 0),
        (-360, 0),
        (720, 0),
        (90, 90),
        (180, 180),
        (270, 270),
        (450, 90),
    ],
)
def test_normalize_angle(angle: int, expected: int) -> None:
    assert normalize_angle(angle) == expected


@pytest.mark.parametrize("current", [0, 90, 180, 270])
@pytest.mark.parametrize("angle", [0, 360, -360])
def test_zero_and_full_turns_keep_the_rotation(current: int, angle: int) -> None:
    assert apply_rotation(current, angle) == current


def test_apply_rotation_examples() -> None:
    assert apply_rotation(270, 90) == 0
    assert apply_rotation(0, -90) == 270
    assert apply_rotation(90, 180) == 270


@pytest.mark.parametrize("angle", [45, 91, -1, 1, 90.5, 90.0, "90", "abc", None, True, False, [90]])
def test_invalid_angles_are_rejected_with_allowed_turns(angle: Any) -> None:
    with pytest.raises(InvalidAngleError) as info:
        normalize_angle(angle)
    assert info.value.code is ErrorCode.INVALID_ANGLE
    assert info.value.params["allowed"] == ALLOWED_ANGLES_TEXT
    assert info.value.angle is angle or info.value.angle == angle


def test_rejected_integer_angle_is_kept_as_an_integer_parameter() -> None:
    assert InvalidAngleError(45).params["angle"] == 45


def test_apply_rotation_rejects_an_invalid_current_rotation() -> None:
    with pytest.raises(InvalidAngleError):
        apply_rotation(45, 90)
