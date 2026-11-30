"""Numerar páginas y marca de agua con PyMuPDF real: texto vectorial, rotaciones, índice,
cancelación sin temporales y PDFs protegidos abiertos en la sesión."""
from __future__ import annotations

import math
import re
from pathlib import Path

import pymupdf
import pytest

from application.use_cases.add_page_numbers import PageNumbersRequest
from application.use_cases.add_watermark import WatermarkRequest
from domain.errors import OperationCancelledError
from domain.page_numbers import (
    PageNumberFormat,
    PageNumberOptions,
    PageNumberPosition,
    PageNumberScope,
)
from domain.security import Password
from domain.watermark import (
    WatermarkLayout,
    WatermarkOptions,
    WatermarkScope,
    WatermarkSize,
)
from tests.integration.conftest import ProgressRecorder, RealEnv, sha256
from tests.support.pdf_factory import (
    DEFAULT_PASSWORD,
    make_encrypted_pdf,
    make_mixed_size_pdf,
    make_rotated_pdf,
    make_text_pdf,
    page_marker,
)

pytestmark = pytest.mark.integration


def visual_words(page: pymupdf.Page, text: str) -> list[pymupdf.Rect]:
    return [pymupdf.Rect(r) * page.rotation_matrix for r in page.search_for(text)]


def visual_direction(page: pymupdf.Page, containing: str) -> tuple[float, float]:
    matrix = pymupdf.Matrix(page.rotation_matrix)
    matrix.e = matrix.f = 0
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            if containing in "".join(span["text"] for span in line["spans"]):
                point = pymupdf.Point(line["dir"]) * matrix
                return float(point.x), float(point.y)
    raise AssertionError(f"no se encontró {containing!r}")


def with_toc(path: Path) -> Path:
    doc = pymupdf.open(str(path))
    doc.set_toc([[1, "Inicio", 1], [1, "Final", doc.page_count]])
    doc.saveIncr()
    doc.close()
    return path


def number(env: RealEnv, src: Path, name: str, options: PageNumberOptions) -> Path:
    dest = env.work / name
    env.add_page_numbers.execute(PageNumbersRequest(src, dest, options), ProgressRecorder(), env.token())
    return dest


def mark(env: RealEnv, src: Path, name: str, options: WatermarkOptions) -> Path:
    dest = env.work / name
    env.add_watermark.execute(WatermarkRequest(src, dest, options), ProgressRecorder(), env.token())
    return dest


# --- numeración -----------------------------------------------------------------------------


def test_numbers_are_written_as_text_on_the_selected_pages(env: RealEnv) -> None:
    src = make_text_pdf(env.work / "origen.pdf", 4)
    before = sha256(src)
    options = PageNumberOptions(
        number_format=PageNumberFormat.PAGE_OF_TOTAL, scope=PageNumberScope.CUSTOM, range_text="2-3", start_number=7
    )
    out = number(env, src, "numerado.pdf", options)
    with pymupdf.open(str(out)) as doc:
        texts = [page.get_text() for page in doc]
        assert "Página" not in texts[0] and "Página" not in texts[3]
        assert "Página 7 de 8" in texts[1] and "Página 8 de 8" in texts[2]
        assert all(page_marker(i + 1) in texts[i] for i in range(4))  # texto previo intacto
        assert not any(page.get_images() for page in doc)  # nada rasterizado
    assert sha256(src) == before
    env.assert_clean()


def test_skipping_the_cover_leaves_page_one_untouched(env: RealEnv) -> None:
    src = make_text_pdf(env.work / "origen.pdf", 3)
    out = number(env, src, "n.pdf", PageNumberOptions(scope=PageNumberScope.SKIP_FIRST))
    with pymupdf.open(str(out)) as doc:
        assert doc[0].get_text() == pymupdf.open(str(src))[0].get_text()
        assert doc[1].get_text().split()[-1] == "1" and doc[2].get_text().split()[-1] == "2"


