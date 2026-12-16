"""EpubToPdf: validación de rutas y entrada, cancelación y escritura atómica, con dobles de prueba."""
from __future__ import annotations

from pathlib import Path

import pytest

from application.cancellation import CancellationToken, ThreadingCancellationToken
from application.ports.epub_to_pdf_converter import EpubToPdfOutput
from application.progress import ProgressCallback
from application.use_cases.epub_to_pdf import EpubToPdf, EpubToPdfOutcome, EpubToPdfRequest
from domain.config import AppConfig
from domain.epub_to_pdf import MAX_EPUB_BYTES, EpubFontSize, EpubPageSize, EpubToPdfOptions
from domain.errors import (
    DestinationExistsError,
    DestinationIsSourceError,
    EpubDrmProtectedError,
    FileEmptyError,
    InputUnreadableError,
    InvalidEpubError,
    LimitExceededError,
    OperationCancelledError,
    PathInvalidError,
    UnexpectedError,
)
from domain.file_policy import InputProblem
from domain.paths import PathProblem
from domain.progress import ProgressUpdate
from tests.support.fakes import CallLog, CountdownToken, InMemoryFileStore

SRC = Path("C:/libros/novela.epub")
OUT = Path("C:/libros/novela.pdf")


class FakeConverter:
    def __init__(
        self, files: InMemoryFileStore, log: CallLog, *, error: Exception | None = None
    ) -> None:
        self.files = files
        self.log = log
        self.error = error
        self.calls: list[tuple[Path, Path, EpubToPdfOptions]] = []

    def convert(
        self,
        source_epub: Path,
        output_pdf: Path,
        options: EpubToPdfOptions,
        token: CancellationToken,
        on_progress: ProgressCallback,
    ) -> EpubToPdfOutput:
        self.log.add("epub.convert")
        self.calls.append((source_epub, output_pdf, options))
        self.files.write(output_pdf, b"%PDF-parcial")
        token.raise_if_cancelled()
        if self.error is not None:
            raise self.error
        on_progress(ProgressUpdate.of(50, 100, "Convirtiendo a PDF"))
        return EpubToPdfOutput(page_count=12, toc_entries=4)


class Env:
    def __init__(self, *, content: bytes | None = b"PK\x03\x04epub", error: Exception | None = None) -> None:
        self.log = CallLog()
        self.files = InMemoryFileStore(self.log)
        if content is not None:
            self.files.put(SRC, content)
        self.converter = FakeConverter(self.files, self.log, error=error)
        self.use_case = EpubToPdf(self.converter, self.files, AppConfig())
        self.updates: list[ProgressUpdate] = []

    def run(
        self, request: EpubToPdfRequest | None = None, token: CancellationToken | None = None
    ) -> EpubToPdfOutcome:
        return self.use_case.execute(
            request or EpubToPdfRequest(SRC, OUT),
            self.updates.append,
            token or ThreadingCancellationToken(),
        )


def test_writes_a_new_pdf_atomically_and_keeps_the_original() -> None:
    env = Env()
    options = EpubToPdfOptions(EpubPageSize.LETTER, EpubFontSize.LARGE)
    outcome = env.run(EpubToPdfRequest(SRC, OUT, options))
    assert outcome.result.outputs == (OUT,)
    assert outcome.result.page_counts == (12,)
    assert outcome.toc_entries == 4
    assert env.files.files[OUT] == b"%PDF-parcial"
    assert env.files.files[SRC] == b"PK\x03\x04epub"
    assert env.files.leftover_temps() == []
    source, temp, used = env.converter.calls[0]
    assert source == SRC and temp != OUT and used == options  # escribe en un temporal
    assert env.updates[-1].percent == 100


@pytest.mark.parametrize("raw", ["\\\\servidor\\libros\\novela.epub", "//servidor/libros/novela.epub"])
def test_network_source_is_rejected(raw: str) -> None:
    env = Env(content=None)
    with pytest.raises(PathInvalidError) as error:
        env.run(EpubToPdfRequest(Path(raw), OUT))
    assert error.value.reason == PathProblem.NETWORK_PATH
    assert env.log.names("epub.") == []


