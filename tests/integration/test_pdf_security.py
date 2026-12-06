"""Proteger y quitar contraseña con PyMuPDF real: AES-256, permisos, texto e índice, errores
sin archivos residuales y ningún rastro de la contraseña en registros, errores ni archivos."""
from __future__ import annotations

import logging
import traceback
from pathlib import Path

import pymupdf
import pytest

from application.input_problems import InputProblemsError
from application.use_cases.compress_pdf import CompressRequest
from application.use_cases.extract_pages import PageSelectionRequest
from application.use_cases.convert_to_word import WordRequest
from application.use_cases.merge_pdfs import MergeRequest
from application.use_cases.protect_pdf import ProtectRequest
from application.use_cases.unlock_pdf import PdfProtection, UnlockRequest
from domain.errors import (
    DestinationExistsError,
    DestinationIsSourceError,
    EncryptedMergeNotAllowedError,
    OperationCancelledError,
    PasswordProtectedError,
    PdfNotProtectedError,
    WrongPasswordError,
)
from domain.security import Password, ProtectPdfOptions
from infrastructure.pdf.pymupdf_adapter import PyMuPdfAdapter
from tests.integration.conftest import ProgressRecorder, RealEnv, sha256
from tests.support.pdf_factory import make_encrypted_pdf, make_text_pdf, page_marker

pytestmark = pytest.mark.integration

SECRET = "Clave-Secreta ñ 2024!"
OTHER = "otra clave distinta 77"
WRONG_KEY = "incorrecta-5519"


def make_source(env: RealEnv, name: str = "informe.pdf", pages: int = 3) -> Path:
    path = make_text_pdf(env.work / name, pages)
    with pymupdf.open(str(path)) as doc:
        doc.set_toc([[1, "Capítulo uno", 1], [2, "Sección", 2], [1, "Capítulo dos", 3]])
        doc.saveIncr()
    return path


def options(password: str = SECRET, **permissions: bool) -> ProtectPdfOptions:
    return ProtectPdfOptions.create(password, password, **permissions)


def protect(
    env: RealEnv, source: Path, name: str = "protegido.pdf", opts: ProtectPdfOptions | None = None
) -> Path:
    request = ProtectRequest(source, env.work / name, opts if opts is not None else options())
    result = env.protect.execute(request, ProgressRecorder(), env.token())
    assert result.output_path == env.work / name
    return result.output_path


def unlock(env: RealEnv, source: Path, password: str | None, name: str = "libre.pdf") -> Path:
    request = UnlockRequest(
        source, env.work / name, Password(password) if password is not None else None
    )
    return env.unlock.execute(request, ProgressRecorder(), env.token()).output_path


# --- Proteger ---------------------------------------------------------------------------------


def test_protect_creates_an_aes256_pdf_that_needs_the_password(env: RealEnv) -> None:
    source = make_source(env)
    output = protect(env, source)

    with pymupdf.open(str(output)) as doc:
        assert doc.needs_pass and doc.is_encrypted
        assert doc.authenticate("contraseña equivocada") == 0
        assert doc.authenticate(SECRET) > 0
        assert "AES" in doc.metadata["encryption"] and "256" in doc.metadata["encryption"]
    env.assert_clean()


def test_a_protected_pdf_does_not_open_without_the_password_in_the_engine(env: RealEnv) -> None:
    output = protect(env, make_source(env))
    info = env.engine.inspect(output)
    assert info.is_encrypted and info.needs_password
    with pytest.raises(PasswordProtectedError):
        env.engine.open(output)
    with pytest.raises(PasswordProtectedError):
        env.validator.execute(output)


def test_the_protected_pdf_keeps_text_toc_and_pages(env: RealEnv) -> None:
    output = protect(env, make_source(env))
    with pymupdf.open(str(output)) as doc:
        assert doc.authenticate(SECRET) > 0
        assert doc.page_count == 3
        assert [page_marker(n + 1) in doc[n].get_text() for n in range(3)] == [True] * 3
        assert doc.get_toc() == [[1, "Capítulo uno", 1], [2, "Sección", 2], [1, "Capítulo dos", 3]]


