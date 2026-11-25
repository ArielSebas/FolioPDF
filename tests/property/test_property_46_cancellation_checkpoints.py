"""Property 46: La cancelación se detiene en el siguiente checkpoint sin salidas.

Con ``CountdownToken(k)`` y ``k`` entre 0 y ``n``, cada caso de uso con bucle por página se
cancela, procesa como máximo ``k`` páginas (una actualización de progreso por página tras
pasar su checkpoint), y no deja archivo final, carpeta ni temporal; los originales no cambian.

**Validates: Requirements 12.4, 12.5, 12.8**
"""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from application.cancellation import CancellationToken
from application.operation_state import OperationState, OperationStateMachine
from application.progress import ProgressCallback
from application.use_cases.convert_to_word import WordRequest
from application.use_cases.extract_pages import PageSelectionRequest
from application.use_cases.images_to_pdf import ImagesToPdfRequest
from application.use_cases.make_searchable import SearchableRequest
from application.use_cases.merge_pdfs import MergeRequest
from application.use_cases.pdf_to_images import ImageExportRequest
from application.use_cases.rotate_pages import RotateRequest
from application.use_cases.split_pdf import SplitRequest
from domain.errors import OperationCancelledError
from domain.progress import ProgressUpdate
from domain.scan_policy import PageClass
from tests.support.fakes import CountdownToken
from tests.support.use_case_env import UseCaseEnv

SRC = Path("C:/docs/doc.pdf")
OUT = Path("C:/docs/out.pdf")
PARENT = Path("C:/docs")

Run = Callable[[ProgressCallback, CancellationToken], object]


def _prepare(name: str, env: UseCaseEnv, n: int) -> Run:
    """Deja el entorno listo y devuelve la operación; cada una recorre ``n`` páginas o más."""
    if name == "merge":
        sources = [Path(f"C:/docs/m{i}.pdf") for i in range(max(2, n))]
        for source in sources:
            env.add_pdf(source, 1)
        return lambda pr, tok: env.merge.execute(MergeRequest(sources, OUT), pr, tok)
    if name == "images_to_pdf":
        images = [Path(f"C:/img/i{i}.png") for i in range(n)]
        for image in images:
            env.add_image(image)
        return lambda pr, tok: env.from_images.execute(ImagesToPdfRequest(images, OUT), pr, tok)
    scanned = PageClass.SCANNED if name in {"word", "searchable"} else PageClass.TEXT
    env.add_pdf(SRC, n + 1 if name == "delete" else n, scanned)
    runs: dict[str, Run] = {
        "extract": lambda pr, tok: env.extract.execute(
            PageSelectionRequest(SRC, OUT, f"1-{n}"), pr, tok
        ),
        "delete": lambda pr, tok: env.delete.execute(
            PageSelectionRequest(SRC, OUT, "1"), pr, tok
        ),
        "split": lambda pr, tok: env.split.execute(
            SplitRequest(SRC, PARENT, [f"1-{n}"]), pr, tok
        ),
        "rotate": lambda pr, tok: env.rotate.execute(RotateRequest(SRC, OUT, 90), pr, tok),
        "word": lambda pr, tok: env.word.execute(
            WordRequest(SRC, Path("C:/docs/out.docx")), pr, tok
        ),
        "searchable": lambda pr, tok: env.searchable.execute(
            SearchableRequest(SRC, OUT), pr, tok
        ),
        "to_images": lambda pr, tok: env.to_images.execute(
            ImageExportRequest(SRC, PARENT), pr, tok
        ),
    }
    return runs[name]


CASES = [
    "merge", "extract", "delete", "split", "rotate", "word", "searchable", "to_images",
    "images_to_pdf",
]


@pytest.mark.parametrize("name", CASES)
@given(n=st.integers(min_value=1, max_value=8), data=st.data())
def test_property_46_cancellation_stops_at_the_next_checkpoint(
    name: str, n: int, data: st.DataObject
) -> None:
    k = data.draw(st.integers(min_value=0, max_value=n))
    env = UseCaseEnv()
    run = _prepare(name, env, n)
    before = env.snapshot()
    updates: list[ProgressUpdate] = []
    token = CountdownToken(k)
    machine = OperationStateMachine()
    machine.start()

    try:
        run(updates.append, token)
    except OperationCancelledError:
        machine.request_cancel()
        machine.finish_cancelled()
    else:
        machine.finish_ok()

    assert machine.state is OperationState.CANCELLED
    # Un aviso de inicio de etapa (``step_done == 0``) no es una página procesada.
    processed = [update for update in updates if update.step_done != 0]
    assert len(processed) <= k  # como máximo k páginas procesadas
    assert token.checkpoints <= k + 1  # se detiene en el primer checkpoint cancelado
    env.assert_nothing_left(before)