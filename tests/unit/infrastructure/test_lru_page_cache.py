from __future__ import annotations

import pytest

from infrastructure.cache.lru_page_cache import LruPageCache, validated_capacity


def test_evicts_least_recently_used() -> None:
    cache: LruPageCache[tuple[int, int], str] = LruPageCache(5)
    for page in range(5):
        cache.put((page, 100), f"p{page}")
    cache.put((5, 100), "p5")
    assert len(cache) == 5
    assert cache.get((0, 100)) is None
    assert cache.keys_in_lru_order() == [(1, 100), (2, 100), (3, 100), (4, 100), (5, 100)]


def test_hit_marks_entry_as_most_recent() -> None:
    cache: LruPageCache[tuple[int, int], str] = LruPageCache(5)
    for page in range(5):
        cache.put((page, 100), f"p{page}")
    assert cache.get((0, 100)) == "p0"
    cache.put((5, 100), "p5")
    assert cache.get((0, 100)) == "p0"
    assert cache.get((1, 100)) is None


def test_put_existing_key_replaces_value_and_refreshes() -> None:
    cache: LruPageCache[tuple[int, int], str] = LruPageCache(5)
    for page in range(5):
        cache.put((page, 100), f"p{page}")
    cache.put((0, 100), "nuevo")
    cache.put((5, 100), "p5")
    assert len(cache) == 5
    assert cache.get((0, 100)) == "nuevo"
    assert cache.get((1, 100)) is None


def test_miss_returns_none() -> None:
    assert LruPageCache[tuple[int, int], str]().get((0, 100)) is None


def test_default_capacity_is_20_when_absent() -> None:
    cache: LruPageCache[tuple[int, int], int] = LruPageCache()
    assert cache.capacity == 20
    for page in range(30):
        cache.put((page, 100), page)
    assert len(cache) == 20


@pytest.mark.parametrize("value", [5, 20, 123, 200])
def test_valid_capacity_is_kept(value: int) -> None:
    assert validated_capacity(value) == value
    assert LruPageCache[tuple[int, int], int](value).capacity == value


@pytest.mark.parametrize("value", [None, 0, -1, 4, 201, 10_000, 7.5, "50", True, [10]])
def test_invalid_capacity_falls_back_to_20(value: object) -> None:
    assert LruPageCache[tuple[int, int], int](value).capacity == 20


def test_invalidate_except_keeps_only_given_zoom() -> None:
    cache: LruPageCache[tuple[int, int], str] = LruPageCache(10)
    cache.put((0, 100), "a")
    cache.put((1, 150), "b")
    cache.put((2, 100), "c")
    cache.put((3, 200), "d")
    cache.invalidate_except(100)
    assert cache.keys_in_lru_order() == [(0, 100), (2, 100)]
    assert cache.get((1, 150)) is None


def test_invalidate_except_unknown_zoom_empties_cache() -> None:
    cache: LruPageCache[tuple[int, int], str] = LruPageCache(10)
    cache.put((0, 100), "a")
    cache.invalidate_except(999)
    assert len(cache) == 0


def test_clear_removes_everything_and_cache_stays_usable() -> None:
    cache: LruPageCache[tuple[int, int], str] = LruPageCache(10)
    cache.put((0, 100), "a")
    cache.put((1, 100), "b")
    cache.clear()
    assert len(cache) == 0
    assert cache.get((0, 100)) is None
    cache.put((2, 100), "c")
    assert cache.get((2, 100)) == "c"