@pytest.mark.parametrize("allow_print", [True, False])
@pytest.mark.parametrize("allow_copy", [True, False])
def test_the_permission_flags_are_written_as_configured(
    env: RealEnv, allow_print: bool, allow_copy: bool
) -> None:
    output = protect(env, make_source(env), opts=options(allow_print=allow_print, allow_copy=allow_copy))
    with pymupdf.open(str(output)) as doc:
        assert doc.authenticate(SECRET) > 0
        permissions = doc.permissions
        assert bool(permissions & pymupdf.PDF_PERM_PRINT) is allow_print
        assert bool(permissions & pymupdf.PDF_PERM_COPY) is allow_copy
        assert permissions & pymupdf.PDF_PERM_ACCESSIBILITY  # nunca se restringe


def test_protect_never_touches_the_original_or_overwrites_silently(env: RealEnv) -> None:
    source = make_source(env)
    before = sha256(source)
    output = protect(env, source)
    assert sha256(source) == before
    existing = sha256(output)

    with pytest.raises(DestinationExistsError):
        env.protect.execute(
            ProtectRequest(source, output, options(OTHER)), ProgressRecorder(), env.token()
        )
    with pytest.raises(DestinationIsSourceError):
        env.protect.execute(
            ProtectRequest(source, source, options(), overwrite=True), ProgressRecorder(), env.token()
        )
    assert sha256(output) == existing and sha256(source) == before
    env.assert_clean()


def test_cancelling_leaves_no_output_and_no_temporaries(env: RealEnv) -> None:
    source = make_source(env)
    listing = env.listing()
    token = env.token()
    token.cancel()
    with pytest.raises(OperationCancelledError):
        env.protect.execute(
            ProtectRequest(source, env.work / "protegido.pdf", options()), ProgressRecorder(), token
        )
    assert env.listing() == listing
    env.assert_clean()


def test_cancelling_halfway_discards_the_temporary(env: RealEnv) -> None:
    source = make_source(env)
    listing = env.listing()
    token = env.token()

    def cancel_after_first_step(update: object) -> None:
        token.cancel()

    with pytest.raises(OperationCancelledError):
        env.protect.execute(
            ProtectRequest(source, env.work / "protegido.pdf", options()),
            cancel_after_first_step,
            token,
        )
    assert env.listing() == listing
    env.assert_clean()


def test_protecting_an_already_protected_pdf_requires_its_current_password(env: RealEnv) -> None:
    locked = make_encrypted_pdf(env.work / "cifrado.pdf", "actual", pages=2)
    listing = env.listing()
    with pytest.raises(PasswordProtectedError):
        env.protect.execute(
            ProtectRequest(locked, env.work / "nuevo.pdf", options()), ProgressRecorder(), env.token()
        )
    assert env.listing() == listing
    env.assert_clean()

    assert env.engine.authenticate(locked, Password("actual"))
    output = protect(env, locked, "nuevo.pdf", options(OTHER))
    with pymupdf.open(str(output)) as doc:
        assert doc.authenticate("actual") == 0  # la contraseña anterior ya no sirve
        assert doc.authenticate(OTHER) > 0


def test_protect_reports_progress_up_to_the_end(env: RealEnv) -> None:
    source = make_source(env)
    recorder = ProgressRecorder()
    env.protect.execute(
        ProtectRequest(source, env.work / "p.pdf", options()), recorder, env.token()
    )
    done = [update.done_units for update in recorder.updates]
    assert done == sorted(done) and recorder.updates[-1].done_units == recorder.updates[-1].total_units


# --- Quitar contraseña ----------------------------------------------------------------------


def test_unlock_with_the_right_password_makes_a_readable_copy(env: RealEnv) -> None:
    protected = protect(env, make_source(env))
    before = sha256(protected)
    output = unlock(env, protected, SECRET)

    with pymupdf.open(str(output)) as doc:
        assert not doc.needs_pass and not doc.is_encrypted
        assert doc.page_count == 3 and page_marker(2) in doc[1].get_text()
        assert doc.get_toc() == [[1, "Capítulo uno", 1], [2, "Sección", 2], [1, "Capítulo dos", 3]]
    assert not env.engine.inspect(output).is_encrypted
    assert sha256(protected) == before  # el original protegido no cambia
    env.assert_clean()


def test_unlock_works_even_when_printing_and_copying_were_restricted(env: RealEnv) -> None:
    protected = protect(env, make_source(env), opts=options(allow_print=False, allow_copy=False))
    output = unlock(env, protected, SECRET)
    with pymupdf.open(str(output)) as doc:
        assert not doc.needs_pass and doc.permissions & pymupdf.PDF_PERM_PRINT


def test_unlock_with_a_wrong_password_leaves_no_files(env: RealEnv) -> None:
    protected = protect(env, make_source(env))
    listing = env.listing()
    with pytest.raises(WrongPasswordError):
        unlock(env, protected, "incorrecta")
    assert env.listing() == listing
    env.assert_clean()


