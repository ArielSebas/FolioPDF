"""Extremo a extremo: ida y vuelta con imágenes y errores de archivos de entrada (24.4)."""
from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest
from PIL import Image

from application.input_problems import InputProblemsError
from application.use_cases.convert_to_word import WordRequest
from application.use_cases.extract_pages import PageSelectionRequest
from application.use_cases.images_to_pdf import ImagesToPdfRequest
from application.use_cases.merge_pdfs import MergeRequest
from application.use_cases.pdf_to_images import ImageExportRequest
from domain.errors import (
    EncryptedMergeNotAllowedError,
    FileEmptyError,
    ImageDecodeError,
    LimitExceededError,
    NotAPdfError,
    PasswordProtectedError,
)
from domain.file_policy import LIMIT_KIND_PAGES, LIMIT_KIND_SIZE
from domain.images import ImageFormat, ImageQuality
from domain.ocr_selection import OcrMode
from tests.integration.conftest import EnvFactory, ProgressRecorder, RealEnv, sha256
from tests.support import pdf_factory as factory

pytestmark = pytest.mark.integration


def page_sizes(path: Path) -> list[tuple[float, float]]:
    with pymupdf.open(str(path)) as doc:
        return [(round(p.rect.width), round(p.rect.height)) for p in doc]


# --- Ida y vuelta ------------------------------------------------------------------------------


@pytest.mark.parametrize("image_format", [ImageFormat.PNG, ImageFormat.JPG])
def test_pdf_to_images_to_pdf_round_trip(env: RealEnv, image_format: ImageFormat) -> None:
    source = factory.make_mixed_size_pdf(env.work / "original ñ.pdf")
    before = sha256(source)
    exported = env.to_images.execute(
        ImageExportRequest(source, env.work, format=image_format, quality=ImageQuality.SCREEN_96),
        ProgressRecorder(),
        env.token(),
    )
    folder = env.work / "original ñ (imágenes)"
    ext = image_format.value
    assert [p.name for p in exported.outputs] == [f"original ñ_00{i}.{ext}" for i in (1, 2, 3)]
    assert all(p.parent == folder and p.is_file() for p in exported.outputs)

    rebuilt = env.work / "reconstruido.pdf"
    result = env.from_images.execute(ImagesToPdfRequest(list(exported.outputs), rebuilt), ProgressRecorder(), env.token())
    assert result.page_counts == (3,)
    # Exportado a 96 DPI y sin otra indicación, cada página vuelve a medir lo mismo en puntos.
    for (w, h), (ow, oh) in zip(page_sizes(rebuilt), page_sizes(source), strict=True):
        assert abs(w - ow) <= 2 and abs(h - oh) <= 2
    assert sha256(source) == before
    env.assert_clean()


def test_pdf_to_images_with_range(env: RealEnv) -> None:
    source = factory.make_text_pdf(env.work / "doc.pdf", pages=10)
    result = env.to_images.execute(ImageExportRequest(source, env.work, range_text="9-10"), ProgressRecorder(), env.token())
    assert [p.name for p in result.outputs] == ["doc_009.png", "doc_010.png"]
    env.assert_clean()


def test_images_to_pdf_keeps_list_order(env: RealEnv) -> None:
    sizes = [(100, 200), (300, 100), (50, 50)]
    paths = []
    for i, size in enumerate(sizes, start=1):
        path = env.work / f"foto {i} ñ.png"
        Image.new("RGB", size, (i * 40, 0, 0)).save(path, dpi=(72, 72))
        paths.append(path)
    dest = env.work / "álbum.pdf"
    env.from_images.execute(ImagesToPdfRequest([paths[2], paths[0], paths[1]], dest), ProgressRecorder(), env.token())
    assert page_sizes(dest) == [(50, 50), (100, 200), (300, 100)]
    env.assert_clean()


