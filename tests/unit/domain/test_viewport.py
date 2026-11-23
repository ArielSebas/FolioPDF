from __future__ import annotations

import pytest
from pydantic import ValidationError

from domain.config import ZoomConfig
from domain.viewport import (
    PageLayout,
    ZoomLevel,
    clamp_zoom,
    fit_width_zoom,
    visible_window,
    zoom_in,
    zoom_out,
)

CFG = ZoomConfig()  # 25 %, 400 %, paso 10 %


def z(centi: int) -> ZoomLevel:
    return ZoomLevel(centi_percent=centi)


def test_window_adds_the_buffer_on_both_sides() -> None:
    assert list(visible_window(10, 12, 100, 2)) == [8, 9, 10, 11, 12, 13, 14]


def test_window_at_the_first_page_has_no_previous_buffer() -> None:
    assert list(visible_window(0, 0, 100, 2)) == [0, 1, 2]


def test_window_at_the_last_page_has_no_next_buffer() -> None:
    assert list(visible_window(99, 99, 100, 2)) == [97, 98, 99]


def test_window_is_limited_to_a_short_document() -> None:
    assert list(visible_window(0, 0, 1, 2)) == [0]
    assert list(visible_window(0, 1, 2, 5)) == [0, 1]


def test_window_with_zero_buffer_and_thumbnail_buffer() -> None:
    assert list(visible_window(3, 4, 10, 0)) == [3, 4]
    assert list(visible_window(20, 22, 100, 5)) == list(range(15, 28))


@pytest.mark.parametrize(
    "args",
    [(0, 0, 0, 2), (-1, 0, 5, 2), (3, 2, 5, 2), (0, 5, 5, 2), (0, 0, 5, -1)],
)
def test_window_rejects_invalid_arguments(args: tuple[int, int, int, int]) -> None:
    with pytest.raises(ValueError):
        visible_window(*args)


def test_zoom_level_is_hashable_immutable_and_positive() -> None:
    assert {z(10_000), z(10_000)} == {z(10_000)}
    assert z(10_000).scale == 1.0
    assert z(2_500).scale == 0.25
    with pytest.raises(ValidationError):
        z(0)
    with pytest.raises(ValidationError):
        z(-5)
    with pytest.raises(ValidationError):
        z(10_000).centi_percent = 5


def test_clamp_zoom() -> None:
    assert clamp_zoom(z(1_000), CFG) == z(2_500)
    assert clamp_zoom(z(50_000), CFG) == z(40_000)
    assert clamp_zoom(z(10_000), CFG) == z(10_000)
    assert clamp_zoom(z(2_500), CFG) == z(2_500)


def test_zoom_steps_by_one_step() -> None:
    assert zoom_in(z(10_000), CFG) == z(11_000)
    assert zoom_out(z(10_000), CFG) == z(9_000)


def test_zoom_does_not_leave_the_limits() -> None:
    assert zoom_in(z(40_000), CFG) == z(40_000)
    assert zoom_in(z(39_500), CFG) == z(40_000)
    assert zoom_out(z(2_500), CFG) == z(2_500)
    assert zoom_out(z(3_000), CFG) == z(2_500)


def test_invalid_zoom_config_uses_the_defaults_for_stepping() -> None:
    cfg = ZoomConfig.model_validate({"min_centi_percent": 9, "max_centi_percent": 1})
    assert zoom_in(z(10_000), cfg) == z(11_000)
    assert zoom_in(z(40_000), cfg) == z(40_000)


def test_fit_width_matches_the_available_width() -> None:
    zoom = fit_width_zoom(600, 900, CFG)  # 900 / 600 = 150 %
    assert zoom == z(15_000)
    assert abs(600 * zoom.scale - 900) <= 1


def test_fit_width_is_clamped_to_the_maximum_zoom() -> None:
    assert fit_width_zoom(100, 10_000, CFG) == z(40_000)


def test_fit_width_is_clamped_to_the_minimum_zoom() -> None:
    assert fit_width_zoom(5_000, 100, CFG) == z(2_500)


def test_fit_width_rounds_to_the_nearest_hundredth_of_a_percent() -> None:
    zoom = fit_width_zoom(595, 800, CFG)
    assert zoom == z(13_445)
    assert abs(595 * zoom.scale - 800) <= 1


@pytest.mark.parametrize("args", [(0, 100), (-1, 100), (float("inf"), 100), (600, 0)])
def test_fit_width_rejects_invalid_input(args: tuple[float, int]) -> None:
    with pytest.raises(ValueError):
        fit_width_zoom(*args, CFG)


def test_layout_offsets_and_total_height() -> None:
    layout = PageLayout((100, 200, 50), gap_px=10)
    assert layout.tops == (0, 110, 320)
    assert layout.total_height_px == 370


@pytest.mark.parametrize(
    "scroll,height,expected",
    [
        (0, 50, (0, 0)),
        (0, 100, (0, 0)),
        (0, 101, (0, 0)),  # el espacio entre páginas pertenece a la página anterior
        (0, 111, (0, 1)),
        (99, 2, (0, 0)),
        (105, 10, (0, 1)),
        (110, 1, (1, 1)),
        (300, 100, (1, 2)),
        (320, 1000, (2, 2)),
        (-50, 60, (0, 0)),  # desplazamiento negativo
        (5000, 100, (2, 2)),  # más allá del final
    ],
)
def test_layout_visible_range(scroll: int, height: int, expected: tuple[int, int]) -> None:
    layout = PageLayout((100, 200, 50), gap_px=10)
    assert layout.visible_range(scroll, height) == expected


def test_layout_validation() -> None:
    for args in [((), 0), ((0,), 0), ((10,), -1)]:
        with pytest.raises(ValueError):
            PageLayout(*args)
    with pytest.raises(ValueError):
        PageLayout((10,)).visible_range(0, 0)


def test_layout_feeds_the_window() -> None:
    layout = PageLayout((100,) * 50)
    first, last = layout.visible_range(2_000, 250)
    assert (first, last) == (20, 22)
    assert list(visible_window(first, last, 50, 2)) == [18, 19, 20, 21, 22, 23, 24]