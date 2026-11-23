"""Estrategias de Hypothesis compartidas por las pruebas de propiedad de rangos."""

from __future__ import annotations

from hypothesis import strategies as st

BLANKS = st.text(alphabet=" \t", max_size=3)

Item = tuple[int, int]


@st.composite
def items_within(draw: st.DrawFn, total: int, min_size: int = 1, max_size: int = 8) -> list[Item]:
    """Items ``(inicio, fin)`` con 1 <= inicio <= fin <= total; pueden solaparse y repetirse."""
    count = draw(st.integers(min_value=min_size, max_value=max_size))
    items: list[Item] = []
    for _ in range(count):
        start = draw(st.integers(min_value=1, max_value=total))
        span = draw(st.one_of(st.integers(0, 60), st.integers(0, 5_000)))
        items.append((start, min(total, start + span)))
    return items


@st.composite
def totals_and_items(draw: st.DrawFn) -> tuple[int, list[Item]]:
    """Devuelve ``(total, items)`` con total en [1, 100000] e items válidos para ese total."""
    total = draw(st.integers(min_value=1, max_value=100_000))
    return total, draw(items_within(total))

def compact_text(items: list[Item]) -> str:
    """Texto sin espacios; los items de una sola página se escriben como "n"."""
    return ",".join(str(a) if a == b else f"{a}-{b}" for a, b in items)


def expected_indices(items: list[Item]) -> list[int]:
    pages: set[int] = set()
    for start, end in items:
        pages.update(range(start - 1, end))
    return sorted(pages)
