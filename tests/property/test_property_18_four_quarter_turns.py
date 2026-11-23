"""Property 18: Cuatro giros de 90° son la identidad.

**Validates: Requirements 4.8**
"""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from domain.rotation import apply_rotation


@given(current=st.sampled_from([0, 90, 180, 270]))
def test_property_18_four_quarter_turns_are_the_identity(current: int) -> None:
    rotation = current
    for _ in range(4):
        rotation = apply_rotation(rotation, 90)
    assert rotation == current