"""«Unir» con páginas elegidas por archivo, con PyMuPDF y ``AtomicFileStore`` reales."""
from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from application.use_cases.merge_pdfs import MergeRequest
from domain.errors import EncryptedMergeNotAllowedError, OperationCancelledError, PageOutOfBounds, UnexpectedError
from domain.security import Password
from tests.integration.conftest import ProgressRecorder, RealEnv, sha256
from tests.support.pdf_factory import make_encrypted_pdf, make_text_pdf

pytestmark = pytest.mark.integration

SECRET = "Clave-Secreta ñ 2024!"


def page_texts(path: Path) -> list[str]:
    """Primera palabra del texto de cada página (los marcadores ``X-PAGINA-NN``)."""
    with pymupdf.open(str(path)) as doc:
        return [page.get_text().split()[0] for page in doc]


def owner_only_pdf(path: Path) -> Path:
    plain = make_text_pdf(path.with_name("_base_" + path.name), 2, prefix="R-")
    with pymupdf.open(str(plain)) as doc:
        doc.save(
            str(path),
            encryption=pymupdf.PDF_ENCRYPT_AES_256,
            owner_pw="solo-propietario",
            user_pw="",
            permissions=pymupdf.PDF_PERM_PRINT,
        )
    plain.unlink()
    return path


def test_a_selective_merge_writes_the_exact_pages_in_order(env: RealEnv) -> None:
    a = make_text_pdf(env.work / "a.pdf", 5, prefix="A-")
    b = make_text_pdf(env.work / "b.pdf", 2, prefix="B-")
    hashes = (sha256(a), sha256(b))
    result = env.merge.execute(
        MergeRequest(
            [a, b, a],
            env.work / "unido.pdf",
            range_texts=["2-3", None, None],
            page_selections=[None, None, (0,)],
        ),
        ProgressRecorder(),
        env.token(),
    )
    assert result.page_counts == (5,)
    assert page_texts(env.work / "unido.pdf") == [
        "A-PAGINA-02", "A-PAGINA-03", "B-PAGINA-01", "B-PAGINA-02", "A-PAGINA-01",
    ]
    assert (sha256(a), sha256(b)) == hashes  # los originales quedan intactos
    env.assert_clean()


def test_a_custom_order_with_repeated_pages_is_kept(env: RealEnv) -> None:
    a = make_text_pdf(env.work / "a.pdf", 4, prefix="A-")
    b = make_text_pdf(env.work / "b.pdf", 1, prefix="B-")
    env.merge.execute(
        MergeRequest([a, b], env.work / "orden.pdf", page_selections=[(3, 0, 3), None]),
        ProgressRecorder(),
        env.token(),
    )
    assert page_texts(env.work / "orden.pdf") == [
        "A-PAGINA-04", "A-PAGINA-01", "A-PAGINA-04", "B-PAGINA-01",
    ]


def test_without_selections_the_merge_is_exactly_as_before(env: RealEnv) -> None:
    a = make_text_pdf(env.work / "a.pdf", 2, prefix="A-")
    b = make_text_pdf(env.work / "b.pdf", 3, prefix="B-")
    result = env.merge.execute(
        MergeRequest([a, b], env.work / "completo.pdf"), ProgressRecorder(), env.token()
    )
    assert result.page_counts == (5,)
    assert page_texts(env.work / "completo.pdf") == [
        "A-PAGINA-01", "A-PAGINA-02", "B-PAGINA-01", "B-PAGINA-02", "B-PAGINA-03",
    ]


def test_progress_is_monotonic_up_to_the_end(env: RealEnv) -> None:
    a = make_text_pdf(env.work / "a.pdf", 4, prefix="A-")
    b = make_text_pdf(env.work / "b.pdf", 2, prefix="B-")
    progress = ProgressRecorder()
    env.merge.execute(
        MergeRequest([a, b], env.work / "p.pdf", range_texts=["1-2", None]), progress, env.token()
    )
    percents = [u.percent for u in progress.updates]
    assert percents == sorted(percents) and percents[-1] == 100


