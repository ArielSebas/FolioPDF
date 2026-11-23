from __future__ import annotations

import pytest

from domain.errors import (
    CannotDeleteAllPagesError,
    EmptyRange,
    InvalidAngleError,
    InvalidMergeCountError,
    InvalidRangeSyntax,
    InvalidTotalPages,
    PageOutOfBounds,
)
from domain.operations import (
    build_delete_plan,
    build_extract_plan,
    build_merge_plan,
    build_rotate_plan,
    build_split_plan,
    move_item,
)


def test_extract_plan_is_sorted_and_deduplicated() -> None:
    assert build_extract_plan("5, 1-2, 2", 10).indices == (0, 1, 4)


def test_split_plan_has_one_group_per_range() -> None:
    plan = build_split_plan(["1-3", "5", "2,4-5"], 10)
    assert plan.groups == ((0, 1, 2), (4,), (1, 3, 4))


def test_split_plan_without_ranges_is_rejected() -> None:
    with pytest.raises(EmptyRange):
        build_split_plan([], 10)


def test_split_plan_invalid_range_reports_the_total() -> None:
    with pytest.raises(PageOutOfBounds) as info:
        build_split_plan(["1-3", "11"], 10)
    assert info.value.total == 10


def test_delete_plan_keeps_remaining_pages_in_order() -> None:
    plan = build_delete_plan("2,4-5", 6)
    assert plan.removed == (1, 3, 4)
    assert plan.kept == (0, 2, 5)


def test_delete_plan_rejects_deleting_every_page() -> None:
    with pytest.raises(CannotDeleteAllPagesError):
        build_delete_plan("1-5", 5)
    with pytest.raises(CannotDeleteAllPagesError):
        build_delete_plan("1", 1)


def test_delete_plan_allows_leaving_one_page() -> None:
    assert build_delete_plan("1-4", 5).kept == (4,)


@pytest.mark.parametrize("text", ["", "x", "6"])
def test_invalid_ranges_fail_in_every_plan(text: str) -> None:
    for build in (build_extract_plan, build_delete_plan):
        with pytest.raises((EmptyRange, InvalidRangeSyntax, PageOutOfBounds)):
            build(text, 5)


def test_rotate_plan_rotates_only_the_range() -> None:
    plan = build_rotate_plan(90, "2-3", [0, 90, 270, 180])
    assert dict(plan.new_rotations) == {1: 180, 2: 0}


def test_rotate_plan_without_range_rotates_every_page() -> None:
    plan = build_rotate_plan(-90, None, [0, 90, 180])
    assert dict(plan.new_rotations) == {0: 270, 1: 0, 2: 90}


@pytest.mark.parametrize("angle", [0, 360, -720])
def test_rotate_plan_with_zero_or_full_turns_keeps_rotations(angle: int) -> None:
    plan = build_rotate_plan(angle, None, [0, 90, 180, 270])
    assert dict(plan.new_rotations) == {0: 0, 1: 90, 2: 180, 3: 270}


@pytest.mark.parametrize("angle", [45, 90.5, "90", None])
def test_rotate_plan_rejects_invalid_angles(angle: object) -> None:
    with pytest.raises(InvalidAngleError):
        build_rotate_plan(angle, None, [0, 0])


def test_rotate_plan_rejects_invalid_range_and_blank_range() -> None:
    with pytest.raises(PageOutOfBounds):
        build_rotate_plan(90, "3", [0, 0])
    with pytest.raises(EmptyRange):
        build_rotate_plan(90, "", [0, 0])


def test_rotate_plan_without_pages_is_rejected() -> None:
    with pytest.raises(InvalidTotalPages):
        build_rotate_plan(90, None, [])


def test_rotate_plan_is_immutable() -> None:
    plan = build_rotate_plan(90, None, [0])
    with pytest.raises(TypeError):
        plan.new_rotations[0] = 5  # type: ignore[index]


def test_merge_plan_sums_pages_and_keeps_order() -> None:
    plan = build_merge_plan(["b.pdf", "a.pdf", "c.pdf"], [3, 10, 1])
    assert plan.sources == ("b.pdf", "a.pdf", "c.pdf")
    assert plan.expected_pages == 14


@pytest.mark.parametrize("count", [2, 50])
def test_merge_plan_accepts_the_limits(count: int) -> None:
    plan = build_merge_plan([str(i) for i in range(count)], [1] * count)
    assert plan.expected_pages == count


@pytest.mark.parametrize("count", [0, 1, 51])
def test_merge_plan_rejects_counts_outside_2_to_50(count: int) -> None:
    with pytest.raises(InvalidMergeCountError) as info:
        build_merge_plan([str(i) for i in range(count)], [1] * count)
    assert (info.value.count, info.value.minimum, info.value.maximum) == (count, 2, 50)


def test_merge_plan_honours_a_configured_maximum() -> None:
    with pytest.raises(InvalidMergeCountError):
        build_merge_plan(["a", "b", "c"], [1, 1, 1], max_files=2)


def test_merge_plan_rejects_documents_without_pages() -> None:
    with pytest.raises(InvalidTotalPages):
        build_merge_plan(["a", "b"], [1, 0])


def test_move_item_examples() -> None:
    items = ["a", "b", "c", "d"]
    assert move_item(items, 0, 2) == ["b", "c", "a", "d"]
    assert move_item(items, 3, 0) == ["d", "a", "b", "c"]
    assert move_item(items, 1, 1) == items
    assert items == ["a", "b", "c", "d"]  # no muta la entrada


def test_move_item_rejects_out_of_range_indices() -> None:
    with pytest.raises(IndexError):
        move_item(["a", "b"], 2, 0)
    with pytest.raises(IndexError):
        move_item(["a", "b"], 0, -1)
