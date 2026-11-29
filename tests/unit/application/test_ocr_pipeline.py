from __future__ import annotations

from pathlib import Path

import pytest

from application.cancellation import ThreadingCancellationToken
from application.messages_es import MessageCatalog
from application.ports.ocr_engine import OcrAvailability, OcrUnavailableReason
from application.use_cases.common import ResultNotice
from application.use_cases.convert_to_word import ConvertToWord, WordRequest
from application.use_cases.make_searchable import MakeSearchablePdf, SearchableRequest
from application.use_cases.validate_input import ValidateInputFile
from domain.config import AppConfig
from domain.errors import (
    DestinationExistsError,
    DestinationIsSourceError,
    EmptyRange,
    InvertedRange,
    NoScannedPagesError,
    OcrPageError,
    OcrUnavailableError,
    OperationCancelledError,
    PageOutOfBounds,
    UnexpectedError,
)
from domain.ocr_selection import OcrFallback, OcrMode, OperationKind, offered_ocr_fallbacks
from domain.progress import ProgressUpdate
from domain.scan_policy import PageClass
from tests.support.fakes import (
    CallLog,
    CountdownToken,
    FakeClock,
    FakeDocxConverter,
    FakeOcrEngine,
    FakePage,
    FakePdfEngine,
    FakeSleeper,
    InMemoryFileStore,
)

SRC = Path("C:/docs/scan.pdf")
OUT = Path("C:/docs/out.docx")
PDF_OUT = Path("C:/docs/out.pdf")
T, S, E = PageClass.TEXT, PageClass.SCANNED, PageClass.EMPTY


def _noop(update: ProgressUpdate) -> None:
    return None


class Env:
    def __init__(
        self,
        classes: list[PageClass],
        *,
        config: AppConfig | None = None,
        fail_pages: frozenset[int] = frozenset(),
        availability: OcrAvailability | None = None,
    ) -> None:
        self.log = CallLog()
        self.files = InMemoryFileStore(self.log)
        self.engine = FakePdfEngine(self.files, self.log)
        self.ocr = FakeOcrEngine(self.log, availability=availability, fail_pages=fail_pages)
        self.docx = FakeDocxConverter(self.files, self.log)
        self.clock = FakeClock()
        self.sleeper = FakeSleeper(self.clock)
        self.config = config if config is not None else AppConfig()
        self.engine.add_document(
            SRC, [FakePage(f"p{i + 1}", page_class=c) for i, c in enumerate(classes)]
        )
        validator = ValidateInputFile(self.files, self.engine, self.config)
        self.word = ConvertToWord(
            validator, self.engine, self.ocr, self.docx, self.files, self.config
        )
        self.searchable = MakeSearchablePdf(
            validator, self.engine, self.ocr, self.files, self.config
        )
        self.token = ThreadingCancellationToken()
        self.original = dict(self.files.files)

    def run_word(self, **kwargs: object) -> object:
        request = WordRequest(SRC, OUT, **kwargs)  # type: ignore[arg-type]
        return self.word.execute(request, _noop, self.token)

    def ocr_pages_calls(self) -> list[int]:
        return [call[0] for call in self.ocr.page_calls]

    def no_output(self, path: Path = OUT) -> None:
        assert path not in self.files.files
        assert self.files.leftover_temps() == []
        assert self.files.journal == []
        assert self.files.files[SRC] == self.original[SRC]

    def pages(self, path: Path) -> list[FakePage]:
        return self.engine.read_pages(path)


# --- ConvertToWord --------------------------------------------------------------------------


def test_default_mode_is_auto() -> None:
    assert WordRequest(SRC, OUT).mode is OcrMode.AUTO


def test_auto_runs_ocr_only_on_scanned_pages_and_converts_every_page() -> None:
    env = Env([T, S, E, S, T])
    result = env.run_word()
    assert env.ocr_pages_calls() == [1, 3]
    assert env.docx.calls[0][2] == (0, 1, 2, 3, 4)
    assert env.docx.calls[0][0] != SRC  # se convierte el PDF temporal con capa de texto
    assert result.page_counts == (5,)  # type: ignore[attr-defined]
    assert result.notices == ()  # type: ignore[attr-defined]
    assert OUT in env.files.files
    env.no_output(Path("C:/docs/none"))


