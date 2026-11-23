"""Extremo a extremo: unir, cortar, extraer, eliminar y rotar con adaptadores reales (24.1)."""
from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from application.use_cases.extract_pages import PageSelectionRequest
from application.use_cases.merge_pdfs import MergeRequest
from application.use_cases.rotate_pages import RotateRequest
from application.use_cases.split_pdf import SplitRequest
from domain.errors import DestinationExistsError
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


def layout(path: Path) -> list[tuple[float, float, int]]:
    with pymupdf.open(str(path)) as doc:
        return [(p.rect.width, p.rect.height, p.rotation) for p in doc]


def test_merge_sums_pages_in_order_and_keeps_sources(env: RealEnv) -> None:
    a = factory.make_text_pdf(env.work / "parte A ñ.pdf", pages=2, prefix="A")
    b = factory.make_mixed_size_pdf(env.work / "parte B.pdf")
    c = factory.make_rotated_pdf(env.work / "parte C.pdf", (90, 270))
    hashes = [sha256(p) for p in (a, b, c)]
    dest = env.work / "unido final.pdf"
    recorder = ProgressRecorder()
    result = env.merge.execute(MergeRequest([a, b, c], dest), recorder, env.token())
    assert result.outputs == (dest,) and result.page_counts == (7,)
    assert layout(dest) == layout(a) + layout(b) + layout(c)
    assert markers(dest)[:2] == ["APAGINA-01", "APAGINA-02"]
    assert recorder.updates[-1].percent == 100
    assert [sha256(p) for p in (a, b, c)] == hashes
    env.assert_clean()


def test_merge_does_not_overwrite_existing_destination_without_permission(env: RealEnv) -> None:
    a = factory.make_text_pdf(env.work / "a.pdf")
    b = factory.make_text_pdf(env.work / "b.pdf")
    dest = env.work / "ya existe.pdf"
    dest.write_bytes(b"contenido previo")
    with pytest.raises(DestinationExistsError):
        env.merge.execute(MergeRequest([a, b], dest), ProgressRecorder(), env.token())
    assert dest.read_bytes() == b"contenido previo"
    result = env.merge.execute(MergeRequest([a, b], dest, overwrite=True), ProgressRecorder(), env.token())
    assert result.page_counts == (6,)
    env.assert_clean()


def test_split_creates_one_pdf_per_range_in_new_folder(env: RealEnv) -> None:
    source = factory.make_rotated_pdf(env.work / "informe ñ.pdf", (0, 90, 180, 270, 0))
    before = sha256(source)
    result = env.split.execute(
        SplitRequest(source, env.work, ["1-2", "3", "4-5"]), ProgressRecorder(), env.token()
    )
    folder = env.work / "informe ñ (cortado)"
    assert result.outputs == (
        folder / "informe ñ_001.pdf",
        folder / "informe ñ_002.pdf",
        folder / "informe ñ_003.pdf",
    )
    assert result.page_counts == (2, 1, 2)
    assert markers(result.outputs[0]) == ["PAGINA-01", "PAGINA-02"]
    assert markers(result.outputs[2]) == ["PAGINA-04", "PAGINA-05"]
    assert [r for _, _, r in layout(result.outputs[2])] == [270, 0]
    assert sha256(source) == before
    env.assert_clean()


def test_split_twice_uses_a_new_folder_name(env: RealEnv) -> None:
    source = factory.make_text_pdf(env.work / "doc.pdf", pages=4)
    env.split.execute(SplitRequest(source, env.work, ["1-2"]), ProgressRecorder(), env.token())
    second = env.split.execute(SplitRequest(source, env.work, ["3-4"]), ProgressRecorder(), env.token())
    assert second.outputs[0].parent.name == "doc (cortado) (1)"
    env.assert_clean()


def test_extract_preserves_size_rotation_and_content(env: RealEnv) -> None:
    source = factory.make_mixed_size_pdf(env.work / "mixto.pdf")
    before = sha256(source)
    dest = env.work / "extraído ñ.pdf"
    result = env.extract.execute(PageSelectionRequest(source, dest, "3, 1"), ProgressRecorder(), env.token())
    assert result.page_counts == (2,)
    assert layout(dest) == [layout(source)[0], layout(source)[2]]  # el rango se ordena
    assert len(markers(dest)) == 2 and all(markers(dest))
    assert sha256(source) == before
    env.assert_clean()


def test_delete_keeps_remaining_pages_in_order(env: RealEnv) -> None:
    source = factory.make_text_pdf(env.work / "cinco.pdf", pages=5)
    before = sha256(source)
    dest = env.work / "sin 2 y 4.pdf"
    result = env.delete.execute(PageSelectionRequest(source, dest, "2,4"), ProgressRecorder(), env.token())
    assert result.page_counts == (3,)
    assert markers(dest) == ["PAGINA-01", "PAGINA-03", "PAGINA-05"]
    assert sha256(source) == before
    env.assert_clean()


def test_rotate_applies_angle_to_range_over_mixed_rotations(env: RealEnv) -> None:
    source = factory.make_rotated_pdf(env.work / "giros.pdf", (0, 90, 180, 270))
    before = sha256(source)
    dest = env.work / "girado.pdf"
    result = env.rotate.execute(RotateRequest(source, dest, 90, "2-4"), ProgressRecorder(), env.token())
    assert result.page_counts == (4,)
    assert [r for _, _, r in layout(dest)] == [0, 180, 270, 0]
    assert markers(dest) == ["PAGINA-01", "PAGINA-02", "PAGINA-03", "PAGINA-04"]
    assert sha256(source) == before
    env.assert_clean()


def test_rotate_all_pages_counterclockwise(env: RealEnv) -> None:
    source = factory.make_rotated_pdf(env.work / "giros.pdf", (0, 90))
    dest = env.work / "izquierda.pdf"
    env.rotate.execute(RotateRequest(source, dest, -90), ProgressRecorder(), env.token())
    assert [r for _, _, r in layout(dest)] == [270, 0]
    env.assert_clean()
