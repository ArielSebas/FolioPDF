"""Property 19: Un ángulo no múltiplo de 90 se rechaza sin cambios.

**Validates: Requirements 4.3**
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from domain.errors import ALLOWED_ANGLES_TEXT, ErrorCode, InvalidAngleError
from domain.operations import build_rotate_plan
from domain.rotation import normalize_angle

INVALID_ANGLES = st.one_of(
    st.integers().filter(lambda n: n % 90 != 0),
    st.floats(),  # incluye 90.0, 90.5, nan e inf: no son enteros
    st.text(max_size=20),
    st.binary(max_size=5),
    st.none(),
    st.booleans(),
    st.lists(st.integers(), max_size=3),
)


@given(angle=INVALID_ANGLES, rotations=st.lists(st.sampled_from([0, 90, 180, 270]), min_size=1))
def test_property_19_invalid_angle_is_rejected_without_changes(
    angle: object, rotations: list[int]
) -> None:
    before = list(rotations)

    with pytest.raises(InvalidAngleError) as info:
        build_rotate_plan(angle, None, rotations)

    assert info.value.code is ErrorCode.INVALID_ANGLE
    assert info.value.params["allowed"] == ALLOWED_ANGLES_TEXT
    assert rotations == before
    with pytest.raises(InvalidAngleError):
        normalize_angle(angle)