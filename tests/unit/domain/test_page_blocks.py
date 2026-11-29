"""Bloques ordenados de páginas: reordenar, mover entre bloques y validar índices."""
from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from domain.errors import EmptyRange, PageOutOfBounds
from domain.operations import build_extract_plan, build_split_plan
from domain.page_blocks import (
    build_extract_plan_from_pages,
    build_split_plan_from_blocks,
    move_page_between_blocks,
    reorder_blocks,
    reorder_page_in_block,
    validate_page_blocks,
    validate_page_sequence,
)

BLOCKS = ((0, 1, 2), (5, 6), (9,))


@pytest.mark.parametrize(
    ("position", "insert_before", "expected"),
    [
        (0, 3, (1, 2, 0)),
        (2, 0, (2, 0, 1)),
        (1, 1, (0, 1, 2)),  # soltar justo donde estaba no cambia nada
        (1, 2, (0, 1, 2)),
        (0, 2, (1, 0, 2)),
    ],
)
def test_reorder_page_in_block_uses_insertion_slots(
    position: int, insert_before: int, expected: tuple[int, ...]
) -> None:
    result = reorder_page_in_block(BLOCKS, 0, position, insert_before)
    assert result[0] == expected
    assert result[1:] == BLOCKS[1:]


def test_reorder_page_does_not_require_ascending_or_contiguous_order() -> None:
    result = reorder_page_in_block(((6, 1, 3),), 0, 2, 0)
    assert result == ((3, 6, 1),)


def test_move_page_between_blocks_inserts_at_the_chosen_slot() -> None:
    result = move_page_between_blocks(BLOCKS, 0, 1, 1, 1)
    assert result == ((0, 2), (5, 1, 6), (9,))


def test_move_page_to_the_end_and_start_of_another_block() -> None:
    assert move_page_between_blocks(BLOCKS, 0, 0, 1, 2) == ((1, 2), (5, 6, 0), (9,))
    assert move_page_between_blocks(BLOCKS, 0, 2, 1, 0) == ((0, 1), (2, 5, 6), (9,))


def test_empty_source_block_is_removed_automatically() -> None:
    result = move_page_between_blocks(BLOCKS, 2, 0, 0, 3)
    assert result == ((0, 1, 2, 9), (5, 6))
    assert all(result)


def test_empty_block_in_the_middle_is_removed_and_order_is_kept() -> None:
    result = move_page_between_blocks(((1,), (2,), (3,)), 1, 0, 2, 0)
    assert result == ((1,), (2, 3))


def test_move_page_within_the_same_block_is_a_reorder() -> None:
    assert move_page_between_blocks(BLOCKS, 0, 0, 0, 3) == reorder_page_in_block(BLOCKS, 0, 0, 3)


@pytest.mark.parametrize(
    ("block", "insert_before", "expected"),
    [
        (0, 3, ((5, 6), (9,), (0, 1, 2))),
        (2, 0, ((9,), (0, 1, 2), (5, 6))),
        (1, 0, ((5, 6), (0, 1, 2), (9,))),
        (1, 3, ((0, 1, 2), (9,), (5, 6))),
        (1, 1, BLOCKS),
        (1, 2, BLOCKS),
    ],
)
def test_reorder_blocks_moves_the_whole_block(
    block: int, insert_before: int, expected: tuple[tuple[int, ...], ...]
) -> None:
    assert reorder_blocks(BLOCKS, block, insert_before) == expected


def test_functions_do_not_mutate_their_input() -> None:
    original = [[0, 1, 2], [5, 6]]
    reorder_page_in_block(original, 0, 0, 3)
    move_page_between_blocks(original, 0, 0, 1, 0)
    reorder_blocks(original, 0, 2)
    assert original == [[0, 1, 2], [5, 6]]


@pytest.mark.parametrize(
    "call",
    [
        lambda: reorder_page_in_block(BLOCKS, 3, 0, 0),
        lambda: reorder_page_in_block(BLOCKS, 0, 3, 0),
        lambda: reorder_page_in_block(BLOCKS, 0, 0, 4),
        lambda: move_page_between_blocks(BLOCKS, 0, 0, 3, 0),
        lambda: move_page_between_blocks(BLOCKS, 0, 0, 1, 3),
        lambda: move_page_between_blocks(BLOCKS, -1, 0, 1, 0),
        lambda: reorder_blocks(BLOCKS, 3, 0),
        lambda: reorder_blocks(BLOCKS, 0, 4),
    ],
)
def test_structural_indexes_out_of_range_are_rejected(call: object) -> None:
    with pytest.raises(IndexError):
        call()  # type: ignore[operator]