@pytest.mark.parametrize("position", list(PageNumberPosition))
def test_numbers_are_upright_in_the_chosen_spot_on_rotated_pages(
    env: RealEnv, position: PageNumberPosition
) -> None:
    src = make_rotated_pdf(env.work / "girado.pdf", (0, 90, 180, 270))
    options = PageNumberOptions(position=position, number_format=PageNumberFormat.PAGE, margin_pt=36)
    out = number(env, src, "n.pdf", options)
    with pymupdf.open(str(out)) as doc:
        for page in doc:
            (rect,) = visual_words(page, "Página")
            dx, dy = visual_direction(page, "Página")
            assert (round(dx, 2), round(dy, 2)) == (1.0, 0.0)  # derecho
            width, height = page.rect.width, page.rect.height
            assert rect.x0 >= 35 and rect.x1 <= width - 35 and rect.y0 >= 30 and rect.y1 <= height - 30
            name = position.value
            assert (rect.y0 < height / 2) == name.startswith("TOP")
            if name.endswith("LEFT"):
                assert rect.x0 == pytest.approx(36, abs=1)
            elif name.endswith("RIGHT"):
                assert width - 36 - rect.x1 < 35  # junto al margen derecho (el número es más corto)
            else:
                assert (rect.x0 + rect.x1) / 2 < width / 2 + 40


def test_numbering_keeps_the_toc(env: RealEnv) -> None:
    src = with_toc(make_text_pdf(env.work / "origen.pdf", 3))
    out = number(env, src, "n.pdf", PageNumberOptions())
    with pymupdf.open(str(out)) as doc:
        assert doc.get_toc(simple=True) == [[1, "Inicio", 1], [1, "Final", 3]]


def test_numbering_mixed_page_sizes(env: RealEnv) -> None:
    src = make_mixed_size_pdf(env.work / "mixto.pdf")
    out = number(env, src, "n.pdf", PageNumberOptions(position=PageNumberPosition.BOTTOM_RIGHT))
    with pymupdf.open(str(out)) as doc:
        for page in doc:
            assert page.get_text().split()[-1].isdigit()
            assert all(r.x1 <= page.rect.width - 35 for r in visual_words(page, str(page.number + 1)))


def test_cancelling_numbering_leaves_no_temporaries(env: RealEnv) -> None:
    src = make_text_pdf(env.work / "origen.pdf", 5)
    token = env.token()
    seen: list[int] = []

    def progress(update: object) -> None:
        seen.append(1)
        if len(seen) == 2:
            token.cancel()

    with pytest.raises(OperationCancelledError):
        env.add_page_numbers.execute(
            PageNumbersRequest(src, env.work / "n.pdf", PageNumberOptions()), progress, token  # type: ignore[arg-type]
        )
    assert not (env.work / "n.pdf").exists()
    env.assert_clean()


def test_a_protected_pdf_open_in_the_session_gives_a_copy_without_password(env: RealEnv) -> None:
    src = make_encrypted_pdf(env.work / "cifrado.pdf", pages=2)
    before = sha256(src)
    assert env.engine.authenticate(src, Password(DEFAULT_PASSWORD))
    out = number(env, src, "n.pdf", PageNumberOptions())
    with pymupdf.open(str(out)) as doc:
        assert not doc.needs_pass and not doc.is_encrypted
        assert page_marker(1) in doc[0].get_text() and "2" in doc[1].get_text().split()
    with pymupdf.open(str(src)) as original:
        assert original.needs_pass
    assert sha256(src) == before
    env.assert_clean()


# --- marca de agua --------------------------------------------------------------------------


def opacities(path: Path) -> set[float]:
    """Valores ``/ca`` (opacidad de relleno) de los estados gráficos del PDF."""
    with pymupdf.open(str(path)) as doc:
        return {
            float(match)
            for xref in range(1, doc.xref_length())
            for match in re.findall(r"/ca\s+([0-9.]+)", doc.xref_object(xref, compressed=False))
        }

