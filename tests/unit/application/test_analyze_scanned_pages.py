from __future__ import annotations

from pathlib import Path

import pytest

from application.cancellation import ThreadingCancellationToken
from application.use_cases.analyze_scanned_pages import (
    AnalyzeScannedPages,
    ScanAnalysis,
    ScanAnalysisRequest,
)
from application.use_cases.validate_input import ValidateInputFile
from domain.config import AppConfig
from domain.errors import InputUnreadableError, OperationCancelledError
from domain.progress import ProgressUpdate
from domain.scan_policy import PageClass
from tests.support.fakes import (
    CallLog,
    CountdownToken,
    FakePage,
    FakePdfEngine,
    InMemoryFileStore,
)

SRC = Path("C:/docs/mixto.pdf")
T, S, E = PageClass.TEXT, PageClass.SCANNED, PageClass.EMPTY


class Env:
    def __init__(self, classes: list[PageClass]) -> None:
        self.log = CallLog()
        self.files = InMemoryFileStore(self.log)
        self.engine = FakePdfEngine(self.files, self.log)
        self.engine.add_document(
            SRC, [FakePage(f"p{i + 1}", page_class=c) for i, c in enumerate(classes)]
        )
        config = AppConfig()
        self.use_case = AnalyzeScannedPages(
            ValidateInputFile(self.files, self.engine, config), self.engine, config
        )
        self.updates: list[ProgressUpdate] = []

    def run(self, token: object | None = None) -> ScanAnalysis:
        return self.use_case.execute(
            ScanAnalysisRequest(SRC),
            self.updates.append,
            token or ThreadingCancellationToken(),  # type: ignore[arg-type]
        )


def test_reports_the_scanned_pages_of_the_whole_document() -> None:
    result = Env([T, S, E, S, T]).run()
    assert result == ScanAnalysis(page_count=5, scanned_pages=(1, 3))


def test_document_without_scanned_pages_returns_an_empty_tuple() -> None:
    assert Env([T, E, T]).run() == ScanAnalysis(page_count=3, scanned_pages=())


def test_reports_progress_page_by_page_and_never_writes_anything() -> None:
    env = Env([S, T, S])
    before = dict(env.files.files)
    env.run()
    assert [u.step_done for u in env.updates] == [1, 2, 3]
    assert env.updates[-1].percent == 100
    assert env.files.files == before
    assert not any(entry.startswith("store.begin_write") for entry in env.log.entries)
    assert env.files.leftover_temps() == []


def test_cancellation_stops_the_analysis() -> None:
    env = Env([S] * 6)
    with pytest.raises(OperationCancelledError):
        env.run(CountdownToken(2))
    assert len(env.log.names("pdf.page_metrics")) < 6
    assert env.files.leftover_temps() == []


def test_missing_file_raises_a_typed_error() -> None:
    env = Env([S])
    with pytest.raises(InputUnreadableError):
        env.use_case.execute(
            ScanAnalysisRequest(Path("C:/docs/no_existe.pdf")),
            env.updates.append,
            ThreadingCancellationToken(),
        )