def test_the_adapter_refuses_an_encrypted_pdf_even_with_a_page_selection(env: RealEnv) -> None:
    plain = make_text_pdf(env.work / "normal.pdf", 2, prefix="N-")
    locked = make_encrypted_pdf(env.work / "cifrado.pdf", SECRET, 3)
    restricted = owner_only_pdf(env.work / "restringido.pdf")
    assert env.engine.authenticate(locked, Password(SECRET))  # contraseña recordada en la sesión
    hashes = (sha256(plain), sha256(locked), sha256(restricted))
    for encrypted in (locked, restricted):
        dest = env.work / "directo.pdf"
        with pytest.raises(EncryptedMergeNotAllowedError):
            env.engine.merge(
                [plain, encrypted], dest, ProgressRecorder(), env.token(), page_selections=[None, (0,)]
            )
        assert not dest.exists()
    other = env.engine.__class__()  # sin ninguna contraseña en sesión
    with pytest.raises(EncryptedMergeNotAllowedError):
        other.merge([locked], env.work / "directo.pdf", ProgressRecorder(), env.token(), page_selections=[(0, 1)])
    assert (sha256(plain), sha256(locked), sha256(restricted)) == hashes
    env.assert_clean()


@pytest.mark.parametrize(
    "selections",
    [[None, ()], [None, (3,)], [None, (-1,)], [(0,), (0, 7)]],
    ids=["vacía", "fuera-de-rango", "negativa", "una-fuera-de-rango"],
)
def test_the_adapter_turns_an_invalid_selection_into_a_controlled_error(
    env: RealEnv, selections: list[tuple[int, ...] | None]
) -> None:
    a = make_text_pdf(env.work / "a.pdf", 2, prefix="A-")
    b = make_text_pdf(env.work / "b.pdf", 3, prefix="B-")
    dest = env.work / "directo.pdf"
    with pytest.raises(UnexpectedError):
        env.engine.merge([a, b], dest, ProgressRecorder(), env.token(), page_selections=selections)
    assert not dest.exists()


def test_the_adapter_rejects_a_selection_list_of_another_length(env: RealEnv) -> None:
    a = make_text_pdf(env.work / "a.pdf", 2, prefix="A-")
    b = make_text_pdf(env.work / "b.pdf", 2, prefix="B-")
    with pytest.raises(UnexpectedError):
        env.engine.merge(
            [a, b], env.work / "directo.pdf", ProgressRecorder(), env.token(), page_selections=[None]
        )
    assert not (env.work / "directo.pdf").exists()


def test_the_use_case_reports_a_range_outside_the_file_before_writing(env: RealEnv) -> None:
    a = make_text_pdf(env.work / "a.pdf", 2, prefix="A-")
    b = make_text_pdf(env.work / "b.pdf", 3, prefix="B-")
    with pytest.raises(PageOutOfBounds) as info:
        env.merge.execute(
            MergeRequest([a, b], env.work / "unido.pdf", range_texts=[None, "2-9"]),
            ProgressRecorder(),
            env.token(),
        )
    assert (info.value.page, info.value.total) == (9, 3)
    assert not (env.work / "unido.pdf").exists()
    env.assert_clean()


def test_the_use_case_refuses_an_encrypted_pdf_that_comes_with_a_selection(env: RealEnv) -> None:
    from application.input_problems import InputProblemsError

    plain = make_text_pdf(env.work / "normal.pdf", 2, prefix="N-")
    locked = make_encrypted_pdf(env.work / "cifrado.pdf", SECRET, 2)
    assert env.engine.authenticate(locked, Password(SECRET))
    with pytest.raises(InputProblemsError) as info:
        env.merge.execute(
            MergeRequest([plain, locked], env.work / "unido.pdf", range_texts=[None, "1"]),
            ProgressRecorder(),
            env.token(),
        )
    assert [type(p) for p in info.value.problems] == [EncryptedMergeNotAllowedError]
    assert not (env.work / "unido.pdf").exists()
    env.assert_clean()


def test_cancelling_a_selective_merge_leaves_no_file(env: RealEnv) -> None:
    from application.cancellation import ThreadingCancellationToken

    a = make_text_pdf(env.work / "a.pdf", 4, prefix="A-")
    b = make_text_pdf(env.work / "b.pdf", 2, prefix="B-")
    token = ThreadingCancellationToken()
    token.cancel()
    with pytest.raises(OperationCancelledError):
        env.merge.execute(
            MergeRequest([a, b], env.work / "unido.pdf", range_texts=["1-2", None]),
            ProgressRecorder(),
            token,
        )
    assert not (env.work / "unido.pdf").exists()
    env.assert_clean()