def test_ocr_temporary_pdf_is_removed_after_success() -> None:
    env = Env([S, S])
    env.run_word()
    assert env.docx.calls[0][0].name.startswith("ocr-")
    assert env.docx.calls[0][0] not in env.files.files
    assert env.files.leftover_temps() == []
    assert "store.ocr_temp_removed" in env.log.entries


def test_document_without_scanned_pages_never_touches_the_ocr_engine() -> None:
    env = Env([T, E, T])
    env.run_word()
    assert env.log.names("ocr.") == []
    assert env.docx.calls[0][0] == SRC
    assert "store.make_ocr_temp" not in env.log.entries


def test_pipeline_order_classify_ocr_overlay_convert_commit() -> None:
    env = Env([S, T])
    env.run_word()
    entries = env.log.entries

    def at(name: str) -> int:
        return entries.index(name)

    assert (
        at("pdf.page_metrics:1")
        < at("ocr.check_availability")
        < at("pdf.render_page_png:0")
        < at("ocr.recognize_page:0")
        < at("pdf.overlay_text_layer")
        < at("docx.convert")
        < at("store.commit")
    )
    assert entries.index("pdf.page_metrics:0") < at("pdf.page_metrics:1")


def test_range_limits_classification_ocr_and_conversion() -> None:
    env = Env([S, S, T, S, S])
    result = env.run_word(range_text="2-4, 3")
    assert env.ocr_pages_calls() == [1, 3]
    assert env.docx.calls[0][2] == (1, 2, 3)
    assert env.log.names("pdf.page_metrics") == [
        "pdf.page_metrics:1", "pdf.page_metrics:2", "pdf.page_metrics:3",
    ]
    assert result.page_counts == (3,)  # type: ignore[attr-defined]


@pytest.mark.parametrize(("text", "error"), [("", EmptyRange), ("6", PageOutOfBounds)])
def test_invalid_range_does_no_work_and_writes_nothing(
    text: str, error: type[Exception]
) -> None:
    env = Env([S] * 5)
    with pytest.raises(error):
        env.run_word(range_text=text)
    assert env.log.names("ocr.") == []
    assert not any(e.startswith("store.begin_write") for e in env.log.entries)
    env.no_output()


def test_force_ocr_skips_only_empty_pages() -> None:
    env = Env([T, S, E, T])
    env.run_word(mode=OcrMode.FORCE_OCR)
    assert env.ocr_pages_calls() == [0, 1, 3]


def test_disabled_mode_never_calls_ocr_and_warns_about_scanned_pages() -> None:
    env = Env([T, S, S])
    result = env.run_word(mode=OcrMode.DISABLED)
    assert env.log.names("ocr.") == []
    assert env.docx.calls[0][0] == SRC
    assert result.notices == (ResultNotice.SCANNED_PAGES_MAY_BE_IMAGES,)  # type: ignore[attr-defined]
    assert OUT in env.files.files  # sin pausa ni confirmación


def test_disabled_mode_without_scanned_pages_has_no_notice() -> None:
    env = Env([T, E])
    assert env.run_word(mode=OcrMode.DISABLED).notices == ()  # type: ignore[attr-defined]


def test_scanned_page_outside_the_range_does_not_trigger_the_notice() -> None:
    env = Env([T, T, S])
    assert env.run_word(mode=OcrMode.DISABLED, range_text="1-2").notices == ()  # type: ignore[attr-defined]


def test_unavailable_ocr_stops_without_output_and_continue_without_ocr_reruns() -> None:
    env = Env([T, S], availability=OcrAvailability(False, OcrUnavailableReason.NOT_INSTALLED))
    with pytest.raises(OcrUnavailableError):
        env.run_word()
    assert env.log.names("ocr.") == ["ocr.check_availability"]
    assert not any(e.startswith("store.begin_write") for e in env.log.entries)
    env.no_output()
    assert offered_ocr_fallbacks(OperationKind.TO_WORD) == {
        OcrFallback.CONTINUE_WITHOUT_OCR, OcrFallback.CANCEL,
    }
    env.log.entries.clear()
    result = env.run_word(mode=OcrMode.AUTO, completed_without_ocr=True)
    assert env.log.names("ocr.") == []
    assert result.notices == (ResultNotice.COMPLETED_WITHOUT_OCR,)  # type: ignore[attr-defined]
    assert OUT in env.files.files


