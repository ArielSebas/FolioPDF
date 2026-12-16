"""ConvertToEpub: mismo flujo y garantías que ConvertToMarkdown, con dobles de prueba."""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import pytest

from application.cancellation import CancellationToken, ThreadingCancellationToken
from application.ports.epub_converter import EPUB_PACKAGE_UNITS, epub_progress_units
from application.ports.markdown_converter import markdown_progress_units
from application.ports.ocr_engine import OcrAvailability, OcrUnavailableReason
from application.progress import ProgressCallback
from application.use_cases.common import OperationResult, ResultNotice
from application.use_cases.convert_to_epub import ConvertToEpub, EpubRequest
from application.use_cases.validate_input import ValidateInputFile
from domain.config import AppConfig
from domain.errors import (
    DestinationExistsError,
    DestinationIsSourceError,
    EmptyRange,
    FolioError,
    OcrPageError,
    OcrUnavailableError,
    OperationCancelledError,
    PageOutOfBounds,
    PathInvalidError,
    UnexpectedError,
)
from domain.ocr_selection import OcrMode
from domain.paths import PathProblem
from domain.pdf_to_epub import PdfToEpubOptions
from domain.progress import ProgressUpdate
from domain.scan_policy import PageClass
from tests.support.fakes import (
    CallLog,
    CountdownToken,
    FakeOcrEngine,
    FakePage,
    FakePdfEngine,
    InMemoryFileStore,
)

SRC = Path("C:/docs/libro escaneado.pdf")
OUT = Path("C:/docs/libro.epub")
T, S, E = PageClass.TEXT, PageClass.SCANNED, PageClass.EMPTY


class FakeEpubConverter:
    def __init__(
        self, files: InMemoryFileStore, log: CallLog, error: FolioError | None = None
    ) -> None:
        self.files = files
        self.log = log
        self.error = error
        self.calls: list[
            tuple[Path, Path, tuple[int, ...], PdfToEpubOptions, frozenset[int]]
        ] = []

    def convert(
        self,
        source_pdf: Path,
        dest: Path,
        page_indices: Sequence[int],
        options: PdfToEpubOptions,
        progress: ProgressCallback,
        token: CancellationToken,
        ocr_pages: frozenset[int] = frozenset(),
    ) -> None:
        self.log.add("epub.convert")
        self.calls.append((source_pdf, dest, tuple(page_indices), options, ocr_pages))
        if self.error is not None:
            raise self.error
        units = epub_progress_units(len(page_indices))
        for done in range(1, units + 1):
            token.raise_if_cancelled()
            progress(ProgressUpdate.of(done, units, "Creando el libro EPUB", done, units))
        self.files.write(dest, b"EPUB")


def noop(update: ProgressUpdate) -> None:
    return None


class Env:
    def __init__(
        self,
        classes: list[PageClass],
        *,
        fail_pages: frozenset[int] = frozenset(),
        availability: OcrAvailability | None = None,
    ) -> None:
        self.log = CallLog()
        self.files = InMemoryFileStore(self.log)
        self.engine = FakePdfEngine(self.files, self.log)
        self.ocr = FakeOcrEngine(self.log, availability=availability, fail_pages=fail_pages)
        self.converter = FakeEpubConverter(self.files, self.log)
        self.config = AppConfig()
        self.engine.add_document(
            SRC, [FakePage(f"p{i + 1}", page_class=c) for i, c in enumerate(classes)]
        )
        validator = ValidateInputFile(self.files, self.engine, self.config)
        self.use_case = ConvertToEpub(
            validator, self.engine, self.ocr, self.converter, self.files, self.config
        )
        self.token = ThreadingCancellationToken()
        self.original = dict(self.files.files)

    def run(self, **kwargs: object) -> OperationResult:
        request = EpubRequest(SRC, OUT, **kwargs)  # type: ignore[arg-type]
        return self.use_case.execute(request, noop, self.token)

    def ocr_calls(self) -> list[int]:
        return [call[0] for call in self.ocr.page_calls]

    def assert_no_output(self) -> None:
        assert OUT not in self.files.files
        assert self.files.leftover_temps() == []
        assert self.files.journal == []
        assert self.files.files[SRC] == self.original[SRC]


# --- Puerto -------------------------------------------------------------------------------------


def test_progress_units_add_the_packaging_steps_to_the_markdown_ones() -> None:
    assert EPUB_PACKAGE_UNITS == 2
    for pages in (0, 1, 7):
        assert epub_progress_units(pages) == markdown_progress_units(pages) + EPUB_PACKAGE_UNITS


# --- Flujo --------------------------------------------------------------------------------------


def test_request_defaults() -> None:
    request = EpubRequest(SRC, OUT)
    assert request.mode is OcrMode.AUTO
    assert request.range_text is None and request.overwrite is False
    assert request.completed_without_ocr is False and request.skip_ocr_pages == frozenset()
    assert request.options == PdfToEpubOptions()