def test_validate_sequence_keeps_the_exact_order() -> None:
    assert validate_page_sequence([6, 1, 3], 10) == (6, 1, 3)


@pytest.mark.parametrize("pages", [[10], [-1], [0, 3, 99]])
def test_validate_sequence_rejects_pages_outside_the_document(pages: list[int]) -> None:
    with pytest.raises(PageOutOfBounds):
        validate_page_sequence(pages, 10)


def test_out_of_bounds_error_reports_the_human_page_number() -> None:
    with pytest.raises(PageOutOfBounds) as error:
        validate_page_sequence([0, 10], 10)
    assert (error.value.page, error.value.total) == (11, 10)


def test_validate_requires_at_least_one_page_and_one_block() -> None:
    with pytest.raises(EmptyRange):
        validate_page_sequence([], 5)
    with pytest.raises(EmptyRange):
        validate_page_blocks([], 5)
    with pytest.raises(EmptyRange):
        validate_page_blocks([[0], []], 5)
    with pytest.raises(PageOutOfBounds):
        validate_page_blocks([[0], [5]], 5)


def test_plans_from_explicit_order_do_not_sort() -> None:
    assert build_extract_plan_from_pages([6, 1, 3], 10).indices == (6, 1, 3)
    assert build_split_plan_from_blocks([[4, 0], [2]], 5).groups == ((4, 0), (2,))


def test_untouched_plan_matches_the_range_based_plan() -> None:
    texts = ["1-3", "5", "2,4-5"]
    initial = build_split_plan(texts, 10)
    assert build_split_plan_from_blocks(initial.groups, 10) == initial
    extract = build_extract_plan("5, 1-2, 2", 10)
    assert build_extract_plan_from_pages(extract.indices, 10) == extract


_blocks = st.lists(
    st.lists(st.integers(0, 50), min_size=1, max_size=6), min_size=1, max_size=5
)


@given(_blocks, st.data())
def test_moves_preserve_every_page_and_never_leave_empty_blocks(
    blocks: list[list[int]], data: st.DataObject
) -> None:
    source = data.draw(st.integers(0, len(blocks) - 1))
    position = data.draw(st.integers(0, len(blocks[source]) - 1))
    target = data.draw(st.integers(0, len(blocks) - 1))
    insert = data.draw(st.integers(0, len(blocks[target])))
    result = move_page_between_blocks(blocks, source, position, target, insert)
    assert all(result)
    assert sorted(page for block in result for page in block) == sorted(
        page for block in blocks for page in block
    )
    order = data.draw(st.integers(0, len(blocks)))
    swapped = reorder_blocks(blocks, source, order)
    assert sorted(swapped) == sorted(tuple(block) for block in blocks)


# -- Varias páginas a la vez ----------------------------------------------------------------------------

from domain.page_blocks import (  # noqa: E402
    move_pages_between_blocks,
    move_pages_to_new_block,
    reorder_pages_in_block,
)

MANY = ((0, 1, 2, 3, 4), (7, 8), (9,))


@pytest.mark.parametrize(
    ("positions", "insert_before", "expected"),
    [
        ([1, 2], 5, (0, 3, 4, 1, 2)),  # contiguas, al final
        ([3, 4], 0, (3, 4, 0, 1, 2)),
        ([0, 2, 4], 2, (1, 0, 2, 4, 3)),  # no contiguas: se juntan en su orden relativo
        ([4, 0], 3, (1, 2, 0, 4, 3)),  # el orden en que se pidan no importa
        ([1, 2], 2, (0, 1, 2, 3, 4)),  # soltar dentro de la propia selección
        ([], 3, (0, 1, 2, 3, 4)),
    ],
)
def test_reorder_several_pages_in_a_block(
    positions: list[int], insert_before: int, expected: tuple[int, ...]
) -> None:
    result = reorder_pages_in_block(MANY, 0, positions, insert_before)
    assert result[0] == expected and result[1:] == MANY[1:]