def test_failure_in_a_middle_page_aborts_and_reports_the_human_page_number() -> None:
    env = Env([S] * 5, fail_pages=frozenset({2}))
    with pytest.raises(OcrPageError) as info:
        env.run_word()
    assert info.value.page == 3
    assert env.ocr.recognized == [0, 1]
    assert env.ocr_pages_calls() == [0, 1, 2]
    assert not any(e.startswith("store.begin_write") for e in env.log.entries)
    env.no_output()


def test_first_failing_page_is_the_one_reported() -> None:
    env = Env([S] * 5, fail_pages=frozenset({3, 1}))
    with pytest.raises(OcrPageError) as info:
        env.run_word()
    assert info.value.page == 2


def test_ocr_uses_configured_dpi_languages_and_timeouts() -> None:
    env = Env([S], config=AppConfig(ocr_check_timeout_s=1.5, ocr_page_timeout_s=7.0))
    env.run_word()
    assert env.ocr.check_timeouts == [1.5]
    assert env.ocr.page_calls == [(0, 300, "spa+eng", 7.0)]


def test_pipeline_does_not_wait_on_the_clock() -> None:
    env = Env([S, S])
    env.run_word()
    assert env.sleeper.sleeps == []
    assert env.clock.monotonic() == 0.0


@pytest.mark.parametrize("checkpoints", range(0, 14))
def test_cancellation_at_any_checkpoint_leaves_no_partial_output(checkpoints: int) -> None:
    env = Env([S, T, S])
    try:
        env.word.execute(WordRequest(SRC, OUT), _noop, CountdownToken(checkpoints))
        finished = True
    except OperationCancelledError:
        finished = False
    assert (OUT in env.files.files) is finished
    assert env.files.leftover_temps() == []
    assert env.files.journal == []
    assert env.files.files[SRC] == env.original[SRC]


def test_converter_failure_cleans_the_ocr_temporary_and_the_pending_write() -> None:
    env = Env([S])
    env.docx.error = UnexpectedError()
    with pytest.raises(UnexpectedError):
        env.run_word()
    env.no_output()


def test_unexpected_ocr_exception_becomes_a_controlled_error() -> None:
    env = Env([S])

    def boom(*args: object) -> None:
        raise OSError("tesseract")

    env.ocr.recognize_page = boom  # type: ignore[method-assign,assignment]
    with pytest.raises(UnexpectedError):
        env.run_word()
    env.no_output()


def test_destination_problems_are_reported_before_any_ocr_work() -> None:
    env = Env([S])
    env.files.put(OUT, b"viejo")
    with pytest.raises(DestinationExistsError):
        env.run_word()
    with pytest.raises(DestinationIsSourceError):
        env.word.execute(WordRequest(SRC, SRC), _noop, env.token)
    assert env.log.names("ocr.") == []
    assert env.files.files[OUT] == b"viejo"


def test_progress_is_monotonic_and_reaches_100() -> None:
    env = Env([S, T, S, S])
    updates: list[ProgressUpdate] = []
    env.word.execute(WordRequest(SRC, OUT), updates.append, env.token)
    percents = [u.percent for u in updates]
    assert percents == sorted(percents)
    assert percents[-1] == 100
    assert {u.stage for u in updates} >= {"Analizando páginas", "Reconociendo texto"}


def test_progress_stays_below_100_until_the_file_is_committed() -> None:
    env = Env([S, T, S, S])
    seen: list[tuple[ProgressUpdate, bool]] = []

    def record(update: ProgressUpdate) -> None:
        seen.append((update, "store.commit" in env.log.entries))

    env.word.execute(WordRequest(SRC, OUT), record, env.token)
    before_commit = [u for u, committed in seen if not committed]
    after_commit = [u for u, committed in seen if committed]
    assert before_commit and max(u.percent for u in before_commit) <= 99
    assert [u.percent for u in after_commit] == [100]  # solo el aviso final, ya guardado
    assert [u.percent for u, _ in seen] == sorted(u.percent for u, _ in seen)


