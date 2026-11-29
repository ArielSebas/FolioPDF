"""``move_block``: mover varios elementos juntos conservando su orden relativo."""
from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from domain.operations import move_block

ITEMS = ["a", "b", "c", "d", "e"]


@pytest.mark.parametrize(
    ("rows", "insert_before", "expected"),
    [
        ([0, 2], 5, ["b", "d", "e", "a", "c"]),
        ([2, 4], 0, ["c", "e", "a", "b", "d"]),
        ([0, 4], 3, ["b", "c", "a", "e", "d"]),
        ([1, 2], 2, ["a", "b", "c", "d", "e"]),
        ([3], 1, ["a", "d", "b", "c", "e"]),
        ([], 2, ITEMS),
        ([2, 0, 2], 5, ["b", "d", "e", "a", "c"]),  # orden y repetidos no importan
    ],
)
def test_move_block_examples(rows: list[int], insert_before: int, expected: list[str]) -> None:
    assert move_block(ITEMS, rows, insert_before) == expected


@pytest.mark.parametrize(("rows", "insert_before"), [([5], 0), ([-1], 0), ([0], 6), ([0], -1)])
def test_move_block_rejects_out_of_range(rows: list[int], insert_before: int) -> None:
    with pytest.raises(IndexError):
        move_block(ITEMS, rows, insert_before)


@given(st.data())
def test_move_block_is_a_permutation_that_keeps_the_block_contiguous_and_ordered(
    data: st.DataObject,
) -> None:
    size = data.draw(st.integers(1, 12))
    items = list(range(size))
    rows = data.draw(st.sets(st.integers(0, size - 1), min_size=1))
    insert_before = data.draw(st.integers(0, size))
    result = move_block(items, sorted(rows), insert_before)
    assert sorted(result) == items
    block = sorted(rows)
    start = result.index(block[0])
    assert result[start : start + len(block)] == block
    rest = [item for item in items if item not in rows]
    assert [item for item in result if item not in rows] == rest
