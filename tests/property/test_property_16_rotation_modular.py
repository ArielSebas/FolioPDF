"""Property 16: Rotación con normalización modular.

**Validates: Requirements 4.1, 4.2, 4.5, 4.6**
"""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from domain.operations import build_rotate_plan
from domain.page_range import format_page_ranges
from domain.rotation import ALLOWED_ROTATIONS, apply_rotation, normalize_angle

ANGLES = st.integers(-100_000, 100_000).map(lambda k: k * 90)
ROTATIONS = st.sampled_from([0, 90, 180, 270])


@given(angle=ANGLES, current=ROTATIONS)
def test_property_16_apply_rotation_is_modular(angle: int, current: int) -> None:
    result = apply_rotation(current, angle)
    assert result in ALLOWED_ROTATIONS
    assert result == (current + angle) % 360
    assert normalize_angle(angle) in ALLOWED_ROTATIONS


@given(k=st.integers(-1_000, 1_000), current=ROTATIONS)
def test_property_16_zero_and_full_turns_keep_the_rotation(k: int, current: int) -> None:
    assert apply_rotation(current, 360 * k) == current


def test_property_16_minus_90_is_270() -> None:
    assert normalize_angle(-90) == 270


@st.composite
def rotate_case(draw: st.DrawFn) -> tuple[int, list[int], list[int] | None]:
    angle = draw(ANGLES)
    rotations = draw(st.lists(ROTATIONS, min_size=1, max_size=300))
    if draw(st.booleans()):
        return angle, rotations, None
    selected = sorted(draw(st.sets(st.integers(0, len(rotations) - 1), min_size=1)))
    return angle, rotations, selected


@given(case=rotate_case())
def test_property_16_plan_rotates_only_the_selected_pages(
    case: tuple[int, list[int], list[int] | None],
) -> None:
    angle, rotations, selected = case
    total = len(rotations)
    text = None if selected is None else format_page_ranges(selected, total)

    plan = build_rotate_plan(angle, text, rotations)

    affected = list(range(total)) if selected is None else selected
    assert sorted(plan.new_rotations) == affected  # sin rango = todas las páginas
    for index in affected:
        assert plan.new_rotations[index] == (rotations[index] + angle) % 360
        assert plan.new_rotations[index] in ALLOWED_ROTATIONS
    # Las páginas fuera del rango conservan su rotación al aplicar el plan.
    final = [plan.new_rotations.get(i, rotations[i]) for i in range(total)]
    assert all(final[i] == rotations[i] for i in range(total) if i not in affected)