def test_unlock_of_a_pdf_without_password_fails_cleanly(env: RealEnv) -> None:
    plain = make_source(env)
    listing = env.listing()
    with pytest.raises(PdfNotProtectedError) as info:
        unlock(env, plain, "lo que sea")
    assert info.value.params == {"name": plain.name}
    assert env.listing() == listing
    env.assert_clean()


def test_unlock_cancelled_leaves_nothing(env: RealEnv) -> None:
    protected = protect(env, make_source(env))
    listing = env.listing()
    token = env.token()
    token.cancel()
    with pytest.raises(OperationCancelledError):
        env.unlock.execute(
            UnlockRequest(protected, env.work / "libre.pdf", Password(SECRET)),
            ProgressRecorder(),
            token,
        )
    assert env.listing() == listing
    env.assert_clean()


def test_unlock_uses_the_session_password_of_an_open_document(env: RealEnv) -> None:
    protected = protect(env, make_source(env))
    assert env.unlock.protection_of(protected) is PdfProtection.NEEDS_PASSWORD
    assert env.engine.authenticate(protected, Password(SECRET))
    assert env.unlock.protection_of(protected) is PdfProtection.OPEN_IN_SESSION
    output = unlock(env, protected, None)
    assert not env.engine.inspect(output).is_encrypted
    assert env.unlock.protection_of(output) is PdfProtection.NOT_PROTECTED


def test_a_unicode_password_survives_a_full_round_trip(env: RealEnv) -> None:
    password = "contraseña ñandú 日本 ✓"
    protected = protect(env, make_source(env), opts=options(password))
    with pymupdf.open(str(protected)) as doc:
        assert doc.authenticate(password) > 0
    assert env.engine.inspect(unlock(env, protected, password)).page_count == 3


# --- Contraseñas en memoria de la sesión ----------------------------------------------------------


def test_authenticate_remembers_only_a_correct_password_in_memory(env: RealEnv) -> None:
    protected = protect(env, make_source(env))
    assert env.engine.authenticate(protected, Password("mala")) is False
    assert env.engine.inspect(protected).needs_password

    assert env.engine.authenticate(protected, Password(SECRET)) is True
    info = env.engine.inspect(protected)
    assert info.is_encrypted and not info.needs_password and info.page_count == 3
    with env.engine.open(protected) as handle:
        assert env.engine.render_page(handle, 0, 5000).width_px > 0
        assert env.engine.read_toc(handle)[0].title == "Capítulo uno"

    env.engine.forget_password(protected)
    assert env.engine.inspect(protected).needs_password
    with pytest.raises(PasswordProtectedError):
        env.engine.open(protected)


def test_inspect_with_an_explicit_password_does_not_remember_it(env: RealEnv) -> None:
    protected = protect(env, make_source(env))
    assert not env.engine.inspect(protected, Password(SECRET)).needs_password
    assert env.engine.inspect(protected).needs_password


def test_sessions_do_not_share_passwords_between_engines(env: RealEnv) -> None:
    protected = protect(env, make_source(env))
    assert env.engine.authenticate(protected, Password(SECRET))
    assert PyMuPdfAdapter().inspect(protected).needs_password


def test_other_tools_work_on_an_opened_protected_pdf_and_write_unprotected_copies(
    env: RealEnv,
) -> None:
    protected = protect(env, make_source(env))
    assert env.engine.authenticate(protected, Password(SECRET))

    extracted = env.extract.execute(
        PageSelectionRequest(
            source=protected, destination=env.work / "extraido.pdf", range_text="1-2"
        ),
        ProgressRecorder(),
        env.token(),
    )
    compressed = env.compress.execute(
        CompressRequest(protected, env.work / "comprimido.pdf"), ProgressRecorder(), env.token()
    )
    for path, pages in ((extracted.outputs[0], 2), (compressed.output_path, 3)):
        with pymupdf.open(str(path)) as doc:
            assert not doc.needs_pass and doc.page_count == pages
    env.assert_clean()


def test_word_conversion_uses_the_session_password_of_the_open_document(env: RealEnv) -> None:
    protected = protect(env, make_source(env, pages=2))
    with pytest.raises(PasswordProtectedError):
        env.word.execute(
            WordRequest(protected, env.work / "sin-clave.docx"), ProgressRecorder(), env.token()
        )
    assert env.engine.authenticate(protected, Password(SECRET))
    result = env.word.execute(
        WordRequest(protected, env.work / "con-clave.docx"), ProgressRecorder(), env.token()
    )
    assert result.outputs == (env.work / "con-clave.docx",) and result.outputs[0].stat().st_size > 0
    assert not (env.work / "sin-clave.docx").exists()
    env.assert_clean()