def test_progress_covers_every_phase_with_page_counts() -> None:
    env = Env([S, T, S])
    updates: list[ProgressUpdate] = []
    env.word.execute(WordRequest(SRC, OUT), updates.append, env.token)
    stages = [u.stage for i, u in enumerate(updates) if i == 0 or u.stage != updates[i - 1].stage]
    assert stages == [
        "Analizando páginas",
        "Reconociendo texto",
        "Preparando el texto reconocido",
        "Convirtiendo a Word",
        "Listo",
    ]
    ocr = [(u.step_done, u.step_total) for u in updates if u.stage == "Reconociendo texto"]
    assert ocr == [(0, 2), (1, 2), (2, 2)]  # aviso de inicio y una actualización por página
    overlay = [(u.step_done, u.step_total) for u in updates if u.stage == "Preparando el texto reconocido"]
    assert overlay == [(1, 2), (2, 2)]


def test_the_converter_receives_exactly_the_pages_that_went_through_ocr() -> None:
    env = Env([S, T, S, S, T])
    env.run_word()
    assert env.docx.ocr_pages_calls == [frozenset({0, 2, 3})]


def test_ocr_page_indices_are_pdf_indices_not_positions_in_the_range() -> None:
    env = Env([S, S, T, S, S])
    env.run_word(range_text="2-4")  # páginas 2, 3 y 4 del PDF: índices 1, 2 y 3
    assert env.docx.calls[0][2] == (1, 2, 3)
    assert env.docx.ocr_pages_calls == [frozenset({1, 3})]


def test_without_ocr_the_converter_gets_no_ocr_pages() -> None:
    env = Env([T, T])
    env.run_word()
    assert env.docx.ocr_pages_calls == [frozenset()]


# --- MakeSearchablePdf ----------------------------------------------------------------------------


def _search(env: Env, **kwargs: object) -> object:
    request = SearchableRequest(SRC, PDF_OUT, **kwargs)  # type: ignore[arg-type]
    return env.searchable.execute(request, _noop, env.token)


def test_searchable_adds_text_only_to_scanned_pages_and_keeps_count_and_order() -> None:
    env = Env([T, S, E, S])
    result = _search(env)
    pages = env.pages(PDF_OUT)
    assert [p.label for p in pages] == ["p1", "p2", "p3", "p4"]
    assert [p.has_text_layer for p in pages] == [False, True, False, True]
    assert pages[0] == env.pages(SRC)[0] and pages[2] == env.pages(SRC)[2]
    assert result.page_counts == (4,)  # type: ignore[attr-defined]
    assert env.ocr_pages_calls() == [1, 3]
    assert env.files.leftover_temps() == []
    assert env.files.files[SRC] == env.original[SRC]


def test_searchable_without_scanned_pages_asks_before_doing_anything() -> None:
    env = Env([T, E])
    with pytest.raises(NoScannedPagesError):
        _search(env)
    assert env.log.names("ocr.") == []
    assert not any(e.startswith("store.begin_write") for e in env.log.entries)
    env.no_output(PDF_OUT)


def test_searchable_continue_keeps_every_page_unchanged() -> None:
    env = Env([T, E, T])
    _search(env, continue_without_scanned=True)
    assert env.pages(PDF_OUT) == env.pages(SRC)
    assert env.log.names("ocr.") == []


def test_searchable_unavailable_ocr_cancels_and_offers_only_cancel() -> None:
    env = Env([S], availability=OcrAvailability(False, OcrUnavailableReason.CHECK_TIMEOUT))
    with pytest.raises(OcrUnavailableError):
        _search(env)
    env.no_output(PDF_OUT)
    assert offered_ocr_fallbacks(OperationKind.MAKE_SEARCHABLE) == {OcrFallback.CANCEL}


def test_searchable_ocr_failure_names_the_page_and_writes_nothing() -> None:
    env = Env([S, T, S, S], fail_pages=frozenset({2, 3}))
    with pytest.raises(OcrPageError) as info:
        _search(env)
    assert info.value.page == 3
    env.no_output(PDF_OUT)


def test_searchable_is_idempotent() -> None:
    env = Env([S, T, S])
    _search(env)
    first = env.pages(PDF_OUT)
    env.engine.add_document(SRC, first)
    env.original = dict(env.files.files)
    env.files.files.pop(PDF_OUT)
    _search(env)
    assert env.pages(PDF_OUT) == first


@pytest.mark.parametrize("checkpoints", range(0, 14))
def test_searchable_cancellation_leaves_no_partial_output(checkpoints: int) -> None:
    env = Env([S, T, S])
    try:
        env.searchable.execute(SearchableRequest(SRC, PDF_OUT), _noop, CountdownToken(checkpoints))
        finished = True
    except OperationCancelledError:
        finished = False
    assert (PDF_OUT in env.files.files) is finished
    assert env.files.leftover_temps() == []
    assert env.files.journal == []


