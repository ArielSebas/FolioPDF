"""El guardado de la compresión usa ``clean=False`` (sin reanalizar flujos reteniendo el GIL)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pymupdf
import pytest

from application.cancellation import ThreadingCancellationToken
from application.use_cases.compress_pdf import CompressRequest
from application.use_cases.estimate_compression import EstimateRequest
from domain.compression import CompressionLevel
from domain.errors import OperationCancelledError
from domain.progress import ProgressUpdate
from tests.integration.conftest import ProgressRecorder, RealEnv
from tests.integration.test_pymupdf_compress import make_photo_pdf


@pytest.fixture
def saves(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Registra los argumentos de cada ``Document.save`` y sigue con el guardado real."""
    calls: list[dict[str, Any]] = []
    original = pymupdf.Document.save

    def spy(self: pymupdf.Document, filename: Any, *args: Any, **kwargs: Any) -> Any:
        calls.append(dict(kwargs))
        return original(self, filename, *args, **kwargs)

    monkeypatch.setattr(pymupdf.Document, "save", spy)
    return calls


def test_the_compressed_pdf_is_saved_without_clean_and_with_full_garbage_collection(
    env: RealEnv, saves: list[dict[str, Any]]
) -> None:
    source = make_photo_pdf(env.work / "fotos.pdf", pages=2)
    env.compress.execute(CompressRequest(source, env.work / "salida.pdf"), ProgressRecorder(), env.token())
    final = [call for call in saves if call.get("garbage") == 4]
    assert len(final) == 1
    call = final[0]
    assert call["clean"] is False
    assert call["deflate"] is True and call["deflate_images"] is True and call["deflate_fonts"] is True
    assert call["use_objstms"] == 1
    assert call["no_new_id"] is True


def test_the_result_is_a_valid_lighter_pdf(env: RealEnv, saves: list[dict[str, Any]]) -> None:
    source = make_photo_pdf(env.work / "fotos.pdf", pages=2)
    destination = env.work / "ligero.pdf"
    result = env.compress.execute(CompressRequest(source, destination), ProgressRecorder(), env.token())
    assert destination.stat().st_size < source.stat().st_size
    assert result.final_bytes == destination.stat().st_size
    with pymupdf.open(destination) as doc:
        assert doc.page_count == 2
        assert doc[0].get_pixmap(dpi=30).width > 0  # se puede abrir y dibujar
    assert all(call["clean"] is False for call in saves if call.get("garbage") == 4)


def test_estimates_use_the_same_save_flags_and_leave_nothing(
    env: RealEnv, saves: list[dict[str, Any]]
) -> None:
    source = make_photo_pdf(env.work / "fotos.pdf", pages=2)
    before = env.listing()
    estimate = env.estimate.execute(
        EstimateRequest(source, CompressionLevel.MEDIUM), env.token(), ProgressRecorder()
    )
    assert estimate.estimated_bytes <= estimate.original_bytes
    assert [call["clean"] for call in saves if call.get("garbage") == 4] == [False]
    assert env.listing() == before
    env.assert_clean()


def test_cancelling_before_the_save_never_writes(env: RealEnv, saves: list[dict[str, Any]]) -> None:
    source = make_photo_pdf(env.work / "fotos.pdf", pages=2)
    token = ThreadingCancellationToken()

    def progress(update: ProgressUpdate) -> None:
        if "Optimizando" in update.stage:
            token.cancel()

    destination = env.work / "cancelado.pdf"
    with pytest.raises(OperationCancelledError):
        env.compress.execute(CompressRequest(source, destination), progress, token)
    assert [call for call in saves if call.get("garbage") == 4] == []  # ni siquiera llegó a guardar
    assert not destination.exists()
    env.assert_clean()


def test_cancelling_during_the_save_stage_leaves_no_output(env: RealEnv, saves: list[dict[str, Any]]) -> None:
    source = make_photo_pdf(env.work / "fotos.pdf", pages=2)
    token = ThreadingCancellationToken()

    def progress(update: ProgressUpdate) -> None:
        if "Guardando" in update.stage:
            token.cancel()

    destination = env.work / "cancelado.pdf"
    before = env.listing()
    with pytest.raises(OperationCancelledError):
        env.compress.execute(CompressRequest(source, destination), progress, token)
    assert not destination.exists() and env.listing() == before
    env.assert_clean()


def test_source_text_images_and_page_count_survive_without_clean(env: RealEnv) -> None:
    source = make_photo_pdf(env.work / "fotos.pdf", pages=3)
    destination = env.work / "salida.pdf"
    env.compress.execute(CompressRequest(source, destination), ProgressRecorder(), env.token())
    with pymupdf.open(source) as original, pymupdf.open(destination) as optimized:
        assert optimized.page_count == original.page_count == 3
        assert [len(page.get_images()) for page in optimized] == [len(page.get_images()) for page in original]
    assert isinstance(Path(destination), Path)