@pytest.mark.parametrize("raw", ["\\\\servidor\\libros\\novela.pdf", "//servidor/libros/novela.pdf"])
def test_network_destination_is_rejected(raw: str) -> None:
    env = Env()
    with pytest.raises(PathInvalidError) as error:
        env.run(EpubToPdfRequest(SRC, Path(raw)))
    assert error.value.reason == PathProblem.NETWORK_PATH
    assert env.log.names("epub.") == []


def test_invalid_source_path() -> None:
    env = Env()
    with pytest.raises(PathInvalidError):
        env.run(EpubToPdfRequest(Path("C:/libros/no<valido>.epub"), OUT))


def test_missing_source() -> None:
    env = Env(content=None)
    with pytest.raises(InputUnreadableError) as error:
        env.run()
    assert error.value.reason == InputProblem.NOT_FOUND
    assert env.log.names("epub.") == []


def test_directory_as_source() -> None:
    env = Env(content=None)
    env.files.dirs.add(SRC)
    with pytest.raises(InputUnreadableError) as error:
        env.run()
    assert error.value.reason == InputProblem.NOT_A_FILE


def test_unreadable_source() -> None:
    env = Env()
    env.files.unreadable.add(SRC)
    with pytest.raises(InputUnreadableError) as error:
        env.run()
    assert error.value.reason == InputProblem.NO_PERMISSION


def test_empty_source() -> None:
    env = Env(content=b"")
    with pytest.raises(FileEmptyError):
        env.run()
    assert env.log.names("epub.") == []


def test_oversized_source() -> None:
    env = Env(content=b"x" * (MAX_EPUB_BYTES + 1))
    with pytest.raises(LimitExceededError):
        env.run()
    assert env.log.names("epub.") == []


def test_destination_equal_to_source() -> None:
    env = Env()
    with pytest.raises(DestinationIsSourceError):
        env.run(EpubToPdfRequest(SRC, SRC))


def test_existing_destination_needs_overwrite() -> None:
    env = Env()
    env.files.put(OUT, b"viejo")
    with pytest.raises(DestinationExistsError):
        env.run()
    assert env.files.files[OUT] == b"viejo"
    env.run(EpubToPdfRequest(SRC, OUT, overwrite=True))
    assert env.files.files[OUT] == b"%PDF-parcial"


def test_cancelled_before_starting_does_nothing() -> None:
    env = Env()
    token = ThreadingCancellationToken()
    token.cancel()
    with pytest.raises(OperationCancelledError):
        env.run(token=token)
    assert env.log.names("epub.") == []
    assert OUT not in env.files.files


def test_cancelled_during_conversion_leaves_no_partial_pdf() -> None:
    env = Env()
    # Deja pasar la consulta inicial y la previa a escribir; cancela dentro del conversor.
    with pytest.raises(OperationCancelledError):
        env.run(token=CountdownToken(2))
    assert OUT not in env.files.files
    assert env.files.leftover_temps() == []
    assert env.files.files[SRC] == b"PK\x03\x04epub"


@pytest.mark.parametrize(
    "error",
    [InvalidEpubError("novela.epub"), EpubDrmProtectedError("novela.epub"), LimitExceededError("novela.epub", "pages", 2000)],
    ids=["invalido", "drm", "limite"],
)
def test_domain_errors_pass_through_without_leftovers(error: Exception) -> None:
    env = Env(error=error)
    with pytest.raises(type(error)):
        env.run()
    assert OUT not in env.files.files
    assert env.files.leftover_temps() == []


def test_unexpected_failure_is_controlled_and_leaves_nothing() -> None:
    env = Env(error=RuntimeError("fallo interno"))
    with pytest.raises(UnexpectedError):
        env.run()
    assert OUT not in env.files.files
    assert env.files.leftover_temps() == []