def test_searchable_destination_rules() -> None:
    env = Env([S])
    env.files.put(PDF_OUT, b"viejo")
    with pytest.raises(DestinationExistsError):
        _search(env)
    with pytest.raises(DestinationIsSourceError):
        env.searchable.execute(SearchableRequest(SRC, SRC), _noop, env.token)
    assert env.log.names("ocr.") == []
    _search(env, overwrite=True)
    assert PDF_OUT in env.files.files


# --- MakeSearchablePdf con rango de páginas ----------------------------------------------------------
def test_searchable_range_default_is_all_pages() -> None:
    assert SearchableRequest(SRC, PDF_OUT).range_text is None


def test_searchable_with_a_range_runs_ocr_only_on_those_pages_and_keeps_every_page() -> None:
    env = Env([S, S, S, S, S])
    result = _search(env, range_text="2-3")
    pages = env.pages(PDF_OUT)
    assert env.ocr_pages_calls() == [1, 2]  # índices base 0 del PDF, no posiciones del rango
    assert [p.label for p in pages] == ["p1", "p2", "p3", "p4", "p5"]  # total y orden originales
    assert [p.has_text_layer for p in pages] == [False, True, True, False, False]
    originals = env.pages(SRC)
    assert [pages[i] for i in (0, 3, 4)] == [originals[i] for i in (0, 3, 4)]  # copiadas tal cual
    assert result.page_counts == (5,)  # type: ignore[attr-defined]
    assert env.files.files[SRC] == env.original[SRC]
    assert env.files.leftover_temps() == []


def test_searchable_range_ignores_scanned_pages_outside_it_and_text_pages_inside() -> None:
    env = Env([S, T, S, S, E])
    _search(env, range_text="2,4")
    assert env.ocr_pages_calls() == [3]  # la 2 es de texto; la 1, 3 y 5 quedan fuera del rango
    assert [p.has_text_layer for p in env.pages(PDF_OUT)] == [False, False, False, True, False]


def test_searchable_range_without_scanned_pages_asks_before_doing_anything() -> None:
    env = Env([S, T, S])
    with pytest.raises(NoScannedPagesError):
        _search(env, range_text="2")  # solo hay escaneadas fuera del rango
    assert env.log.names("ocr.") == []
    env.no_output(PDF_OUT)
    _search(env, range_text="2", continue_without_scanned=True)
    assert env.pages(PDF_OUT) == env.pages(SRC)


@pytest.mark.parametrize("range_text", ["4", "0", "1-9", "3-1"])
def test_searchable_invalid_range_fails_before_ocr_and_writes_nothing(range_text: str) -> None:
    env = Env([S, S, S])
    with pytest.raises((PageOutOfBounds, InvertedRange)):
        _search(env, range_text=range_text)
    assert env.log.names("ocr.") == []
    env.no_output(PDF_OUT)


def test_searchable_range_only_classifies_and_recognizes_the_chosen_pages() -> None:
    env = Env([S, S, S, S])
    _search(env, range_text="3")
    assert env.ocr_pages_calls() == [2]
    assert len(env.ocr.page_calls) == 1

# --- Mensajes de aviso ------------------------------------------------------------------------------


def test_every_notice_has_a_clean_spanish_message() -> None:
    catalog = MessageCatalog()
    for notice in ResultNotice:
        text = catalog.notice_message(notice)
        assert text and notice.value not in text


# --- keep_as_image (selector de páginas escaneadas) ---------------------------------------------


def test_request_keeps_no_pages_as_image_by_default() -> None:
    assert WordRequest(SRC, OUT).keep_as_image == frozenset()


def test_keep_as_image_pages_never_reach_the_ocr_engine_and_keep_their_image() -> None:
    env = Env([T, S, S, S, T])
    result = env.run_word(keep_as_image=frozenset({2}))
    assert env.ocr_pages_calls() == [1, 3]  # recognize_page no se llama para la página 2
    assert env.log.names("pdf.render_page_png") == ["pdf.render_page_png:1", "pdf.render_page_png:3"]
    assert env.docx.ocr_pages_calls == [frozenset({1, 3})]
    assert env.docx.calls[0][2] == (0, 1, 2, 3, 4)  # el Word incluye todas las páginas
    assert result.notices == ()  # type: ignore[attr-defined]


