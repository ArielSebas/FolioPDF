from __future__ import annotations

import subprocess
import time
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from application.cancellation import ThreadingCancellationToken
from application.ports.feedback import DeliveryStatus
from application.ports.ocr_engine import OcrAvailability, OcrUnavailableReason
from domain.errors import (
    DestinationLockedError,
    FolioError,
    ImageDecodeError,
    InsufficientSpaceError,
    OcrPageError,
    OperationCancelledError,
)
from domain.feedback import FeedbackCategory, FeedbackMessage
from domain.images import ImageExportOptions
from domain.page_range import parse_page_ranges
from domain.paths import validate_windows_path
from domain.progress import ProgressUpdate
from domain.scan_policy import PageClass
from tests.support.fakes import (
    CallLog,
    CountdownToken,
    FakeClock,
    FakeDocxConverter,
    FakeFeedbackPort,
    FakeImageConverter,
    FakeOcrEngine,
    FakePage,
    FakePdfEngine,
    FakeSleeper,
    FakeSubprocessRunner,
    InMemoryFileStore,
    ProcessScript,
    labeled_pages,
)
from tests.support.strategies import (
    document_page_counts,
    invalid_range_texts,
    malicious_windows_paths,
    page_class_maps,
    page_totals,
    valid_range_texts,
    valid_windows_paths,
)

A = Path("C:/docs/a.pdf")
B = Path("C:/docs/b.pdf")


def _noop(update: ProgressUpdate) -> None:
    return None


# --- Cancelación, reloj y espera ---------------------------------------------------


@pytest.mark.parametrize("k", [0, 1, 5])
def test_countdown_token_cancels_at_checkpoint_k_plus_one(k: int) -> None:
    token = CountdownToken(k)
    for _ in range(k):
        token.raise_if_cancelled()
        assert not token.is_cancelled()
    with pytest.raises(OperationCancelledError):
        token.raise_if_cancelled()
    assert token.checkpoints == k + 1
    assert token.is_cancelled()


def test_countdown_token_keeps_raising_after_cancellation() -> None:
    token = CountdownToken(0)
    for _ in range(3):
        with pytest.raises(OperationCancelledError):
            token.raise_if_cancelled()


def test_countdown_token_rejects_negative_k() -> None:
    with pytest.raises(ValueError):
        CountdownToken(-1)


def test_fake_clock_only_moves_with_advance() -> None:
    clock = FakeClock(10.0)
    assert clock.monotonic() == 10.0
    clock.advance(2.5)
    assert clock.monotonic() == 12.5
    with pytest.raises(ValueError):
        clock.advance(-1)