def test_whole_document_without_scanned_pages_never_touches_ocr() -> None:
    env = Env([T, E, T])
    result = env.run()
    assert env.log.names("ocr.") == []
    source, dest, indices, _options, ocr_pages = env.converter.calls[0]
    assert source == SRC and indices == (0, 1, 2) and ocr_pages == frozenset()
    assert dest != OUT  # se escribe en un temporal y se confirma de forma atómica
    assert result.outputs == (OUT,) and result.page_counts == (3,) and result.notices == ()
    assert env.files.files[OUT] == b"EPUB" and env.files.leftover_temps() == []
    assert env.files.files[SRC] == env.original[SRC]


def test_partial_range_limits_every_stage() -> None:
    env = Env([S, S, T, S, S])
    result = env.run(range_text="2-4, 3")
    assert env.ocr_calls() == [1, 3]
    assert env.converter.calls[0][2] == (1, 2, 3)
    assert env.log.names("pdf.page_metrics") == [
        "pdf.page_metrics:1",
        "pdf.page_metrics:2",
        "pdf.page_metrics:3",
    ]
    assert result.page_counts == (3,)


@pytest.mark.parametrize(("text", "error"), [("", EmptyRange), ("9", PageOutOfBounds)])
def test_invalid_range_writes_nothing(text: str, error: type[Exception]) -> None:
    env = Env([S] * 3)
    with pytest.raises(error):
        env.run(range_text=text)
    assert env.log.names("ocr.") == [] and "epub.convert" not in env.log.entries
    env.assert_no_output()


def test_options_reach_the_converter_with_the_original_name_as_fallback_title() -> None:
    env = Env([T])
    env.run(options=PdfToEpubOptions(title="Mi libro", author="Ana", language="en", split_chapters=False))
    options = env.converter.calls[0][3]
    assert (options.title, options.author, options.language) == ("Mi libro", "Ana", "en")
    assert options.split_chapters is False
    assert options.fallback_title == "libro escaneado"  # nunca el nombre de un temporal de OCR


def test_an_explicit_fallback_title_is_kept() -> None:
    env = Env([T])
    env.run(options=PdfToEpubOptions(fallback_title="Otro nombre"))
    assert env.converter.calls[0][3].fallback_title == "Otro nombre"


def test_fallback_title_is_the_original_name_even_with_ocr_temporary_pdf() -> None:
    env = Env([S])
    env.run()
    source, _dest, _indices, options, _ocr = env.converter.calls[0]
    assert source.name.startswith("ocr-") and options.fallback_title == "libro escaneado"


# --- OCR ------------------------------------------------------------------------------------------


def test_scanned_pages_get_ocr_and_the_converter_receives_the_text_layer_pdf() -> None:
    env = Env([T, S, E, S])
    result = env.run()
    assert env.ocr_calls() == [1, 3]
    source, _dest, indices, _options, ocr_pages = env.converter.calls[0]
    assert source != SRC and source.name.startswith("ocr-")  # PDF temporal con el texto
    assert indices == (0, 1, 2, 3) and ocr_pages == frozenset({1, 3})
    assert source not in env.files.files and env.files.leftover_temps() == []
    assert "store.ocr_temp_removed" in env.log.entries
    assert result.notices == ()
    order = env.log.entries
    assert (
        order.index("ocr.check_availability")
        < order.index("pdf.overlay_text_layer")
        < order.index("epub.convert")
        < order.index("store.commit")
    )


def test_force_ocr_recognizes_every_non_empty_page() -> None:
    env = Env([T, S, E, T])
    env.run(mode=OcrMode.FORCE_OCR)
    assert env.ocr_calls() == [0, 1, 3]


def test_skipped_ocr_pages_are_not_recognized_and_raise_no_notice() -> None:
    env = Env([S, S, S])
    result = env.run(skip_ocr_pages=frozenset({1}))
    assert env.ocr_calls() == [0, 2]
    assert env.converter.calls[0][4] == frozenset({0, 2})
    assert result.notices == ()
    skipped_all = Env([S])
    assert skipped_all.run(skip_ocr_pages=frozenset({0})).notices == ()
    assert skipped_all.log.names("ocr.") == []


def test_disabled_mode_warns_only_when_the_range_has_scanned_pages() -> None:
    env = Env([T, S, S])
    result = env.run(mode=OcrMode.DISABLED)
    assert env.log.names("ocr.") == []
    assert result.notices == (ResultNotice.SCANNED_PAGES_WITHOUT_TEXT,)
    assert OUT in env.files.files
    assert Env([T, E]).run(mode=OcrMode.DISABLED).notices == ()
    assert Env([T, T, S]).run(mode=OcrMode.DISABLED, range_text="1-2").notices == ()


