"""Insertar páginas con PyMuPDF, Pillow y ``AtomicFileStore`` reales."""
from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest
from PIL import Image

from application.use_cases.insert_pages import (
    InsertImageSource,
    InsertPages,
    InsertPagesRequest,
    InsertPdfSource,
)
from domain.errors import EncryptedInsertNotAllowedError, ErrorCode
from domain.insert_pages import InsertPlacement
from domain.security import Password
from tests.integration.conftest import ProgressRecorder, RealEnv, sha256
from tests.support.pdf_factory import make_encrypted_pdf, make_text_pdf

pytestmark = pytest.mark.integration

SECRET = "Clave-Secreta ñ 2024!"
IMAGE = "IMAGEN"


def insert_use_case(env: RealEnv) -> InsertPages:
    return InsertPages(env.validator, env.engine, env.images, env.files, env.config)


def make_image(path: Path, kind: str, color: tuple[int, int, int]) -> Path:
    Image.new("RGB", (120, 160), color).save(path, format=kind)
    return path


def owner_only_pdf(path: Path) -> Path:
    plain = make_text_pdf(path.with_name("_base_" + path.name), 2, prefix="X-")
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


def describe(path: Path) -> list[str]:
    """Primera palabra del texto de cada página, o ``IMAGEN`` si solo lleva una imagen."""
    with pymupdf.open(str(path)) as doc:
        result: list[str] = []
        for page in doc:
            words = page.get_text().split()
            result.append(words[0] if words else (IMAGE if page.get_images() else "VACIA"))
        return result


def run(
    env: RealEnv,
    base: Path,
    items: list[InsertPdfSource | InsertImageSource],
    placement: InsertPlacement,
    reference: int | None = None,
    name: str = "resultado.pdf",
) -> Path:
    result = insert_use_case(env).execute(
        InsertPagesRequest(base, items, placement, env.work / name, reference_page=reference),
        ProgressRecorder(),
        env.token(),
    )
    assert result.outputs == (env.work / name,)
    return result.outputs[0]


@pytest.mark.parametrize(
    ("placement", "reference", "expected"),
    [
        (InsertPlacement.BEGINNING, None, ["E-PAGINA-01", "E-PAGINA-02", "B-PAGINA-01", "B-PAGINA-02", "B-PAGINA-03"]),
        (InsertPlacement.BEFORE_PAGE, 2, ["B-PAGINA-01", "E-PAGINA-01", "E-PAGINA-02", "B-PAGINA-02", "B-PAGINA-03"]),
        (InsertPlacement.AFTER_PAGE, 2, ["B-PAGINA-01", "B-PAGINA-02", "E-PAGINA-01", "E-PAGINA-02", "B-PAGINA-03"]),
        (InsertPlacement.END, None, ["B-PAGINA-01", "B-PAGINA-02", "B-PAGINA-03", "E-PAGINA-01", "E-PAGINA-02"]),
    ],
)
def test_the_four_positions_give_the_exact_page_order(
    env: RealEnv, placement: InsertPlacement, reference: int | None, expected: list[str]
) -> None:
    base = make_text_pdf(env.work / "base.pdf", 3, prefix="B-")
    external = make_text_pdf(env.work / "externo.pdf", 2, prefix="E-")
    hashes = (sha256(base), sha256(external))
    out = run(env, base, [InsertPdfSource(external)], placement, reference)
    assert describe(out) == expected
    assert (sha256(base), sha256(external)) == hashes  # los originales no cambian
    env.assert_clean()


def test_a_range_and_a_custom_order_are_respected(env: RealEnv) -> None:
    base = make_text_pdf(env.work / "base.pdf", 2, prefix="B-")
    external = make_text_pdf(env.work / "externo.pdf", 4, prefix="E-")
    out = run(
        env,
        base,
        [InsertPdfSource(external, range_text="2-3"), InsertPdfSource(external, pages=(3, 0))],
        InsertPlacement.AFTER_PAGE,
        1,
    )
    assert describe(out) == [
        "B-PAGINA-01", "E-PAGINA-02", "E-PAGINA-03", "E-PAGINA-04", "E-PAGINA-01", "B-PAGINA-02",
    ]
    env.assert_clean()


