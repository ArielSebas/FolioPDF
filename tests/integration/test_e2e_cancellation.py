"""Extremo a extremo: cancelación determinista con limpieza de temporales (24.3).

``CountdownToken(k)`` deja pasar ``k`` checkpoints y cancela en el siguiente. Para cada ``k``
la operación se cancela (o, si ``k`` supera los checkpoints, termina) y en ambos casos no
queda ningún temporal ni entrada de journal; el origen y el destino previo no cambian.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from application.use_cases.convert_to_word import WordRequest
from application.use_cases.merge_pdfs import MergeRequest
from application.use_cases.pdf_to_images import ImageExportRequest
from domain.errors import OperationCancelledError
from domain.images import ImageFormat
from domain.ocr_selection import OcrMode
from tests.integration.conftest import ProgressRecorder, RealEnv, sha256
from tests.support import pdf_factory as factory
from tests.support.fakes import CountdownToken

pytestmark = pytest.mark.integration

PREVIOUS = b"destino previo que no debe cambiar"


def run_until_completion(run: object, max_k: int = 40) -> list[int]:
    """Ejecuta ``run(k)`` con k = 0, 1, ...; devuelve los k cancelados hasta el primer éxito."""
    cancelled: list[int] = []
    for k in range(max_k):
        try:
            run(k)  # type: ignore[operator]
        except OperationCancelledError:
            cancelled.append(k)
            continue
        return cancelled
    raise AssertionError("la operación nunca terminó")


def test_merge_cancelled_at_every_checkpoint(env: RealEnv) -> None:
    sources = [factory.make_text_pdf(env.work / f"parte {i} ñ.pdf", pages=3) for i in range(3)]
    hashes = [sha256(p) for p in sources]
    dest = env.work / "unido.pdf"
    dest.write_bytes(PREVIOUS)

    def run(k: int) -> None:
        try:
            env.merge.execute(MergeRequest(sources, dest, overwrite=True), ProgressRecorder(), CountdownToken(k))
        finally:
            assert env.own_temps() == [] and env.journal() == []
            assert [sha256(p) for p in sources] == hashes

    cancelled = run_until_completion(run)
    assert cancelled == list(range(len(cancelled))) and len(cancelled) >= 3
    assert dest.read_bytes() != PREVIOUS  # el último intento terminó y reemplazó


@pytest.mark.parametrize("k", [0, 1, 2, 3])
def test_merge_cancelled_keeps_previous_destination(env: RealEnv, k: int) -> None:
    sources = [factory.make_text_pdf(env.work / f"{i}.pdf", pages=2) for i in range(3)]
    dest = env.work / "unido.pdf"
    dest.write_bytes(PREVIOUS)
    with pytest.raises(OperationCancelledError):
        env.merge.execute(MergeRequest(sources, dest, overwrite=True), ProgressRecorder(), CountdownToken(k))
    assert dest.read_bytes() == PREVIOUS
    env.assert_clean()


def test_word_conversion_cancelled_at_every_checkpoint(env: RealEnv) -> None:
    source = factory.make_text_pdf(env.work / "informe.pdf", pages=4)
    before = sha256(source)
    dest = env.work / "informe.docx"
    dest.write_bytes(PREVIOUS)

    def run(k: int) -> None:
        try:
            env.word.execute(
                WordRequest(source, dest, mode=OcrMode.DISABLED, overwrite=True),
                ProgressRecorder(),
                CountdownToken(k),
            )
        except OperationCancelledError:
            assert dest.read_bytes() == PREVIOUS
            raise
        finally:
            assert env.own_temps() == [] and env.journal() == []
            assert sha256(source) == before

    cancelled = run_until_completion(run)
    assert len(cancelled) >= 4  # al menos un checkpoint por página
    assert dest.read_bytes() != PREVIOUS


def test_image_export_cancelled_at_every_checkpoint(env: RealEnv) -> None:
    source = factory.make_text_pdf(env.work / "fotos ñ.pdf", pages=4)
    before = sha256(source)
    out_parent = env.work / "salidas"
    out_parent.mkdir()

    def run(k: int) -> None:
        try:
            env.to_images.execute(
                ImageExportRequest(source, out_parent, format=ImageFormat.JPG, jpg_quality=70),
                ProgressRecorder(),
                CountdownToken(k),
            )
        except OperationCancelledError:
            assert list(out_parent.iterdir()) == []  # ni carpeta final ni imágenes sueltas
            raise
        finally:
            assert env.own_temps() == [] and env.journal() == []
            assert sha256(source) == before

    cancelled = run_until_completion(run)
    assert len(cancelled) >= 4
    [folder] = list(out_parent.iterdir())
    assert sorted(p.name for p in folder.iterdir()) == [f"fotos ñ_00{i}.jpg" for i in range(1, 5)]


def test_cancelled_operations_leave_only_user_files(env: RealEnv) -> None:
    source = factory.make_text_pdf(env.work / "a.pdf", pages=2)
    other = factory.make_text_pdf(env.work / "b.pdf", pages=2)
    before = env.listing()
    for token in (CountdownToken(0), CountdownToken(1)):
        with pytest.raises(OperationCancelledError):
            env.merge.execute(MergeRequest([source, other], env.work / "u.pdf"), ProgressRecorder(), token)
        with pytest.raises(OperationCancelledError):
            env.word.execute(WordRequest(source, env.work / "a.docx", mode=OcrMode.DISABLED), ProgressRecorder(), token)
    assert env.listing() == before
    assert sorted(Path(p).name for p in env.listing()) == ["a.pdf", "b.pdf"]
    env.assert_clean()