def test_completed_without_ocr_forces_disabled_mode_and_adds_its_notice() -> None:
    env = Env([T, S])
    result = env.run(completed_without_ocr=True, mode=OcrMode.FORCE_OCR)
    assert env.log.names("ocr.") == []
    assert result.notices == (ResultNotice.COMPLETED_WITHOUT_OCR,)
    assert env.converter.calls[0][4] == frozenset()


def test_unavailable_ocr_stops_and_the_retry_without_ocr_adds_its_notice() -> None:
    env = Env([T, S], availability=OcrAvailability(False, OcrUnavailableReason.NOT_INSTALLED))
    with pytest.raises(OcrUnavailableError):
        env.run()
    assert "epub.convert" not in env.log.entries
    env.assert_no_output()
    env.log.entries.clear()
    result = env.run(completed_without_ocr=True)
    assert env.log.names("ocr.") == []
    assert result.notices == (ResultNotice.COMPLETED_WITHOUT_OCR,)
    assert OUT in env.files.files


def test_ocr_failure_reports_the_human_page_number_and_writes_nothing() -> None:
    env = Env([S] * 4, fail_pages=frozenset({2}))
    with pytest.raises(OcrPageError) as info:
        env.run()
    assert info.value.page == 3
    env.assert_no_output()


# --- Rutas y destino ------------------------------------------------------------------------------


@pytest.mark.parametrize("raw", ["\\\\servidor\\docs\\libro.pdf", "//servidor/docs/libro.pdf"])
def test_network_source_is_rejected_before_any_work(raw: str) -> None:
    env = Env([T])
    with pytest.raises(PathInvalidError) as error:
        env.use_case.execute(EpubRequest(Path(raw), OUT), noop, env.token)
    assert error.value.reason == PathProblem.NETWORK_PATH
    assert env.log.entries == [] and env.files.files[SRC] == env.original[SRC]


@pytest.mark.parametrize("raw", ["\\\\servidor\\docs\\libro.epub", "//servidor/docs/libro.epub"])
def test_network_destination_is_rejected_before_any_work(raw: str) -> None:
    env = Env([S])
    with pytest.raises(PathInvalidError) as error:
        env.use_case.execute(EpubRequest(SRC, Path(raw)), noop, env.token)
    assert error.value.reason == PathProblem.NETWORK_PATH
    assert env.log.names("ocr.") == [] and "epub.convert" not in env.log.entries
    env.assert_no_output()


def test_destination_problems_are_reported_before_any_work() -> None:
    env = Env([S])
    env.files.put(OUT, b"viejo")
    with pytest.raises(DestinationExistsError):
        env.run()
    with pytest.raises(DestinationIsSourceError):
        env.use_case.execute(EpubRequest(SRC, SRC), noop, env.token)
    assert env.log.names("ocr.") == [] and env.files.files[OUT] == b"viejo"
    env.run(overwrite=True)
    assert env.files.files[OUT] == b"EPUB"


# --- Cancelación, errores y progreso ------------------------------------------------------------


def test_cancelled_before_starting_does_nothing() -> None:
    env = Env([S])
    env.token.cancel()
    with pytest.raises(OperationCancelledError):
        env.run()
    assert env.log.entries == []
    env.assert_no_output()


@pytest.mark.parametrize("checkpoints", range(0, 16))
def test_cancellation_at_any_checkpoint_leaves_no_partial_output(checkpoints: int) -> None:
    env = Env([S, T, S])
    try:
        env.use_case.execute(EpubRequest(SRC, OUT), noop, CountdownToken(checkpoints))
        finished = True
    except OperationCancelledError:
        finished = False
    assert (OUT in env.files.files) is finished
    assert env.files.leftover_temps() == [] and env.files.journal == []
    assert env.files.files[SRC] == env.original[SRC]


def test_converter_failure_cleans_the_temporaries() -> None:
    env = Env([S])
    env.converter.error = UnexpectedError()
    with pytest.raises(UnexpectedError):
        env.run()
    env.assert_no_output()


def test_unexpected_exceptions_become_controlled_errors() -> None:
    env = Env([T])

    def boom(*args: object) -> None:
        raise OSError("disco")

    env.converter.convert = boom  # type: ignore[method-assign,assignment]
    with pytest.raises(UnexpectedError):
        env.run()
    env.assert_no_output()


def test_progress_is_monotonic_and_reaches_100_only_at_the_end() -> None:
    env = Env([S, T, S])
    updates: list[ProgressUpdate] = []
    env.use_case.execute(EpubRequest(SRC, OUT), updates.append, env.token)
    percents = [u.percent for u in updates]
    assert percents == sorted(percents)
    assert percents[-1] == 100
    assert all(p < 100 for p in percents[:-1])
