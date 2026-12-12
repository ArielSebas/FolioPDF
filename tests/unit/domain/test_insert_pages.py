from __future__ import annotations

import dataclasses

import pytest

from domain.config import DEFAULT_MAX_PAGES
from domain.errors import (
    InvalidPageInputError,
    InvalidTotalPages,
    LimitExceededError,
    NoPagesSelectedError,
    PageOutOfBounds,
)
from domain.file_policy import LIMIT_KIND_PAGES
from domain.insert_pages import (
    InsertPlacement,
    InsertPlan,
    MultiInsertPlan,
    build_insert_plan,
    build_multi_insert_plan,
    resolve_insert_index,
)


def test_there_are_exactly_four_placements() -> None:
    assert [p.name for p in InsertPlacement] == ["BEGINNING", "BEFORE_PAGE", "AFTER_PAGE", "END"]


@pytest.mark.parametrize("base_pages", [1, 5, 2000])
def test_beginning_and_end_ignore_the_reference(base_pages: int) -> None:
    assert resolve_insert_index(InsertPlacement.BEGINNING, base_pages) == 0
    assert resolve_insert_index(InsertPlacement.END, base_pages) == base_pages
    assert resolve_insert_index(InsertPlacement.BEGINNING, base_pages, 99) == 0
    assert resolve_insert_index(InsertPlacement.END, base_pages, None) == base_pages


@pytest.mark.parametrize(
    ("reference", "before", "after"), [(1, 0, 1), (3, 2, 3), (5, 4, 5)]
)
def test_before_and_after_a_reference_page(reference: int, before: int, after: int) -> None:
    assert resolve_insert_index(InsertPlacement.BEFORE_PAGE, 5, reference) == before
    assert resolve_insert_index(InsertPlacement.AFTER_PAGE, 5, reference) == after


@pytest.mark.parametrize("placement", [InsertPlacement.BEFORE_PAGE, InsertPlacement.AFTER_PAGE])
@pytest.mark.parametrize("reference", [0, -1, 6, 100])
def test_a_reference_outside_the_document_is_out_of_bounds(
    placement: InsertPlacement, reference: int
) -> None:
    with pytest.raises(PageOutOfBounds) as info:
        resolve_insert_index(placement, 5, reference)
    assert (info.value.page, info.value.total) == (reference, 5)


@pytest.mark.parametrize("placement", [InsertPlacement.BEFORE_PAGE, InsertPlacement.AFTER_PAGE])
@pytest.mark.parametrize("reference", [None, True, False, 2.0, "2"])
def test_a_missing_or_non_plain_integer_reference_is_an_invalid_page_input(
    placement: InsertPlacement, reference: object
) -> None:
    with pytest.raises(InvalidPageInputError) as info:
        resolve_insert_index(placement, 5, reference)  # type: ignore[arg-type]
    assert info.value.params == {"minimum": 1, "maximum": 5}


@pytest.mark.parametrize("placement", list(InsertPlacement))
@pytest.mark.parametrize("base_pages", [0, -3])
def test_a_base_without_pages_is_invalid_for_every_placement(
    placement: InsertPlacement, base_pages: int
) -> None:
    with pytest.raises(InvalidTotalPages) as info:
        resolve_insert_index(placement, base_pages, 1)
    assert info.value.total == base_pages


def test_the_plan_counts_the_expected_pages() -> None:
    plan = build_insert_plan(InsertPlacement.AFTER_PAGE, 5, 3, reference_page=2)
    assert plan == InsertPlan(insert_at=2, base_pages=5, inserted_pages=3, expected_pages=8)


def test_the_plan_is_immutable() -> None:
    plan = build_insert_plan(InsertPlacement.END, 5, 1)
    with pytest.raises(dataclasses.FrozenInstanceError):
        plan.insert_at = 0  # type: ignore[misc]


@pytest.mark.parametrize("inserted", [0, -1])
def test_nothing_to_insert_is_rejected(inserted: int) -> None:
    with pytest.raises(NoPagesSelectedError):
        build_insert_plan(InsertPlacement.END, 5, inserted)


def test_the_plan_allows_exactly_the_maximum_and_rejects_one_more() -> None:
    assert build_insert_plan(InsertPlacement.END, 8, 2, max_pages=10).expected_pages == 10
    with pytest.raises(LimitExceededError) as info:
        build_insert_plan(InsertPlacement.END, 8, 3, max_pages=10, target_name="salida.pdf")
    assert (info.value.name, info.value.kind, info.value.limit) == ("salida.pdf", LIMIT_KIND_PAGES, 10)


