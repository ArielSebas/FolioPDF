"""Unir rechaza todo PDF cifrado, aunque la sesión recuerde su contraseña."""
from __future__ import annotations

import logging
from pathlib import Path

import pymupdf
import pytest

from application.input_problems import InputProblemsError
from application.messages_es import MessageCatalog
from application.use_cases.merge_pdfs import MergeRequest
from domain.errors import EncryptedMergeNotAllowedError, ErrorCode
from domain.security import Password
from tests.integration.conftest import ProgressRecorder, RealEnv, sha256
from tests.support.pdf_factory import make_encrypted_pdf, make_text_pdf

pytestmark = pytest.mark.integration

SECRET = "Clave-Secreta ñ 2024!"
EXPECTED = "está protegido con contraseña. Usa primero «Quitar contraseña» si deseas unirlo."


def owner_only_pdf(path: Path) -> Path:
    """Cifrado solo de permisos: se abre sin contraseña pero sigue cifrado."""
    plain = make_text_pdf(path.with_name("_base_" + path.name), 2)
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


def run_merge(env: RealEnv, sources: list[Path], name: str = "unido.pdf") -> InputProblemsError:
    with pytest.raises(InputProblemsError) as info:
        env.merge.execute(
            MergeRequest(sources=sources, destination=env.work / name), ProgressRecorder(), env.token()
        )
    return info.value


def test_a_protected_pdf_is_rejected_even_with_its_password_in_the_session(env: RealEnv) -> None:
    plain = make_text_pdf(env.work / "normal.pdf", 2)
    locked = make_encrypted_pdf(env.work / "cifrado.pdf", SECRET, 2)
    assert env.engine.authenticate(locked, Password(SECRET))  # contraseña guardada en sesión
    before = sha256(locked)
    error = run_merge(env, [plain, locked])
    assert [type(p) for p in error.problems] == [EncryptedMergeNotAllowedError]
    assert error.code is ErrorCode.MERGE_ENCRYPTED_NOT_ALLOWED
    assert not (env.work / "unido.pdf").exists()
    assert sha256(locked) == before
    env.assert_clean()


def test_a_protected_pdf_without_session_key_gets_the_same_clear_message(env: RealEnv) -> None:
    plain = make_text_pdf(env.work / "normal.pdf", 1)
    locked = make_encrypted_pdf(env.work / "cifrado.pdf", SECRET, 1)
    error = run_merge(env, [locked, plain])
    message = MessageCatalog().message_for(error)
    assert message == f"El archivo «cifrado.pdf» {EXPECTED}"
    assert not (env.work / "unido.pdf").exists()
    env.assert_clean()


def test_owner_only_encryption_is_rejected_too(env: RealEnv) -> None:
    plain = make_text_pdf(env.work / "normal.pdf", 1)
    restricted = owner_only_pdf(env.work / "restringido.pdf")
    with pymupdf.open(str(restricted)) as doc:
        # Se abre sola: PyMuPDF no lo marca como cifrado, pero el cifrado sigue ahí.
        assert not doc.needs_pass and not doc.is_encrypted
        assert doc.metadata and doc.metadata["encryption"]
    error = run_merge(env, [plain, restricted])
    assert [p.params["name"] for p in error.problems] == ["restringido.pdf"]
    assert not (env.work / "unido.pdf").exists()
    env.assert_clean()


def test_every_protected_file_is_reported_together(env: RealEnv) -> None:
    plain = make_text_pdf(env.work / "normal.pdf", 1)
    first = make_encrypted_pdf(env.work / "uno.pdf", SECRET, 1)
    second = owner_only_pdf(env.work / "dos.pdf")
    assert env.engine.authenticate(first, Password(SECRET))
    error = run_merge(env, [first, plain, second])
    assert [p.params["name"] for p in error.problems] == ["uno.pdf", "dos.pdf"]
    message = MessageCatalog().message_for(error)
    assert "«uno.pdf»" in message and "«dos.pdf»" in message and "Quitar contraseña" in message
    assert str(env.work) not in message and SECRET not in message
    assert not (env.work / "unido.pdf").exists()
    env.assert_clean()


def test_the_adapter_refuses_encrypted_inputs_as_defense_in_depth(env: RealEnv, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    plain = make_text_pdf(env.work / "normal.pdf", 1)
    locked = make_encrypted_pdf(env.work / "cifrado.pdf", SECRET, 1)
    assert env.engine.authenticate(locked, Password(SECRET))
    dest = env.work / "directo.pdf"
    with pytest.raises(EncryptedMergeNotAllowedError):
        env.engine.merge([plain, locked], dest, ProgressRecorder(), env.token())
    assert not dest.exists()
    with pytest.raises(EncryptedMergeNotAllowedError):  # sin clave en sesión
        other = env.engine.__class__()
        other.merge([locked], dest, ProgressRecorder(), env.token())
    assert not dest.exists()
    assert SECRET not in caplog.text and str(env.work) not in caplog.text


def test_plain_pdfs_still_merge_exactly_as_before(env: RealEnv) -> None:
    first = make_text_pdf(env.work / "a.pdf", 2)
    second = make_text_pdf(env.work / "b.pdf", 3)
    result = env.merge.execute(
        MergeRequest(sources=[first, second], destination=env.work / "unido.pdf"),
        ProgressRecorder(),
        env.token(),
    )
    assert result.page_counts == (5,)
    with pymupdf.open(str(env.work / "unido.pdf")) as doc:
        assert doc.page_count == 5 and not doc.is_encrypted
    env.assert_clean()