def test_other_tools_fail_with_a_clear_error_on_a_protected_pdf_not_opened(env: RealEnv) -> None:
    protected = protect(env, make_source(env))
    with pytest.raises(InputProblemsError) as info:
        env.merge.execute(
            MergeRequest(sources=[protected, protected], destination=env.work / "unido.pdf"),
            ProgressRecorder(),
            env.token(),
        )
    # Unir rechaza todo PDF cifrado, con o sin clave en sesión: hay que quitar la contraseña antes.
    assert all(isinstance(problem, EncryptedMergeNotAllowedError) for problem in info.value.problems)
    env.assert_clean()


# --- Ni un rastro de la contraseña --------------------------------------------------------------------


def _all_text(*parts: object) -> str:
    return "\n".join(str(part) for part in parts)


def test_the_password_never_appears_in_logs_errors_or_files(
    env: RealEnv, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    secret = "ultra-secreta-7731"
    request = ProtectRequest(make_source(env), env.work / "p.pdf", options(secret))
    result = env.protect.execute(request, ProgressRecorder(), env.token())
    traces: list[str] = []
    for attempt in (secret + "x", "tampoco-esta-9912"):
        with pytest.raises(WrongPasswordError) as info:
            env.unlock.execute(
                UnlockRequest(result.output_path, env.work / "u.pdf", Password(attempt)),
                ProgressRecorder(),
                env.token(),
            )
        traces.append("".join(traceback.format_exception(info.value)))
        traces.append(repr(info.value) + str(info.value) + repr(info.value.params))
    unlocked = env.unlock.execute(
        UnlockRequest(result.output_path, env.work / "u.pdf", Password(secret)),
        ProgressRecorder(),
        env.token(),
    )

    text = _all_text(request, result, unlocked, caplog.text, *traces)
    assert secret not in text and "tampoco-esta-9912" not in text
    for path in list(env.work.rglob("*")) + list(env.appdata.rglob("*")):
        if path.is_file():
            assert secret.encode() not in path.read_bytes(), path.name
    assert "Password(***)" in repr(request)


def test_an_engine_failure_does_not_chain_the_secret(env: RealEnv) -> None:
    """Un fallo interno del motor se traduce a un error sin la excepción original encadenada."""
    source = make_source(env)
    destination = env.work / "no existe" / "dentro" / "p.pdf"  # carpeta inexistente
    with pytest.raises(Exception) as info:
        env.engine.protect(
            source, destination, options("clave-del-fallo"), ProgressRecorder(), env.token()
        )
    assert info.value.__cause__ is None
    assert "clave-del-fallo" not in "".join(traceback.format_exception(info.value))


# --- verificación ligera de la contraseña (antes de pedir dónde guardar) --------------------------------


def test_check_password_validates_without_writing_or_remembering(
    env: RealEnv, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    protected = protect(env, make_source(env))
    listing = env.listing()

    with pytest.raises(WrongPasswordError) as info:
        env.unlock.check_password(protected, Password(WRONG_KEY))
    assert env.unlock.check_password(protected, Password(SECRET)) is None

    assert env.listing() == listing  # ni salida ni temporales
    env.assert_clean()
    assert env.engine.inspect(protected).needs_password  # nada recordado en la sesión
    text = "".join(traceback.format_exception(info.value)) + caplog.text + repr(info.value.params)
    assert WRONG_KEY not in text and SECRET not in text


def test_check_password_reports_a_pdf_that_is_not_protected_as_valid_input(env: RealEnv) -> None:
    plain = make_source(env)
    assert env.unlock.check_password(plain, Password("lo que sea")) is None
    with pytest.raises(PdfNotProtectedError):
        unlock(env, plain, "lo que sea")  # y la defensa en profundidad sigue en ``execute``


def test_execute_still_rejects_a_wrong_password_even_after_a_good_check(env: RealEnv) -> None:
    protected = protect(env, make_source(env))
    env.unlock.check_password(protected, Password(SECRET))
    listing = env.listing()
    with pytest.raises(WrongPasswordError):
        unlock(env, protected, "otra-clave-0001")
    assert env.listing() == listing
    env.assert_clean()