def test_keep_as_image_pages_get_no_text_layer_in_the_temporary_pdf() -> None:
    env = Env([S, S, S])
    seen: dict[str, list[bool]] = {}
    original = env.docx.convert

    def spy(source: Path, *args: object, **kwargs: object) -> None:
        seen["layers"] = [page.has_text_layer for page in env.pages(source)]
        original(source, *args, **kwargs)  # type: ignore[arg-type]

    env.docx.convert = spy  # type: ignore[method-assign]
    env.run_word(keep_as_image=frozenset({1}))
    assert seen["layers"] == [True, False, True]


def test_keeping_every_scanned_page_as_image_skips_ocr_entirely_without_notice() -> None:
    env = Env([T, S, S], availability=OcrAvailability(False, OcrUnavailableReason.NOT_INSTALLED))
    result = env.run_word(keep_as_image=frozenset({1, 2}))
    assert env.log.names("ocr.") == []  # ni siquiera se comprueba si Tesseract está instalado
    assert env.docx.calls[0][0] == SRC  # se convierte el PDF original, sin temporal de OCR
    assert result.notices == ()  # type: ignore[attr-defined]  # decisión explícita: sin aviso
    assert OUT in env.files.files


def test_keep_as_image_also_applies_in_force_ocr_mode() -> None:
    env = Env([T, S, T])
    env.run_word(mode=OcrMode.FORCE_OCR, keep_as_image=frozenset({0}))
    assert env.ocr_pages_calls() == [1, 2]


def test_keep_as_image_outside_the_range_is_ignored() -> None:
    env = Env([S, S, S])
    env.run_word(range_text="1-2", keep_as_image=frozenset({2}))
    assert env.ocr_pages_calls() == [0, 1]


def test_continue_without_ocr_retry_still_works_with_keep_as_image() -> None:
    env = Env([T, S, S], availability=OcrAvailability(False, OcrUnavailableReason.NOT_INSTALLED))
    with pytest.raises(OcrUnavailableError):
        env.run_word(keep_as_image=frozenset({1}))  # la página 2 sí necesita OCR
    env.log.entries.clear()
    result = env.run_word(
        mode=OcrMode.DISABLED, completed_without_ocr=True, keep_as_image=frozenset({1})
    )
    assert env.log.names("ocr.") == []
    assert result.notices == (ResultNotice.COMPLETED_WITHOUT_OCR,)  # type: ignore[attr-defined]


# --- Páginas demasiado grandes (se rechazan antes de reconocer nada) -------------------------------


def test_a_huge_page_is_rejected_before_any_ocr_work(monkeypatch: pytest.MonkeyPatch) -> None:
    from domain.errors import PageTooLargeError

    env = Env([S, S, S])
    original = env.engine.page_size_pt

    def sizes(doc: object, index: int) -> tuple[float, float]:
        return (14_400.0, 14_400.0) if index == 2 else original(doc, index)  # type: ignore[arg-type]

    monkeypatch.setattr(env.engine, "page_size_pt", sizes)
    with pytest.raises(PageTooLargeError) as info:
        env.run_word()
    assert info.value.page == 3
    assert env.log.names("ocr.") == []  # ni siquiera se comprobó si Tesseract está instalado
    assert env.log.names("pdf.render_page_png") == []  # y no se gastó tiempo en las páginas 1 y 2
    env.no_output()


def test_a_huge_page_kept_as_image_does_not_block_the_conversion(monkeypatch: pytest.MonkeyPatch) -> None:
    env = Env([S, S, S])
    original = env.engine.page_size_pt

    def sizes(doc: object, index: int) -> tuple[float, float]:
        return (14_400.0, 14_400.0) if index == 2 else original(doc, index)  # type: ignore[arg-type]

    monkeypatch.setattr(env.engine, "page_size_pt", sizes)
    env.run_word(keep_as_image=frozenset({2}))  # la decisión del selector de páginas escaneadas
    assert env.ocr_pages_calls() == [0, 1]
    assert OUT in env.files.files


def test_the_cap_comes_from_the_configuration() -> None:
    from domain.errors import PageTooLargeError

    env = Env([S], config=AppConfig(max_render_pixels=1_000_000))  # una carta a 300 DPI: 8,4 millones
    with pytest.raises(PageTooLargeError):
        env.run_word()
    assert env.log.names("ocr.") == []