def test_fake_sleeper_does_not_sleep_for_real(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(seconds: float) -> None:
        raise AssertionError("se usó time.sleep real")

    monkeypatch.setattr(time, "sleep", forbidden)
    clock = FakeClock()
    sleeper = FakeSleeper(clock)
    started = time.monotonic()
    sleeper.sleep(3600.0)
    sleeper.sleep(0.5)
    assert time.monotonic() - started < 1.0
    assert sleeper.sleeps == [3600.0, 0.5]
    assert clock.monotonic() == 3600.5


# --- Subprocesos -----------------------------------------------------------------------


def test_runner_records_argv_as_list_of_str_with_unbroken_path() -> None:
    runner = FakeSubprocessRunner(FakeClock())
    weird = "C:\\mis docs\\a & b;c %x% ñ \"q\".pdf"
    runner.start(("tesseract", weird, "out"), cwd=None)
    assert runner.calls == [["tesseract", weird, "out"]]
    assert type(runner.calls[0]) is list
    assert all(type(part) is str for part in runner.calls[0])
    assert runner.cwds == [None]


def test_process_finishes_by_itself_after_duration() -> None:
    clock = FakeClock()
    runner = FakeSubprocessRunner(clock, [ProcessScript(exit_code=3, duration_s=2.0, stdout=b"o")])
    handle = runner.start(["x"], cwd=None)
    assert handle.poll() is None
    clock.advance(2.0)
    assert handle.poll() == 3
    assert handle.communicate(None, 1.0) == (b"o", b"")


def test_communicate_times_out_and_advances_the_fake_clock() -> None:
    clock = FakeClock()
    handle = FakeSubprocessRunner(clock, [ProcessScript(duration_s=10.0)]).start(["x"], cwd=None)
    with pytest.raises(subprocess.TimeoutExpired):
        handle.communicate(None, 4.0)
    assert clock.monotonic() == 4.0
    assert handle.poll() is None


def test_terminate_stops_a_cooperative_process_after_its_delay() -> None:
    clock = FakeClock()
    handle = FakeSubprocessRunner(
        clock, [ProcessScript(duration_s=100.0, terminate_delay_s=2.0)]
    ).start(["x"], cwd=None)
    handle.terminate()
    assert handle.poll() is None
    clock.advance(2.0)
    assert handle.poll() == -15


def test_process_that_ignores_terminate_only_dies_with_kill() -> None:
    clock = FakeClock()
    log = CallLog()
    handle = FakeSubprocessRunner(
        clock, [ProcessScript(duration_s=100.0, terminate_delay_s=None)], log
    ).start(["x"], cwd=None)
    handle.terminate()
    clock.advance(50.0)
    assert handle.poll() is None
    handle.kill()
    assert handle.poll() == -9
    assert log.names("process.") == ["process.start", "process.terminate", "process.kill"]


def test_scripts_are_used_in_order_and_the_last_one_repeats() -> None:
    runner = FakeSubprocessRunner(
        FakeClock(), [ProcessScript(exit_code=1), ProcessScript(exit_code=2)]
    )
    codes = [runner.start(["x"], cwd=None).poll() for _ in range(3)]
    assert codes == [1, 2, 2]


# --- Sistema de archivos ---------------------------------------------------------------


def test_store_commit_replaces_destination_and_clears_journal() -> None:
    store = InMemoryFileStore()
    store.put(A, b"old")
    with store.begin_write(A, 10) as pending:
        assert pending.temp_path.parent == A.parent
        assert store.journal == [pending.temp_path]
        store.write(pending.temp_path, b"new")
        assert pending.commit(ThreadingCancellationToken()) == A
    assert store.files[A] == b"new"
    assert store.journal == []
    assert store.leftover_temps() == []


def test_store_discards_when_exiting_without_commit() -> None:
    store = InMemoryFileStore()
    store.put(A, b"old")
    with store.begin_write(A, 10) as pending:
        store.write(pending.temp_path, b"partial")
    assert store.files == {A: b"old"}
    assert store.journal == []


def test_store_cancelled_token_at_commit_keeps_destination() -> None:
    store = InMemoryFileStore()
    store.put(A, b"old")
    with pytest.raises(OperationCancelledError), store.begin_write(A, 1) as pending:
        pending.commit(CountdownToken(0))
    assert store.files == {A: b"old"}
    assert store.leftover_temps() == []


def test_store_locked_destination_raises_and_leaves_temp_intact() -> None:
    store = InMemoryFileStore()
    store.locked_destinations.add(A)
    pending = store.begin_write(A, 1)
    store.write(pending.temp_path, b"data")
    with pytest.raises(DestinationLockedError):
        pending.commit(ThreadingCancellationToken())
    assert store.files[pending.temp_path] == b"data"
    assert store.journal == [pending.temp_path]


def test_store_insufficient_space() -> None:
    store = InMemoryFileStore(free_bytes=100)
    with pytest.raises(InsufficientSpaceError):
        store.begin_write(A, 101)
    assert store.journal == []
    store.begin_write(A, 100)


def test_store_failed_discard_stays_in_journal_until_cleanup() -> None:
    store = InMemoryFileStore()
    store.discard_failures_left = 1
    pending = store.begin_write(A, 1)
    pending.discard()
    assert store.journal == [pending.temp_path]
    assert pending.temp_path in store.files
    report = store.cleanup_orphans(2.0)
    assert report.removed == 1
    assert store.journal == [] and store.leftover_temps() == []


def test_store_directory_commit_moves_files_into_final_dir() -> None:
    store = InMemoryFileStore()
    final = Path("C:/docs/out")
    pending = store.begin_write_dir(final, 1)
    store.write(pending.temp_path / "p1.pdf", b"1")
    pending.commit(ThreadingCancellationToken())
    assert store.files == {final / "p1.pdf": b"1"}
    assert store.leftover_temps() == []
    assert store.journal == []


def test_store_stat_header_and_listing() -> None:
    store = InMemoryFileStore()
    store.put(A, b"%PDF-1.7 rest")
    store.unreadable.add(B)
    store.put(B, b"x")
    assert store.stat_input(A).size_bytes == 13
    assert store.read_header(A, 5) == b"%PDF-"
    assert not store.stat_input(Path("C:/nope.pdf")).exists
    assert not store.stat_input(B).is_readable
    assert store.list_names(A.parent) == frozenset({"a.pdf", "b.pdf"})


def test_ocr_temp_is_removed_on_exit_even_with_error() -> None:
    store = InMemoryFileStore()
    with pytest.raises(RuntimeError), store.make_ocr_temp(".pdf") as temp:
        store.write(temp.path, b"x")
        raise RuntimeError
    assert store.files == {}


# --- Motores ----------------------------------------------------------------------------


def _engine() -> FakePdfEngine:
    engine = FakePdfEngine()
    engine.add_document(A, labeled_pages("a", 4))
    engine.add_document(B, labeled_pages("b", 2))
    return engine


def test_engine_extract_keeps_order_and_original() -> None:
    engine = _engine()
    updates: list[ProgressUpdate] = []
    with engine.open(A) as doc:
        engine.extract_pages(
            doc,
            [2, 0, 0],
            Path("C:/o.pdf"),
            lambda update: updates.append(update),
            ThreadingCancellationToken(),
        )
    assert [p.label for p in engine.read_pages(Path("C:/o.pdf"))] == ["a#3", "a#1", "a#1"]
    assert len(engine.read_pages(A)) == 4
    assert [u.percent for u in updates] == [33, 66, 100]


def test_engine_merge_and_rotation_and_checkpoint_per_page() -> None:
    engine = _engine()
    engine.merge([B, A], Path("C:/m.pdf"), _noop, ThreadingCancellationToken())
    assert [p.label for p in engine.read_pages(Path("C:/m.pdf"))] == [
        "b#1", "b#2", "a#1", "a#2", "a#3", "a#4"
    ]
    token = CountdownToken(100)
    with engine.open(A) as doc:
        engine.set_rotations(doc, {1: 90, 3: 270}, Path("C:/r.pdf"), _noop, token)
    assert token.checkpoints == 2
    assert [p.rotation for p in engine.read_pages(Path("C:/r.pdf"))] == [0, 90, 0, 270]


def test_engine_cancellation_writes_nothing() -> None:
    engine = _engine()
    with engine.open(A) as doc, pytest.raises(OperationCancelledError):
        engine.extract_pages(doc, [0, 1, 2], Path("C:/o.pdf"), _noop, CountdownToken(1))
    assert Path("C:/o.pdf") not in engine.files.files


def test_engine_overlay_marks_only_given_pages_and_is_idempotent() -> None:
    engine = FakePdfEngine()
    pages = [FakePage("p1", page_class=PageClass.SCANNED), FakePage("p2")]
    engine.add_document(A, pages)
    ocr = FakeOcrEngine()
    token = ThreadingCancellationToken()
    layer = ocr.recognize_page(b"", 0, 300, "spa+eng", 5.0, token)
    with engine.open(A) as doc:
        engine.overlay_text_layer(doc, {0: layer}, Path("C:/s.pdf"), _noop, token)
    first = engine.read_pages(Path("C:/s.pdf"))
    assert [p.has_text_layer for p in first] == [True, False]
    engine.add_document(Path("C:/s2.pdf"), first)
    with engine.open(Path("C:/s2.pdf")) as doc:
        engine.overlay_text_layer(doc, {0: layer}, Path("C:/s3.pdf"), _noop, token)
    assert engine.read_pages(Path("C:/s3.pdf")) == first


def test_engine_metrics_follow_page_class_and_handles_are_tracked() -> None:
    engine = FakePdfEngine()
    engine.add_document(
        A, [FakePage("t"), FakePage("s", page_class=PageClass.SCANNED),
            FakePage("e", page_class=PageClass.EMPTY)]
    )
    with engine.open(A) as doc:
        metrics = [engine.page_metrics(doc, i) for i in range(3)]
    assert [(m.non_blank_chars > 0, m.raster_images > 0) for m in metrics] == [
        (True, False), (False, True), (False, False)
    ]
    assert all(handle.closed for handle in engine.opened)
    with pytest.raises(ValueError):
        engine.page_metrics(engine.opened[0], 0)


def test_engine_inspect_rejects_non_pdf_and_missing() -> None:
    engine = FakePdfEngine()
    engine.files.put(A, b"hello")
    with pytest.raises(FolioError):
        engine.inspect(A)
    with pytest.raises(FolioError):
        engine.inspect(B)


def test_engine_detects_overlapping_use_of_a_handle() -> None:
    engine = _engine()
    doc = engine.open(A)
    guard_a = engine._guard(doc, "render_page")
    guard_b = engine._guard(doc, "render_page_png")
    with guard_a:
        with guard_b:
            pass
    assert engine.overlaps == ["render_page_png"]


def test_ocr_fails_on_configured_page_with_human_page_number() -> None:
    ocr = FakeOcrEngine(fail_pages=frozenset({2}))
    token = ThreadingCancellationToken()
    ocr.recognize_page(b"", 0, 300, "spa", 1.0, token)
    with pytest.raises(OcrPageError) as info:
        ocr.recognize_page(b"", 2, 300, "spa", 1.0, token)
    assert info.value.page == 3
    assert ocr.recognized == [0]


def test_ocr_availability_is_configurable() -> None:
    ocr = FakeOcrEngine(availability=OcrAvailability(False, OcrUnavailableReason.NOT_INSTALLED))
    assert not ocr.check_availability(1.0).available


def test_call_order_is_shared_across_fakes() -> None:
    log = CallLog()
    engine = FakePdfEngine(log=log)
    engine.add_document(A, labeled_pages("a", 1, PageClass.SCANNED))
    ocr = FakeOcrEngine(log)
    docx = FakeDocxConverter(engine.files, log)
    token = ThreadingCancellationToken()
    with engine.open(A) as doc:
        engine.page_metrics(doc, 0)
        ocr.check_availability(1.0)
        ocr.recognize_page(engine.render_page_png(doc, 0, 300), 0, 300, "spa", 1.0, token)
    docx.convert(A, Path("C:/o.docx"), [0], _noop, token)
    assert log.entries == [
        "pdf.open", "pdf.inspect", "pdf.page_metrics:0", "ocr.check_availability",
        "pdf.render_page_png:0", "ocr.recognize_page:0", "pdf.close", "docx.convert",
    ]
    assert log.entries.index("pdf.page_metrics:0") < log.entries.index("ocr.recognize_page:0")
    assert log.entries.index("ocr.recognize_page:0") < log.entries.index("docx.convert")


def test_docx_converter_records_indices_and_can_fail() -> None:
    store = InMemoryFileStore()
    docx = FakeDocxConverter(store, error=InsufficientSpaceError(5))
    with pytest.raises(InsufficientSpaceError):
        docx.convert(A, Path("C:/o.docx"), [1, 2], _noop, ThreadingCancellationToken())
    assert docx.calls == [(A, Path("C:/o.docx"), (1, 2))]
    assert Path("C:/o.docx") not in store.files


def test_image_converter_names_validates_and_builds_pdf() -> None:
    engine = _engine()
    images = FakeImageConverter(engine.files, invalid=frozenset({Path("C:/bad.png")}))
    token = ThreadingCancellationToken()
    with engine.open(A) as doc:
        paths = images.pdf_to_images(
            doc, [0, 2], ImageExportOptions(), Path("C:/out"), "doc", _noop, token
        )
    assert [p.name for p in paths] == ["doc_001.png", "doc_003.png"]
    images.validate_images(paths)
    engine.files.put(Path("C:/bad.png"), b"x")
    with pytest.raises(ImageDecodeError):
        images.validate_images([*paths, Path("C:/bad.png")])
    images.images_to_pdf(paths, Path("C:/i.pdf"), _noop, token)
    assert [p.label for p in engine.read_pages(Path("C:/i.pdf"))] == ["doc_001.png", "doc_003.png"]


def test_feedback_port_records_deliveries() -> None:
    port = FakeFeedbackPort(status=DeliveryStatus.URL_TOO_LONG)
    message = FeedbackMessage(category=FeedbackCategory.IDEA, text="hola")
    assert port.deliver(message, "1.0").status is DeliveryStatus.URL_TOO_LONG
    assert port.delivered == [(message, "1.0")]


# --- Estrategias ------------------------------------------------------------------------


@given(st.data())
def test_valid_range_strategy_parses_to_expected_indices(data: st.DataObject) -> None:
    total = data.draw(page_totals)
    text, expected = data.draw(valid_range_texts(total))
    assert parse_page_ranges(text, total) == expected


@given(st.data())
def test_invalid_range_strategy_is_always_rejected(data: st.DataObject) -> None:
    total = data.draw(page_totals)
    with pytest.raises(FolioError):
        parse_page_ranges(data.draw(invalid_range_texts(total)), total)


@given(valid_windows_paths())
def test_valid_path_strategy_is_accepted(path: str) -> None:
    validate_windows_path(path, 259)


@given(malicious_windows_paths())
def test_malicious_path_strategy_is_rejected(path: str) -> None:
    with pytest.raises(FolioError):
        validate_windows_path(path, 259)


@given(document_page_counts)
def test_document_lists_have_2_to_50_positive_counts(counts: list[int]) -> None:
    assert 2 <= len(counts) <= 50
    assert all(count >= 1 for count in counts)


@given(page_class_maps())
def test_page_class_maps_are_contiguous_from_zero(classes: dict[int, PageClass]) -> None:
    assert sorted(classes) == list(range(len(classes)))