@pytest.mark.parametrize(
    ("layout", "angle"),
    [(WatermarkLayout.DIAGONAL, 45.0), (WatermarkLayout.HORIZONTAL, 0.0), (WatermarkLayout.TILED, 30.0)],
)
def test_the_watermark_is_vector_text_with_real_opacity_and_angle(
    env: RealEnv, layout: WatermarkLayout, angle: float
) -> None:
    src = make_text_pdf(env.work / "origen.pdf", 3)
    options = WatermarkOptions(
        "CONFIDENCIAL", layout=layout, scope=WatermarkScope.CUSTOM, range_text="1,3"
    )
    out = mark(env, src, "m.pdf", options)
    with pymupdf.open(str(out)) as doc:
        marked = [len(visual_words(page, "CONFIDENCIAL")) for page in doc]
        assert marked[1] == 0 and marked[0] >= 1 and marked[2] >= 1
        if layout is WatermarkLayout.TILED:
            assert marked[0] > 3
        assert all(page_marker(i + 1) in doc[i].get_text() for i in range(3))
        assert not any(page.get_images() for page in doc)
        dx, dy = visual_direction(doc[0], "CONFIDENCIAL")
        assert math.degrees(math.atan2(-dy, dx)) == pytest.approx(angle, abs=0.5)
    assert 0.25 in opacities(out)
    env.assert_clean()


def test_the_chosen_opacity_is_written(env: RealEnv) -> None:
    src = make_text_pdf(env.work / "origen.pdf", 1)
    out = mark(env, src, "m.pdf", WatermarkOptions("BORRADOR", opacity=50))
    assert opacities(out) == {0.5}


@pytest.mark.parametrize("layout", list(WatermarkLayout))
def test_the_watermark_stays_on_rotated_and_mixed_pages(env: RealEnv, layout: WatermarkLayout) -> None:
    for name, src in (
        ("girado", make_rotated_pdf(env.work / "girado.pdf", (0, 90, 180, 270))),
        ("mixto", make_mixed_size_pdf(env.work / "mixto.pdf")),
    ):
        out = mark(env, src, f"{name}_{layout.value}.pdf", WatermarkOptions("CONFIDENCIAL", layout=layout, size=WatermarkSize.LARGE))
        with pymupdf.open(str(out)) as doc:
            for page in doc:
                rects = visual_words(page, "CONFIDENCIAL")
                assert rects
                for rect in rects:
                    assert rect.x0 >= -8 and rect.y0 >= -8
                    assert rect.x1 <= page.rect.width + 8 and rect.y1 <= page.rect.height + 8
                if layout is not WatermarkLayout.TILED:
                    center = (rects[0].x0 + rects[0].x1) / 2, (rects[0].y0 + rects[0].y1) / 2
                    assert center == pytest.approx((page.rect.width / 2, page.rect.height / 2), abs=15)
                dx, dy = visual_direction(page, "CONFIDENCIAL")
                expected = {WatermarkLayout.DIAGONAL: 45.0, WatermarkLayout.HORIZONTAL: 0.0, WatermarkLayout.TILED: 30.0}[layout]
                assert math.degrees(math.atan2(-dy, dx)) == pytest.approx(expected, abs=0.5)


def test_the_watermark_keeps_the_toc(env: RealEnv) -> None:
    src = with_toc(make_text_pdf(env.work / "origen.pdf", 3))
    out = mark(env, src, "m.pdf", WatermarkOptions("BORRADOR"))
    with pymupdf.open(str(out)) as doc:
        assert doc.get_toc(simple=True) == [[1, "Inicio", 1], [1, "Final", 3]]


def test_cancelling_the_watermark_leaves_no_temporaries(env: RealEnv) -> None:
    src = make_text_pdf(env.work / "origen.pdf", 5)
    token = env.token()
    seen: list[int] = []

    def progress(update: object) -> None:
        seen.append(1)
        if len(seen) == 2:
            token.cancel()

    with pytest.raises(OperationCancelledError):
        env.add_watermark.execute(
            WatermarkRequest(src, env.work / "m.pdf", WatermarkOptions("X")), progress, token  # type: ignore[arg-type]
        )
    assert not (env.work / "m.pdf").exists()
    env.assert_clean()


def test_a_protected_pdf_open_in_the_session_gets_a_watermarked_copy_without_password(env: RealEnv) -> None:
    src = make_encrypted_pdf(env.work / "cifrado.pdf", pages=2)
    before = sha256(src)
    assert env.engine.authenticate(src, Password(DEFAULT_PASSWORD))
    out = mark(env, src, "m.pdf", WatermarkOptions("CONFIDENCIAL"))
    with pymupdf.open(str(out)) as doc:
        assert not doc.needs_pass and not doc.is_encrypted
        assert all(visual_words(page, "CONFIDENCIAL") for page in doc)
        assert page_marker(1) in doc[0].get_text()
    assert sha256(src) == before
    env.assert_clean()
