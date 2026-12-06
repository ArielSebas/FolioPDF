"""ConvertToMarkdown: mismo flujo y garantías que ConvertToWord, con dobles de prueba."""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import pytest

from application.cancellation import CancellationToken, ThreadingCancellationToken
from application.ports.markdown_converter import markdown_progress_units
from application.ports.ocr_engine import OcrAvailability, OcrUnavailableReason
from application.progress import ProgressCallback
from application.use_cases.common import OperationResult, ResultNotice
from application.use_cases.convert_to_markdown import ConvertToMarkdown, MarkdownRequest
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
    UnexpectedError,
)
from domain.markdown import MarkdownOptions
from domain.ocr_selection import OcrMode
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

SRC = Path("C:/docs/scan.pdf")
OUT = Path("C:/docs/out.md")
T, S, E = PageClass.TEXT, PageClass.SCANNED, PageClass.EMPTY


class FakeMarkdownConverter:
    def __init__(
        self, files: InMemoryFileStore, log: CallLog, error: FolioError | None = None
    ) -> None:
        self.files = files
        self.log = log
        self.error = error
        self.calls: list[tuple[Path, Path, tuple[int, ...], MarkdownOptions, frozenset[int]]] = []

    def convert(
        self,
        source_pdf: Path,
        dest: Path,
        page_indices: Sequence[int],
        options: MarkdownOptions,
        progress: ProgressCallback,
        token: CancellationToken,
        ocr_pages: frozenset[int] = frozenset(),
    ) -> None:
        self.log.add("md.convert")
        self.calls.append((source_pdf, dest, tuple(page_indices), options, ocr_pages))
        if self.error is not None:
            raise self.error
        units = markdown_progress_units(len(page_indices))
        for done in range(1, units + 1):
            token.raise_if_cancelled()
            progress(ProgressUpdate.of(done, units, "Convirtiendo a Markdown", done, units))
        self.files.write(dest, b"MD")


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
        self.converter = FakeMarkdownConverter(self.files, self.log)
        self.config = AppConfig()
        self.engine.add_document(
            SRC, [FakePage(f"p{i + 1}", page_class=c) for i, c in enumerate(classes)]
        )
        validator = ValidateInputFile(self.files, self.engine, self.config)
        self.use_case = ConvertToMarkdown(
            validator, self.engine, self.ocr, self.converter, self.files, self.config
        )
        self.token = ThreadingCancellationToken()
        self.original = dict(self.files.files)

    def run(self, **kwargs: object) -> OperationResult:
        request = MarkdownRequest(SRC, OUT, **kwargs)  # type: ignore[arg-type]
        return self.use_case.execute(request, noop, self.token)

    def ocr_calls(self) -> list[int]:
        return [call[0] for call in self.ocr.page_calls]

    def assert_no_output(self) -> None:
        assert OUT not in self.files.files
        assert self.files.leftover_temps() == []
        assert self.files.journal == []
        assert self.files.files[SRC] == self.original[SRC]


def test_request_defaults() -> None:
    request = MarkdownRequest(SRC, OUT)
    assert request.mode is OcrMode.AUTO
    assert request.range_text is None and request.overwrite is False
    assert request.completed_without_ocr is False and request.skip_ocr_pages == frozenset()
    assert request.options == MarkdownOptions()


def test_whole_document_without_scanned_pages_never_touches_ocr() -> None:
    env = Env([T, E, T])
    result = env.run()
    assert env.log.names("ocr.") == []
    source, dest, indices, options, ocr_pages = env.converter.calls[0]
    assert source == SRC and indices == (0, 1, 2) and ocr_pages == frozenset()
    assert dest != OUT  # se escribe en un temporal y se confirma de forma atómica
    assert options == MarkdownOptions()
    assert result.outputs == (OUT,) and result.page_counts == (3,) and result.notices == ()
    assert OUT in env.files.files and env.files.leftover_temps() == []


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
    assert env.log.names("ocr.") == [] and "md.convert" not in env.log.entries
    env.assert_no_output()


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
        < order.index("md.convert")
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


def test_unavailable_ocr_stops_and_the_retry_without_ocr_adds_its_notice() -> None:
    env = Env([T, S], availability=OcrAvailability(False, OcrUnavailableReason.NOT_INSTALLED))
    with pytest.raises(OcrUnavailableError):
        env.run()
    assert "md.convert" not in env.log.entries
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


def test_destination_problems_are_reported_before_any_work() -> None:
    env = Env([S])
    env.files.put(OUT, b"viejo")
    with pytest.raises(DestinationExistsError):
        env.run()
    with pytest.raises(DestinationIsSourceError):
        env.use_case.execute(MarkdownRequest(SRC, SRC), noop, env.token)
    assert env.log.names("ocr.") == [] and env.files.files[OUT] == b"viejo"
    env.run(overwrite=True)
    assert env.files.files[OUT] == b"MD"


def test_options_reach_the_converter() -> None:
    env = Env([T, T])
    options = MarkdownOptions(include_page_breaks=True)
    env.run(options=options)
    assert env.converter.calls[0][3] == options


@pytest.mark.parametrize("checkpoints", range(0, 14))
def test_cancellation_at_any_checkpoint_leaves_no_partial_output(checkpoints: int) -> None:
    env = Env([S, T, S])
    try:
        env.use_case.execute(MarkdownRequest(SRC, OUT), noop, CountdownToken(checkpoints))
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
    env.use_case.execute(MarkdownRequest(SRC, OUT), updates.append, env.token)
    percents = [u.percent for u in updates]
    assert percents == sorted(percents)
    assert percents[-1] == 100
    assert all(p < 100 for p in percents[:-1])