def test_images_to_pdf_with_corrupt_image_writes_nothing(env: RealEnv) -> None:
    good = env.work / "buena.png"
    Image.new("RGB", (10, 10)).save(good)
    bad = env.work / "dañada ñ.jpg"
    bad.write_bytes(b"\xff\xd8\xff\xe0 no es un jpeg completo")
    dest = env.work / "x.pdf"
    with pytest.raises(ImageDecodeError) as info:
        env.from_images.execute(ImagesToPdfRequest([good, bad], dest), ProgressRecorder(), env.token())
    assert info.value.name == "dañada ñ.jpg"
    assert not dest.exists()
    env.assert_clean()


# --- Errores de entrada ------------------------------------------------------------------------


def test_empty_file_is_rejected(env: RealEnv) -> None:
    empty = env.work / "vacío.pdf"
    empty.write_bytes(b"")
    with pytest.raises(FileEmptyError):
        env.validator.execute(empty)
    with pytest.raises(FileEmptyError):
        env.extract.execute(PageSelectionRequest(empty, env.work / "x.pdf", "1"), ProgressRecorder(), env.token())
    assert sorted(env.listing()) == ["vacío.pdf"]
    env.assert_clean()


def test_file_without_pdf_signature_is_rejected(env: RealEnv) -> None:
    fake = env.work / "foto.pdf"
    Image.new("RGB", (10, 10)).save(fake, format="PNG")
    with pytest.raises(NotAPdfError):
        env.validator.execute(fake)


@pytest.mark.parametrize("maker", [factory.make_damaged_pdf, factory.make_truncated_pdf])
def test_damaged_pdf_is_rejected_and_left_intact(env: RealEnv, maker: object) -> None:
    damaged = maker(env.work / "dañado.pdf")  # type: ignore[operator]
    before = sha256(damaged)
    with pytest.raises(NotAPdfError):
        env.word.execute(WordRequest(damaged, env.work / "x.docx", mode=OcrMode.DISABLED), ProgressRecorder(), env.token())
    assert sha256(damaged) == before
    assert not (env.work / "x.docx").exists()
    env.assert_clean()


def test_encrypted_pdf_is_rejected(env: RealEnv) -> None:
    locked = factory.make_encrypted_pdf(env.work / "cifrado.pdf")
    with pytest.raises(PasswordProtectedError):
        env.extract.execute(PageSelectionRequest(locked, env.work / "x.pdf", "1"), ProgressRecorder(), env.token())
    assert not (env.work / "x.pdf").exists()
    env.assert_clean()


def test_merge_reports_every_invalid_input(env: RealEnv) -> None:
    good = factory.make_text_pdf(env.work / "bueno.pdf")
    empty = env.work / "vacío.pdf"
    empty.write_bytes(b"")
    locked = factory.make_encrypted_pdf(env.work / "cifrado.pdf")
    with pytest.raises(InputProblemsError) as info:
        env.merge.execute(MergeRequest([good, empty, locked], env.work / "u.pdf"), ProgressRecorder(), env.token())
    kinds = [type(problem) for problem in info.value.problems]
    assert kinds == [FileEmptyError, EncryptedMergeNotAllowedError]  # Unir rechaza todo cifrado
    assert not (env.work / "u.pdf").exists()
    env.assert_clean()


def test_pdf_over_page_limit_is_rejected(make_env: EnvFactory) -> None:
    env = make_env(max_pages=3)
    source = factory.make_text_pdf(env.work / "largo.pdf", pages=4)
    with pytest.raises(LimitExceededError) as info:
        env.extract.execute(PageSelectionRequest(source, env.work / "x.pdf", "1"), ProgressRecorder(), env.token())
    assert (info.value.kind, info.value.limit) == (LIMIT_KIND_PAGES, 3)
    assert env.validator.execute(factory.make_text_pdf(env.work / "justo.pdf", pages=3)).page_count == 3
    env.assert_clean()


def test_pdf_over_size_limit_is_rejected(make_env: EnvFactory) -> None:
    env = make_env(max_file_size_bytes=2_000)
    source = factory.make_scanned_pdf(env.work / "pesado.pdf", pages=1)
    assert source.stat().st_size > 2_000
    with pytest.raises(LimitExceededError) as info:
        env.validator.execute(source)
    assert (info.value.kind, info.value.limit) == (LIMIT_KIND_SIZE, 2_000)
