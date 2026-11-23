from __future__ import annotations

import pytest
from pydantic import ValidationError

from domain.ocr_geometry import BoundingBox, px_to_pt, pt_to_px


def test_300_dpi_pixels_to_points() -> None:
    box = BoundingBox(left=300, top=150, right=600, bottom=900)
    assert px_to_pt(box, 300) == BoundingBox(left=72, top=36, right=144, bottom=216)


def test_96_dpi_pixels_to_points() -> None:
    box = px_to_pt(BoundingBox(left=96, top=0, right=192, bottom=48), 96)
    assert (box.left, box.right, box.bottom) == (72, 144, 36)


def test_points_to_pixels_at_150_dpi() -> None:
    box = pt_to_px(BoundingBox(left=72, top=0, right=144, bottom=36), 150)
    assert (box.left, box.right, box.bottom) == (150, 300, 75)


@pytest.mark.parametrize("dpi", [0, -300, 72, 200, 301])
def test_unsupported_dpi_is_rejected(dpi: int) -> None:
    box = BoundingBox(left=0, top=0, right=1, bottom=1)
    with pytest.raises(ValueError):
        px_to_pt(box, dpi)
    with pytest.raises(ValueError):
        pt_to_px(box, dpi)


def test_bounding_box_is_immutable_and_finite() -> None:
    box = BoundingBox(left=0, top=0, right=1, bottom=1)
    with pytest.raises(ValidationError):
        box.left = 5
    with pytest.raises(ValidationError):
        BoundingBox(left=float("nan"), top=0, right=1, bottom=1)