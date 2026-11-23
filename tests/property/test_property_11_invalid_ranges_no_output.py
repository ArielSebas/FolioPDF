"""Property 11: Rangos inválidos no generan salida en extraer, cortar, eliminar, rotar y convertir.

Incluye también la exportación a imágenes, que comparte la regla (requisito 8.3).

**Validates: Requirements 2.7, 4.4, 6.3, 8.3**
"""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from application.use_cases.extract_pages import PageSelectionRequest
from application.use_cases.pdf_to_images import ImageExportRequest
from application.use_cases.convert_to_word import WordRequest
from application.use_cases.rotate_pages import RotateRequest
from application.use_cases.split_pdf import SplitRequest
from domain.errors import ErrorCode, FolioError
from tests.support.strategies import invalid_range_texts
from tests.support.use_case_env import UseCaseEnv, noop_progress

SRC = Path("C:/docs/doc.pdf")
OUT = Path("C:/docs/out.pdf")
RANGE_CODES = {
    ErrorCode.EMPTY_RANGE,
    ErrorCode.RANGE_SYNTAX,
    ErrorCode.INVERTED_RANGE,
    ErrorCode.PAGE_OUT_OF_BOUNDS,
}

Runner = Callable[[UseCaseEnv, str], object]


def _extract(env: UseCaseEnv, text: str) -> object:
    return env.extract.execute(PageSelectionRequest(SRC, OUT, text), noop_progress, env.token)


def _delete(env: UseCaseEnv, text: str) -> object:
    return env.delete.execute(PageSelectionRequest(SRC, OUT, text), noop_progress, env.token)


def _split(env: UseCaseEnv, text: str) -> object:
    request = SplitRequest(SRC, Path("C:/docs"), ["1", text])
    return env.split.execute(request, noop_progress, env.token)


def _rotate(env: UseCaseEnv, text: str) -> object:
    request = RotateRequest(SRC, OUT, 90, text)
    return env.rotate.execute(request, noop_progress, env.token)


def _word(env: UseCaseEnv, text: str) -> object:
    request = WordRequest(SRC, Path("C:/docs/out.docx"), text)
    return env.word.execute(request, noop_progress, env.token)


def _images(env: UseCaseEnv, text: str) -> object:
    request = ImageExportRequest(SRC, Path("C:/docs"), text)
    return env.to_images.execute(request, noop_progress, env.token)


CASES: dict[str, Runner] = {
    "extract": _extract,
    "delete": _delete,
    "split": _split,
    "rotate": _rotate,
    "word": _word,
    "images": _images,
}


@pytest.mark.parametrize("name", list(CASES))
@given(total=st.integers(min_value=1, max_value=40), data=st.data())
def test_property_11_invalid_range_fails_without_output(
    name: str, total: int, data: st.DataObject
) -> None:
    env = UseCaseEnv()
    env.add_pdf(SRC, total)
    text = data.draw(invalid_range_texts(total))
    before = env.snapshot()

    with pytest.raises(FolioError) as info:
        CASES[name](env, text)

    assert info.value.code in RANGE_CODES
    assert info.value.params["total"] == total
    assert not env.began_write()
    assert "pdf.set_rotations" not in env.log.entries
    assert env.log.names("ocr.") == []
    env.assert_nothing_left(before)  # ni salidas ni cambios en el original