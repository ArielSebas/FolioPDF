"""Extraer y Dividir con orden explícito de páginas, con el motor PyMuPDF real."""
from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from application.use_cases.extract_pages import PageSelectionRequest
from application.use_cases.split_pdf import SplitRequest
from domain.errors import EmptyRange, PageOutOfBounds
from domain.page_blocks import move_page_between_blocks, reorder_blocks, reorder_page_in_block
from tests.integration.conftest import ProgressRecorder, RealEnv, sha256
from tests.support import pdf_factory as factory

pytestmark = pytest.mark.integration


def markers(path: Path) -> list[str]:
    with pymupdf.open(str(path)) as doc:
        result: list[str] = []
        for page in doc:
            words = [w for w in page.get_text("text").split() if "PAGINA-" in w]
            result.append(words[0] if words else "")
        return result


def label(number: int) -> str:
    return f"PAGINA-{number:02d}"


def test_extract_unordered_pages_writes_them_in_that_exact_order(env: RealEnv) -> None:
    source = factory.make_text_pdf(env.work / "siete.pdf", pages=7)
    before = sha256(source)
    dest = env.work / "desordenado.pdf"
    request = PageSelectionRequest(source, dest, "1", pages=(6, 1, 3))
    result = env.extract.execute(request, ProgressRecorder(), env.token())
    assert result.page_counts == (3,)
    assert markers(dest) == [label(7), label(2), label(4)]
    assert sha256(source) == before
    env.assert_clean()


def test_extract_without_explicit_pages_still_uses_the_range_text(env: RealEnv) -> None:
    source = factory.make_text_pdf(env.work / "cinco.pdf", pages=5)
    dest = env.work / "rango.pdf"
    env.extract.execute(PageSelectionRequest(source, dest, "4, 1-2"), ProgressRecorder(), env.token())
    assert markers(dest) == [label(1), label(2), label(4)]


def test_extract_rejects_out_of_range_and_empty_explicit_pages(env: RealEnv) -> None:
    source = factory.make_text_pdf(env.work / "tres.pdf", pages=3)
    dest = env.work / "no.pdf"
    with pytest.raises(PageOutOfBounds):
        env.extract.execute(PageSelectionRequest(source, dest, "", pages=(0, 3)), ProgressRecorder(), env.token())
    with pytest.raises(EmptyRange):
        env.extract.execute(PageSelectionRequest(source, dest, "", pages=()), ProgressRecorder(), env.token())
    assert not dest.exists()
    env.assert_clean()


def test_split_with_reordered_blocks_and_moved_pages_writes_the_exact_pages(env: RealEnv) -> None:
    source = factory.make_text_pdf(env.work / "seis.pdf", pages=6)
    before = sha256(source)
    initial = ((0, 1), (2,), (3, 4, 5))
    blocks = move_page_between_blocks(initial, 1, 0, 2, 1)  # la página 3 pasa al tercer PDF
    blocks = reorder_blocks(blocks, 1, 0)  # el tercer PDF pasa a ser el primero
    blocks = reorder_page_in_block(blocks, 1, 1, 0)  # en el segundo, la página 2 va primero
    assert blocks == ((3, 2, 4, 5), (1, 0))
    result = env.split.execute(
        SplitRequest(source, env.work, blocks=blocks), ProgressRecorder(), env.token()
    )
    assert result.page_counts == (4, 2)
    assert [markers(path) for path in result.outputs] == [
        [label(4), label(3), label(5), label(6)],
        [label(2), label(1)],
    ]
    assert sha256(source) == before
    env.assert_clean()


def test_split_blocks_do_not_need_to_be_contiguous_ranges(env: RealEnv) -> None:
    source = factory.make_text_pdf(env.work / "cinco.pdf", pages=5)
    result = env.split.execute(
        SplitRequest(source, env.work, blocks=((4, 0, 2), (3,))), ProgressRecorder(), env.token()
    )
    assert [markers(path) for path in result.outputs] == [
        [label(5), label(1), label(3)],
        [label(4)],
    ]


def test_split_rejects_invalid_blocks_without_creating_output(env: RealEnv) -> None:
    source = factory.make_text_pdf(env.work / "tres.pdf", pages=3)
    for blocks in (((0,), (3,)), ((0,), ()), ()):
        with pytest.raises((PageOutOfBounds, EmptyRange)):
            env.split.execute(
                SplitRequest(source, env.work, blocks=blocks), ProgressRecorder(), env.token()
            )
    assert not (env.work / "tres (cortado)").exists()
    env.assert_clean()


def test_split_with_untouched_blocks_matches_the_range_texts(env: RealEnv) -> None:
    source = factory.make_text_pdf(env.work / "cinco.pdf", pages=5)
    by_text = env.split.execute(
        SplitRequest(source, env.work, ["1-2", "3", "4-5"]), ProgressRecorder(), env.token()
    )
    by_blocks = env.split.execute(
        SplitRequest(source, env.work, blocks=((0, 1), (2,), (3, 4))), ProgressRecorder(), env.token()
    )
    assert [markers(path) for path in by_blocks.outputs] == [markers(path) for path in by_text.outputs]
    assert by_blocks.page_counts == by_text.page_counts