def test_real_jpg_and_png_images_become_pages_in_order_with_pdfs(env: RealEnv) -> None:
    base = make_text_pdf(env.work / "base.pdf", 2, prefix="B-")
    external = make_text_pdf(env.work / "externo.pdf", 1, prefix="E-")
    png = make_image(env.work / "foto uno.png", "PNG", (200, 30, 30))
    jpg = make_image(env.work / "foto dos.jpg", "JPEG", (30, 30, 200))
    image_hashes = (sha256(png), sha256(jpg))
    out = run(
        env,
        base,
        [InsertImageSource(png), InsertPdfSource(external), InsertImageSource(jpg)],
        InsertPlacement.BEFORE_PAGE,
        2,
    )
    assert describe(out) == ["B-PAGINA-01", IMAGE, "E-PAGINA-01", IMAGE, "B-PAGINA-02"]
    assert (sha256(png), sha256(jpg)) == image_hashes
    env.assert_clean()


def test_an_encrypted_external_pdf_is_rejected_even_with_its_password_in_the_session(env: RealEnv) -> None:
    base = make_text_pdf(env.work / "base.pdf", 2, prefix="B-")
    locked = make_encrypted_pdf(env.work / "cifrado.pdf", SECRET, 2)
    assert env.engine.authenticate(locked, Password(SECRET))
    hashes = (sha256(base), sha256(locked))
    with pytest.raises(EncryptedInsertNotAllowedError) as info:
        run(env, base, [InsertPdfSource(locked)], InsertPlacement.END)
    assert info.value.code is ErrorCode.INSERT_ENCRYPTED_NOT_ALLOWED
    assert not (env.work / "resultado.pdf").exists()
    assert (sha256(base), sha256(locked)) == hashes
    env.assert_clean()


def test_a_permissions_only_external_pdf_is_rejected(env: RealEnv) -> None:
    base = make_text_pdf(env.work / "base.pdf", 2, prefix="B-")
    restricted = owner_only_pdf(env.work / "restringido.pdf")
    with pytest.raises(EncryptedInsertNotAllowedError):
        run(env, base, [InsertPdfSource(restricted)], InsertPlacement.END)
    assert not (env.work / "resultado.pdf").exists()
    env.assert_clean()


def test_the_adapter_refuses_encrypted_parts_as_defense_in_depth(env: RealEnv) -> None:
    base = make_text_pdf(env.work / "base.pdf", 2, prefix="B-")
    locked = make_encrypted_pdf(env.work / "cifrado.pdf", SECRET, 1)
    restricted = owner_only_pdf(env.work / "restringido.pdf")
    assert env.engine.authenticate(locked, Password(SECRET))
    for part in (locked, restricted):
        dest = env.work / "directo.pdf"
        with env.engine.open(base) as doc:
            with pytest.raises(EncryptedInsertNotAllowedError):
                env.engine.insert_pages(doc, 1, [(part, (0,))], dest, ProgressRecorder(), env.token())
        assert not dest.exists()  # el adaptador solo guarda al final


def test_a_protected_base_authenticated_in_the_session_gives_a_copy_without_password(env: RealEnv) -> None:
    locked_base = make_encrypted_pdf(env.work / "base cifrada.pdf", SECRET, 3)
    external = make_text_pdf(env.work / "externo.pdf", 1, prefix="E-")
    assert env.engine.authenticate(locked_base, Password(SECRET))
    hashes = (sha256(locked_base), sha256(external))
    out = run(env, locked_base, [InsertPdfSource(external)], InsertPlacement.AFTER_PAGE, 1)
    with pymupdf.open(str(out)) as doc:
        assert not doc.needs_pass and not doc.is_encrypted  # se abre sin contraseña
        assert doc.page_count == 4
        assert "E-PAGINA-01" in doc[1].get_text()
    assert (sha256(locked_base), sha256(external)) == hashes  # el original sigue cifrado e intacto
    with pymupdf.open(str(locked_base)) as doc:
        assert doc.needs_pass
    env.assert_clean()


def test_progress_and_cancellation_leave_no_temporary_files(env: RealEnv) -> None:
    from application.cancellation import ThreadingCancellationToken
    from domain.errors import OperationCancelledError

    base = make_text_pdf(env.work / "base.pdf", 3, prefix="B-")
    external = make_text_pdf(env.work / "externo.pdf", 3, prefix="E-")
    token = ThreadingCancellationToken()
    token.cancel()
    with pytest.raises(OperationCancelledError):
        insert_use_case(env).execute(
            InsertPagesRequest(base, [InsertPdfSource(external)], InsertPlacement.END, env.work / "r.pdf"),
            ProgressRecorder(),
            token,
        )
    assert not (env.work / "r.pdf").exists()
    env.assert_clean()
    progress = ProgressRecorder()
    insert_use_case(env).execute(
        InsertPagesRequest(base, [InsertPdfSource(external)], InsertPlacement.END, env.work / "r.pdf"),
        progress,
        env.token(),
    )
    assert [u.done_units for u in progress.updates if u.stage == "Insertando páginas"] == [1, 2, 3]