def test_the_default_maximum_is_the_application_maximum() -> None:
    assert build_insert_plan(InsertPlacement.END, DEFAULT_MAX_PAGES - 1, 1).expected_pages == DEFAULT_MAX_PAGES
    with pytest.raises(LimitExceededError):
        build_insert_plan(InsertPlacement.END, DEFAULT_MAX_PAGES, 1)


def test_the_plan_validates_the_position_too() -> None:
    with pytest.raises(PageOutOfBounds):
        build_insert_plan(InsertPlacement.BEFORE_PAGE, 5, 1, reference_page=9)
    with pytest.raises(InvalidTotalPages):
        build_insert_plan(InsertPlacement.END, 0, 1)


# -- varias posiciones en una sola operación ----------------------------------------------------------

AFTER = InsertPlacement.AFTER_PAGE
BEFORE = InsertPlacement.BEFORE_PAGE


def test_every_entry_is_resolved_against_the_original_base() -> None:
    plan = build_multi_insert_plan(
        [(AFTER, 2), (AFTER, 4), (InsertPlacement.BEGINNING, None), (InsertPlacement.END, None)],
        [3, 1, 2, 1],
        base_pages=5,
    )
    assert plan == MultiInsertPlan(
        base_pages=5, slot_indices=(2, 4, 0, 5), inserted_pages=7, expected_pages=12
    )


def test_two_entries_can_share_a_slot_and_a_single_entry_matches_the_simple_plan() -> None:
    plan = build_multi_insert_plan([(AFTER, 3), (BEFORE, 4)], [1, 2], base_pages=6)
    assert plan.slot_indices == (3, 3)  # «después de la 3» y «antes de la 4» son el mismo hueco
    single = build_insert_plan(AFTER, 6, 2, reference_page=3)
    multi = build_multi_insert_plan([(AFTER, 3)], [2], 6)
    assert (multi.slot_indices, multi.expected_pages) == ((single.insert_at,), single.expected_pages)


def test_the_multi_plan_is_immutable() -> None:
    plan = build_multi_insert_plan([(InsertPlacement.END, None)], [1], 3)
    with pytest.raises(dataclasses.FrozenInstanceError):
        plan.expected_pages = 0  # type: ignore[misc]


def test_each_entry_validates_its_own_reference() -> None:
    with pytest.raises(PageOutOfBounds) as info:
        build_multi_insert_plan([(AFTER, 2), (BEFORE, 9)], [1, 1], base_pages=5)
    assert (info.value.page, info.value.total) == (9, 5)
    with pytest.raises(InvalidPageInputError):
        build_multi_insert_plan([(AFTER, 2), (AFTER, None)], [1, 1], base_pages=5)
    with pytest.raises(PageOutOfBounds):
        build_multi_insert_plan([(BEFORE, 0)], [1], base_pages=5)


def test_a_multi_plan_without_entries_or_pages_is_rejected() -> None:
    with pytest.raises(NoPagesSelectedError):
        build_multi_insert_plan([], [], base_pages=5)
    with pytest.raises(NoPagesSelectedError):
        build_multi_insert_plan([(AFTER, 1), (AFTER, 2)], [2, 0], base_pages=5)
    with pytest.raises(NoPagesSelectedError):
        build_multi_insert_plan([(AFTER, 1)], [-1], base_pages=5)


def test_mismatched_lengths_are_a_programming_error() -> None:
    with pytest.raises(ValueError):
        build_multi_insert_plan([(AFTER, 1), (AFTER, 2)], [1], base_pages=5)
    with pytest.raises(ValueError):
        build_multi_insert_plan([], [1], base_pages=5)


@pytest.mark.parametrize("base_pages", [0, -2])
def test_a_multi_plan_needs_a_base_with_pages(base_pages: int) -> None:
    with pytest.raises(InvalidTotalPages):
        build_multi_insert_plan([(InsertPlacement.END, None)], [1], base_pages)


def test_the_multi_plan_adds_up_every_entry_against_max_pages() -> None:
    entries = [(AFTER, 1), (AFTER, 2), (InsertPlacement.END, None)]
    assert build_multi_insert_plan(entries, [2, 2, 2], 4, max_pages=10).expected_pages == 10
    with pytest.raises(LimitExceededError) as info:
        build_multi_insert_plan(entries, [2, 2, 3], 4, max_pages=10, target_name="salida.pdf")
    assert (info.value.name, info.value.kind, info.value.limit) == ("salida.pdf", LIMIT_KIND_PAGES, 10)