def test_one_page_function_matches_the_several_pages_function() -> None:
    assert reorder_pages_in_block(MANY, 0, [1], 4) == reorder_page_in_block(MANY, 0, 1, 4)
    assert move_pages_between_blocks(MANY, 0, [2], 1, 1) == move_page_between_blocks(MANY, 0, 2, 1, 1)


def test_move_contiguous_and_non_contiguous_pages_between_blocks() -> None:
    assert move_pages_between_blocks(MANY, 0, [1, 2], 1, 1) == ((0, 3, 4), (7, 1, 2, 8), (9,))
    assert move_pages_between_blocks(MANY, 0, [4, 0, 2], 1, 2) == ((1, 3), (7, 8, 0, 2, 4), (9,))
    assert move_pages_between_blocks(MANY, 0, [0, 3], 2, 0) == ((1, 2, 4), (7, 8), (0, 3, 9))


def test_moving_every_page_of_a_block_removes_it() -> None:
    result = move_pages_between_blocks(MANY, 1, [1, 0], 0, 5)
    assert result == ((0, 1, 2, 3, 4, 7, 8), (9,))
    assert move_pages_between_blocks(MANY, 0, [0, 1, 2, 3, 4], 2, 0) == ((7, 8), (0, 1, 2, 3, 4, 9))


def test_move_pages_between_blocks_same_block_reorders() -> None:
    assert move_pages_between_blocks(MANY, 0, [0, 1], 0, 5) == reorder_pages_in_block(MANY, 0, [0, 1], 5)


def test_move_pages_to_a_new_block_keeps_the_source_and_relative_order() -> None:
    assert move_pages_to_new_block(MANY, 0, [3, 1]) == ((0, 2, 4), (7, 8), (9,), (1, 3))
    assert move_pages_to_new_block(MANY, 1, [1]) == ((0, 1, 2, 3, 4), (7,), (9,), (8,))


def test_move_all_pages_to_a_new_block_never_leaves_empty_or_duplicate_blocks() -> None:
    assert move_pages_to_new_block(((0, 1),), 0, [0, 1]) == ((0, 1),)  # único bloque
    assert move_pages_to_new_block(MANY, 2, [0]) == MANY  # ya era el último
    assert move_pages_to_new_block(MANY, 1, [0, 1]) == ((0, 1, 2, 3, 4), (9,), (7, 8))
    assert move_pages_to_new_block(MANY, 0, []) == MANY


@pytest.mark.parametrize(
    "call",
    [
        lambda: reorder_pages_in_block(MANY, 0, [5], 0),
        lambda: reorder_pages_in_block(MANY, 0, [-1], 0),
        lambda: reorder_pages_in_block(MANY, 3, [0], 0),
        lambda: move_pages_between_blocks(MANY, 0, [0, 9], 1, 0),
        lambda: move_pages_between_blocks(MANY, 0, [0], 1, 3),
        lambda: move_pages_between_blocks(MANY, 0, [0], 5, 0),
        lambda: move_pages_to_new_block(MANY, 0, [5]),
        lambda: move_pages_to_new_block(MANY, 4, [0]),
    ],
)
def test_several_pages_functions_reject_bad_indexes(call: object) -> None:
    with pytest.raises(IndexError):
        call()  # type: ignore[operator]


@given(_blocks, st.data())
def test_several_pages_moves_preserve_every_page_and_never_leave_empty_blocks(
    blocks: list[list[int]], data: st.DataObject
) -> None:
    source = data.draw(st.integers(0, len(blocks) - 1))
    positions = data.draw(st.lists(st.integers(0, len(blocks[source]) - 1), max_size=6))
    target = data.draw(st.integers(0, len(blocks) - 1))
    insert = data.draw(st.integers(0, len(blocks[target])))
    everything = sorted(page for block in blocks for page in block)
    for result in (
        move_pages_between_blocks(blocks, source, positions, target, insert),
        move_pages_to_new_block(blocks, source, positions),
    ):
        assert all(result)
        assert sorted(page for block in result for page in block) == everything
