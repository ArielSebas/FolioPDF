"""MarkdownToPdf: validación de entrada, cancelación y escritura atómica, con dobles de prueba."""
from __future__ import annotations

from pathlib import Path

import pytest

from application.cancellation import CancellationToken, ThreadingCancellationToken
from application.ports.markdown_to_pdf_converter import MarkdownToPdfOutput
from application.progress import ProgressCallback
from application.use_cases.markdown_to_pdf import (
    MarkdownToPdf,
    MarkdownToPdfOutcome,
    MarkdownToPdfRequest,
)
from domain.config import AppConfig
from domain.errors import (
    DestinationExistsError,
    DestinationIsSourceError,
    FileEmptyError,
    FolioError,
    InputUnreadableError,
    LimitExceededError,
    OperationCancelledError,
    PathInvalidError,
    UnexpectedError,
)
from domain.file_policy import InputProblem
from domain.markdown_to_pdf import (
    MAX_MARKDOWN_BYTES,
    MarkdownMargins,
    MarkdownPageSize,
    MarkdownToPdfOptions,
)
from domain.paths import PathProblem
from domain.progress import ProgressUpdate
from tests.support.fakes import CallLog, CountdownToken, InMemoryFileStore

SRC = Path("C:/docs/notas.md")
OUT = Path("C:/docs/notas.pdf")


class FakeConverter:
    def __init__(
        self,
        files: InMemoryFileStore,
        log: CallLog,
        *,
        error: Exception | None = None,
        skipped: int = 0,
    ) -> None:
        self.files = files
        self.log = log
        self.error = error
        self.skipped = skipped
        self.calls: list[tuple[Path, Path, MarkdownToPdfOptions]] = []

    def convert(
        self,
        source_md: Path,
        output_pdf: Path,
        options: MarkdownToPdfOptions,
        token: CancellationToken,
        on_progress: ProgressCallback,
    ) -> MarkdownToPdfOutput:
        self.log.add("md.convert")
        self.calls.append((source_md, output_pdf, options))
        self.files.write(output_pdf, b"%PDF-partial")
        token.raise_if_cancelled()
        if self.error is not None:
            raise self.error
        on_progress(ProgressUpdate.of(50, 100, "Generando páginas"))
        return MarkdownToPdfOutput(page_count=3, skipped_images=self.skipped)


class Env:
    def __init__(
        self, *, content: bytes | None = b"# Hola", error: Exception | None = None, skipped: int = 0
    ) -> None:
        self.log = CallLog()
        self.files = InMemoryFileStore(self.log)
        if content is not None:
            self.files.put(SRC, content)
        self.converter = FakeConverter(self.files, self.log, error=error, skipped=skipped)
        self.use_case = MarkdownToPdf(self.converter, self.files, AppConfig())
        self.updates: list[ProgressUpdate] = []

    def run(
        self,
        request: MarkdownToPdfRequest | None = None,
        token: CancellationToken | None = None,
    ) -> MarkdownToPdfOutcome:
        return self.use_case.execute(
            request or MarkdownToPdfRequest(SRC, OUT),
            self.updates.append,
            token or ThreadingCancellationToken(),
        )


def test_writes_a_new_pdf_atomically_and_keeps_the_original() -> None:
    env = Env(skipped=2)
    options = MarkdownToPdfOptions(MarkdownPageSize.LETTER, MarkdownMargins.WIDE)
    outcome = env.use_case.execute(
        MarkdownToPdfRequest(SRC, OUT, options), env.updates.append, ThreadingCancellationToken()
    )
    assert outcome.result.outputs == (OUT,)
    assert outcome.result.page_counts == (3,)
    assert outcome.skipped_images == 2
    assert env.files.files[OUT] == b"%PDF-partial"
    assert env.files.files[SRC] == b"# Hola"
    assert env.files.leftover_temps() == []
    assert env.converter.calls[0][2] == options
    assert env.converter.calls[0][1] != OUT  # el conversor escribe en un temporal
    assert env.updates[-1].percent == 100


def test_missing_source() -> None:
    env = Env(content=None)
    with pytest.raises(InputUnreadableError) as error:
        env.run()
    assert error.value.reason == InputProblem.NOT_FOUND
    assert env.log.names("md.") == []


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


@pytest.mark.parametrize("raw", ["\\\\servidor\\recurso\\notas.md", "//servidor/recurso/notas.md"])
def test_network_source_is_rejected(raw: str) -> None:
    env = Env(content=None)
    with pytest.raises(PathInvalidError) as error:
        env.run(MarkdownToPdfRequest(Path(raw), OUT))
    assert error.value.reason == PathProblem.NETWORK_PATH
    assert env.log.names("md.") == []


def test_invalid_source_path() -> None:
    env = Env()
    with pytest.raises(PathInvalidError):
        env.run(MarkdownToPdfRequest(Path("C:/docs/no<valido>.md"), OUT))


def test_empty_source() -> None:
    env = Env(content=b"")
    with pytest.raises(FileEmptyError):
        env.run()
    assert env.log.names("md.") == []


def test_oversized_source() -> None:
    env = Env(content=b"x" * (MAX_MARKDOWN_BYTES + 1))
    with pytest.raises(LimitExceededError):
        env.run()
    assert env.log.names("md.") == []


def test_destination_equal_to_source() -> None:
    env = Env()
    with pytest.raises(DestinationIsSourceError):
        env.run(MarkdownToPdfRequest(SRC, SRC))


def test_existing_destination_needs_overwrite() -> None:
    env = Env()
    env.files.put(OUT, b"viejo")
    with pytest.raises(DestinationExistsError):
        env.run()
    assert env.files.files[OUT] == b"viejo"
    env.run(MarkdownToPdfRequest(SRC, OUT, overwrite=True))
    assert env.files.files[OUT] == b"%PDF-partial"


def test_cancelled_before_starting_does_nothing() -> None:
    env = Env()
    token = ThreadingCancellationToken()
    token.cancel()
    with pytest.raises(OperationCancelledError):
        env.run(token=token)
    assert env.log.names("md.") == []
    assert OUT not in env.files.files


def test_cancelled_during_conversion_leaves_no_partial_pdf() -> None:
    env = Env()
    # Deja pasar la consulta inicial y la previa a escribir; cancela dentro del conversor.
    with pytest.raises(OperationCancelledError):
        env.run(token=CountdownToken(2))
    assert OUT not in env.files.files
    assert env.files.leftover_temps() == []
    assert env.files.files[SRC] == b"# Hola"


def test_converter_failure_leaves_no_partial_pdf_and_is_controlled() -> None:
    env = Env(error=RuntimeError("boom"))
    with pytest.raises(UnexpectedError):
        env.run()
    assert OUT not in env.files.files
    assert env.files.leftover_temps() == []


def test_folio_errors_pass_through() -> None:
    env = Env(error=FileEmptyError("notas.md"))
    with pytest.raises(FolioError) as error:
        env.run()
    assert isinstance(error.value, FileEmptyError)
    assert env.files.leftover_temps() == []