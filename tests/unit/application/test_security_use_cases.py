"""Proteger y quitar contraseña con motor y almacén simulados: orden, atomicidad y errores."""
from __future__ import annotations

from pathlib import Path

import pytest

from application.use_cases.protect_pdf import ProtectRequest
from application.use_cases.unlock_pdf import PdfProtection, UnlockRequest
from domain.errors import (
    DestinationExistsError,
    DestinationIsSourceError,
    OperationCancelledError,
    PasswordProtectedError,
    PdfNotProtectedError,
    WrongPasswordError,
)
from domain.security import Password, PdfPermissions, ProtectPdfOptions
from tests.support.fakes import FakePage
from tests.support.use_case_env import UseCaseEnv, noop_progress

SOURCE = Path("C:/docs/informe.pdf")
LOCKED = Path("C:/docs/cifrado.pdf")
OUT = Path("C:/docs/informe_protegido.pdf")
SECRET = "Clave-de-prueba-4471"


def options(**permissions: bool) -> ProtectPdfOptions:
    return ProtectPdfOptions.create(SECRET, SECRET, **permissions)


@pytest.fixture
def env() -> UseCaseEnv:
    env = UseCaseEnv()
    env.add_pdf(SOURCE, 4)
    env.engine.add_encrypted_document(LOCKED, [FakePage("c#1"), FakePage("c#2")], "actual")
    return env


# --- Proteger ---------------------------------------------------------------------------------


def test_protect_writes_the_copy_atomically_and_reports_the_result(env: UseCaseEnv) -> None:
    before = env.snapshot()
    result = env.protect.execute(
        ProtectRequest(SOURCE, OUT, options(allow_print=False)), noop_progress, env.token
    )
    assert result.output_path == OUT and result.pages_processed == 4
    assert result.permissions == PdfPermissions(allow_print=False, allow_copy=True)
    assert OUT in env.files.files and env.files.files[SOURCE] == before[0][SOURCE]
    assert env.files.leftover_temps() == [] and env.files.journal == []
    (call,) = env.engine.protect_calls
    assert call[0] == SOURCE and call[1].password.reveal() == SECRET


def test_protect_never_overwrites_the_source_or_an_existing_file(env: UseCaseEnv) -> None:
    with pytest.raises(DestinationIsSourceError):
        env.protect.execute(ProtectRequest(SOURCE, SOURCE, options(), overwrite=True), noop_progress, env.token)
    env.add_pdf(OUT, 1)
    before = env.snapshot()
    with pytest.raises(DestinationExistsError):
        env.protect.execute(ProtectRequest(SOURCE, OUT, options()), noop_progress, env.token)
    env.assert_nothing_left(before)
    assert env.engine.protect_calls == []


def test_protect_requires_the_current_password_of_an_encrypted_source(env: UseCaseEnv) -> None:
    before = env.snapshot()
    with pytest.raises(PasswordProtectedError):
        env.protect.execute(ProtectRequest(LOCKED, OUT, options()), noop_progress, env.token)
    env.assert_nothing_left(before)
    assert not env.began_write()

    assert env.engine.authenticate(LOCKED, Password("actual"))
    result = env.protect.execute(ProtectRequest(LOCKED, OUT, options()), noop_progress, env.token)
    assert result.pages_processed == 2 and OUT in env.files.files


def test_cancelling_protect_leaves_nothing(env: UseCaseEnv) -> None:
    before = env.snapshot()
    env.token.cancel()
    with pytest.raises(OperationCancelledError):
        env.protect.execute(ProtectRequest(SOURCE, OUT, options()), noop_progress, env.token)
    env.assert_nothing_left(before)


# --- Quitar contraseña ----------------------------------------------------------------------


def test_unlock_with_the_right_password_writes_the_copy(env: UseCaseEnv) -> None:
    out = Path("C:/docs/cifrado_sin_contrasena.pdf")
    result = env.unlock.execute(
        UnlockRequest(LOCKED, out, Password("actual")), noop_progress, env.token
    )
    assert result.output_path == out and result.pages_processed == 2
    assert out in env.files.files and env.files.leftover_temps() == []


def test_unlock_with_a_wrong_password_leaves_no_output_and_no_temporaries(env: UseCaseEnv) -> None:
    before = env.snapshot()
    with pytest.raises(WrongPasswordError):
        env.unlock.execute(
            UnlockRequest(LOCKED, Path("C:/docs/x.pdf"), Password("equivocada")),
            noop_progress,
            env.token,
        )
    env.assert_nothing_left(before)
    assert not env.began_write() and env.engine.unlock_calls == []


def test_unlock_of_a_pdf_without_password_fails_with_a_clear_error(env: UseCaseEnv) -> None:
    before = env.snapshot()
    with pytest.raises(PdfNotProtectedError):
        env.unlock.execute(
            UnlockRequest(SOURCE, Path("C:/docs/x.pdf"), Password("lo que sea")),
            noop_progress,
            env.token,
        )
    env.assert_nothing_left(before)


def test_unlock_without_a_password_needs_the_session(env: UseCaseEnv) -> None:
    request = UnlockRequest(LOCKED, Path("C:/docs/x.pdf"))
    with pytest.raises(PasswordProtectedError):
        env.unlock.execute(request, noop_progress, env.token)
    env.engine.authenticate(LOCKED, Password("actual"))
    assert env.unlock.execute(request, noop_progress, env.token).pages_processed == 2


def test_unlock_cancelled_leaves_nothing(env: UseCaseEnv) -> None:
    before = env.snapshot()
    env.token.cancel()
    with pytest.raises(OperationCancelledError):
        env.unlock.execute(
            UnlockRequest(LOCKED, Path("C:/docs/x.pdf"), Password("actual")), noop_progress, env.token
        )
    env.assert_nothing_left(before)


def test_protection_of_tells_what_to_ask(env: UseCaseEnv) -> None:
    assert env.unlock.protection_of(SOURCE) is PdfProtection.NOT_PROTECTED
    assert env.unlock.protection_of(LOCKED) is PdfProtection.NEEDS_PASSWORD
    env.engine.authenticate(LOCKED, Password("actual"))
    assert env.unlock.protection_of(LOCKED) is PdfProtection.OPEN_IN_SESSION


def test_the_request_repr_hides_the_password(env: UseCaseEnv) -> None:
    text = repr(UnlockRequest(LOCKED, OUT, Password(SECRET))) + repr(
        ProtectRequest(SOURCE, OUT, options())
    )
    assert SECRET not in text
