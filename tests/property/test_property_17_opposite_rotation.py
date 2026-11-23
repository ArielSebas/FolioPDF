"""Property 17: Rotar y luego el ángulo opuesto restituye la rotación original.

**Validates: Requirements 4.7**
"""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from domain.rotation import apply_rotation


@given(
    angle=st.integers(-100_000, 100_000).map(lambda k: k * 90),
    current=st.sampled_from([0, 90, 180, 270]),
)
def test_property_17_rotating_and_then_the_opposite_restores_the_rotation(
    angle: int, current: int
) -> None:
    assert apply_rotation(apply_rotation(current, angle), -angle) == current