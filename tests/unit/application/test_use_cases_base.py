from __future__ import annotations

from pathlib import Path

import pytest

from application.cancellation import ThreadingCancellationToken
from application.input_problems import InputProblemsError
from application.messages_es import MessageCatalog
from application.ports.pdf_engine import PdfInfo
from application.use_cases.common import OperationResult
from application.use_cases.delete_pages import DeletePages
from application.use_cases.extract_pages import ExtractPages, PageSelectionRequest
from application.use_cases.merge_pdfs import MergePdfs, MergeRequest
from application.use_cases.rotate_pages import RotatePages, RotateRequest
from application.use_cases.split_pdf import SplitPdf, SplitRequest
from application.use_cases.validate_input import OpenDocument, ValidateInputFile
from domain.config import AppConfig
from domain.errors import (
    CannotDeleteAllPagesError,
    DestinationExistsError,
    DestinationIsSourceError,
    DestinationLockedError,
    EmptyRange,
    ErrorCode,
    FileEmptyError,
    InputUnreadableError,
    InsufficientSpaceError,
    InvalidAngleError,
    InvalidMergeCountError,
    LimitExceededError,
    MergeVerificationError,
    NotAPdfError,
    OperationCancelledError,
    PageOutOfBounds,
    PasswordProtectedError,
    PathInvalidError,
    UnexpectedError,
)
from domain.file_policy import InputProblem
from domain.progress import ProgressUpdate
from tests.support.fakes import (
    CallLog,
    CountdownToken,
    FakePage,
    FakePdfEngine,
    InMemoryFileStore,
    labeled_pages,
)

A = Path("C:/docs/a.pdf")
B = Path("C:/docs/b.pdf")
OUT = Path("C:/docs/out.pdf")
CATALOG = MessageCatalog()


def _noop(update: ProgressUpdate) -> None:
    return None


class Env:
    def __init__(self, config: AppConfig | None = None) -> None:
        self.log = CallLog()
        self.files = InMemoryFileStore(self.log)
        self.engine = FakePdfEngine(self.files, self.log)
        self.config = config if config is not None else AppConfig()
        self.validator = ValidateInputFile(self.files, self.engine, self.config)
        self.token = ThreadingCancellationToken()
        self.engine.add_document(A, labeled_pages("a", 5))
        self.engine.add_document(B, labeled_pages("b", 3))

    def labels(self, path: Path) -> list[str]:
        return [page.label for page in self.engine.read_pages(path)]

    def snapshot(self) -> dict[Path, bytes]:
        return dict(self.files.files)

    def began_write(self) -> bool:
        return any(e.startswith("store.begin_write") for e in self.log.entries)

    def assert_clean(self) -> None:
        assert self.files.leftover_temps() == []
        assert self.files.journal == []


@pytest.fixture
def env() -> Env:
    return Env()


def _merge(env: Env) -> MergePdfs:
    return MergePdfs(env.validator, env.engine, env.files, env.config)


def _extract(env: Env) -> ExtractPages:
    return ExtractPages(env.validator, env.engine, env.files, env.config)


def _delete(env: Env) -> DeletePages:
    return DeletePages(env.validator, env.engine, env.files, env.config)


def _split(env: Env) -> SplitPdf:
    return SplitPdf(env.validator, env.engine, env.files, env.config)


def _rotate(env: Env) -> RotatePages:
    return RotatePages(env.validator, env.engine, env.files, env.config)


# --- ValidateInputFile -------------------------------------------------------------------


def test_validate_returns_info_for_a_valid_pdf(env: Env) -> None:
    assert env.validator.execute(A).page_count == 5


def test_validate_checks_in_the_documented_order(env: Env) -> None:
    env.validator.execute(A)
    assert env.log.names("store.") + env.log.names("pdf.") == [
        "store.stat_input", "store.read_header", "pdf.inspect",
    ]


def test_validate_rejects_invalid_path_before_touching_the_disk(env: Env) -> None:
    with pytest.raises(PathInvalidError):
        env.validator.execute(Path("C:/docs/a?.pdf"))
    assert env.log.entries == []


def test_validate_missing_file(env: Env) -> None:
    with pytest.raises(InputUnreadableError) as info:
        env.validator.execute(Path("C:/docs/nada.pdf"))
    assert info.value.reason == InputProblem.NOT_FOUND


def test_validate_folder_is_not_a_regular_file(env: Env) -> None:
    folder = Path("C:/docs/carpeta.pdf")
    env.files.dirs.add(folder)
    with pytest.raises(InputUnreadableError) as info:
        env.validator.execute(folder)
    assert info.value.reason == InputProblem.NOT_A_FILE


def test_validate_unreadable_file(env: Env) -> None:
    env.files.unreadable.add(A)
    with pytest.raises(InputUnreadableError) as info:
        env.validator.execute(A)
    assert info.value.reason == InputProblem.NO_PERMISSION


def test_validate_empty_file_does_not_read_header_or_inspect(env: Env) -> None:
    env.files.put(Path("C:/docs/vacio.pdf"), b"")
    env.log.entries.clear()
    with pytest.raises(FileEmptyError):
        env.validator.execute(Path("C:/docs/vacio.pdf"))
    assert env.log.names("pdf.") == []
    assert "store.read_header" not in env.log.entries


def test_validate_wrong_signature(env: Env) -> None:
    env.files.put(Path("C:/docs/x.pdf"), b"hello world")
    with pytest.raises(NotAPdfError):
        env.validator.execute(Path("C:/docs/x.pdf"))
    assert env.log.names("pdf.") == []


def test_validate_structurally_invalid_pdf(env: Env) -> None:
    env.engine.info_overrides[A] = PdfInfo(3, False, False, False)
    with pytest.raises(NotAPdfError):
        env.validator.execute(A)


def test_validate_password_protected(env: Env) -> None:
    env.engine.info_overrides[A] = PdfInfo(3, True, True, True)
    with pytest.raises(PasswordProtectedError):
        env.validator.execute(A)


def test_validate_encrypted_without_password_is_accepted(env: Env) -> None:
    env.engine.info_overrides[A] = PdfInfo(3, True, False, True)
    assert env.validator.execute(A).page_count == 3


def test_validate_page_limit() -> None:
    env = Env(AppConfig(max_pages=4))
    with pytest.raises(LimitExceededError) as info:
        env.validator.execute(A)
    assert (info.value.kind, info.value.limit) == ("pages", 4)


def test_validate_size_limit() -> None:
    env = Env(AppConfig(max_file_size_bytes=10))
    with pytest.raises(LimitExceededError) as info:
        env.validator.execute(A)
    assert info.value.kind == "size"


def test_validate_translates_unexpected_engine_exception(env: Env) -> None:
    def boom(path: Path) -> PdfInfo:
        raise RuntimeError("fitz exploded: Traceback ...")

    env.engine.inspect = boom  # type: ignore[method-assign]
    with pytest.raises(UnexpectedError) as info:
        env.validator.execute(A)
    assert "fitz" not in CATALOG.message_for(info.value)
    assert isinstance(info.value.__cause__, RuntimeError)


def test_open_document_returns_open_handle(env: Env) -> None:
    handle = OpenDocument(env.validator, env.engine).execute(A)
    assert handle.info.page_count == 5
    handle.close()
    assert env.engine.opened[0].closed


def test_open_document_does_not_open_invalid_files(env: Env) -> None:
    env.files.put(Path("C:/docs/x.pdf"), b"nope")
    with pytest.raises(NotAPdfError):
        OpenDocument(env.validator, env.engine).execute(Path("C:/docs/x.pdf"))
    assert env.engine.opened == []


# --- MergePdfs ---------------------------------------------------------------------------


def test_merge_concatenates_in_list_order(env: Env) -> None:
    result = _merge(env).execute(MergeRequest([B, A, B], OUT), _noop, env.token)
    assert result == OperationResult((OUT,), (11,))
    assert env.labels(OUT) == ["b#1", "b#2", "b#3", "a#1", "a#2", "a#3", "a#4", "a#5",
                               "b#1", "b#2", "b#3"]
    assert env.labels(A) == ["a#1", "a#2", "a#3", "a#4", "a#5"]
    env.assert_clean()


@pytest.mark.parametrize("count", [0, 1, 51])
def test_merge_rejects_wrong_file_count_without_writing(env: Env, count: int) -> None:
    with pytest.raises(InvalidMergeCountError):
        _merge(env).execute(MergeRequest([A] * count, OUT), _noop, env.token)
    assert not env.began_write()


def test_merge_names_every_problem_file_and_writes_nothing(env: Env) -> None:
    bad = Path("C:/docs/mala.pdf")
    locked = Path("C:/docs/secreto.pdf")
    env.files.put(bad, b"xxxx")
    env.engine.add_document(locked, labeled_pages("s", 2))
    env.engine.info_overrides[locked] = PdfInfo(2, True, True, True)
    before = env.snapshot()
    with pytest.raises(InputProblemsError) as info:
        _merge(env).execute(MergeRequest([A, bad, locked, B], OUT), _noop, env.token)
    assert [p.code for p in info.value.problems] == [
        ErrorCode.NOT_A_PDF, ErrorCode.MERGE_ENCRYPTED_NOT_ALLOWED,  # Unir rechaza todo PDF cifrado
    ]
    message = CATALOG.message_for(info.value)
    assert "mala.pdf" in message and "secreto.pdf" in message
    assert "Quitar contraseña" in message
    assert len(message.splitlines()) == 2
    assert not env.began_write()
    assert env.snapshot() == before


def test_merge_rejects_an_encrypted_pdf_even_when_the_session_already_unlocked_it(env: Env) -> None:
    unlocked = Path("C:/docs/desbloqueado.pdf")
    restricted = Path("C:/docs/permisos.pdf")
    env.engine.add_document(unlocked, labeled_pages("u", 2))
    env.engine.add_document(restricted, labeled_pages("r", 2))
    env.engine.info_overrides[unlocked] = PdfInfo(2, True, False, True)  # cifrado, ya autenticado
    env.engine.info_overrides[restricted] = PdfInfo(2, False, False, True, uses_encryption=True)
    before = env.snapshot()
    with pytest.raises(InputProblemsError) as info:
        _merge(env).execute(MergeRequest([A, unlocked, restricted, B], OUT), _noop, env.token)
    assert [p.params["name"] for p in info.value.problems] == ["desbloqueado.pdf", "permisos.pdf"]
    assert all(p.code is ErrorCode.MERGE_ENCRYPTED_NOT_ALLOWED for p in info.value.problems)
    assert not env.began_write() and env.snapshot() == before


def test_merge_rejects_destination_equal_to_a_source_ignoring_case(env: Env) -> None:
    before = env.snapshot()
    with pytest.raises(DestinationIsSourceError):
        _merge(env).execute(MergeRequest([A, B], Path("c:\\DOCS\\B.PDF")), _noop, env.token)
    assert not env.began_write()
    assert env.snapshot() == before


def test_merge_existing_destination_needs_a_decision_and_is_untouched(env: Env) -> None:
    env.files.put(OUT, b"viejo")
    with pytest.raises(DestinationExistsError):
        _merge(env).execute(MergeRequest([A, B], OUT), _noop, env.token)
    assert env.files.files[OUT] == b"viejo"
    assert not env.began_write()


def test_merge_overwrite_replaces_existing_destination(env: Env) -> None:
    env.files.put(OUT, b"viejo")
    _merge(env).execute(MergeRequest([A, B], OUT, overwrite=True), _noop, env.token)
    assert len(env.labels(OUT)) == 8
    env.assert_clean()


def test_merge_page_count_mismatch_discards_and_raises(env: Env) -> None:
    real_merge = env.engine.merge

    def short_merge(sources, dest, progress, token) -> None:  # type: ignore[no-untyped-def]
        real_merge(sources, dest, progress, token)
        env.engine.add_document(dest, labeled_pages("x", 2))

    env.engine.merge = short_merge  # type: ignore[method-assign]
    with pytest.raises(MergeVerificationError):
        _merge(env).execute(MergeRequest([A, B], OUT), _noop, env.token)
    assert OUT not in env.files.files
    env.assert_clean()


def test_merge_locked_destination_raises_without_waiting_and_cleans_up(env: Env) -> None:
    env.files.put(OUT, b"viejo")
    env.files.locked_destinations.add(OUT)
    with pytest.raises(DestinationLockedError):
        _merge(env).execute(MergeRequest([A, B], OUT, overwrite=True), _noop, env.token)
    assert env.files.files[OUT] == b"viejo"
    env.assert_clean()


def test_merge_insufficient_space_writes_nothing(env: Env) -> None:
    env.files.free_bytes = 1
    with pytest.raises(InsufficientSpaceError):
        _merge(env).execute(MergeRequest([A, B], OUT), _noop, env.token)
    assert OUT not in env.files.files
    env.assert_clean()


def test_merge_cancellation_leaves_no_output_or_temporaries(env: Env) -> None:
    with pytest.raises(OperationCancelledError):
        _merge(env).execute(MergeRequest([A, B], OUT), _noop, CountdownToken(1))
    assert OUT not in env.files.files
    env.assert_clean()


def test_merge_unexpected_engine_failure_becomes_controlled_error(env: Env) -> None:
    def boom(*args: object) -> None:
        raise OSError("disco")

    env.engine.merge = boom  # type: ignore[method-assign,assignment]
    with pytest.raises(UnexpectedError):
        _merge(env).execute(MergeRequest([A, B], OUT), _noop, env.token)
    env.assert_clean()


# --- ExtractPages / DeletePages ---------------------------------------------------------------


def test_extract_keeps_requested_pages_in_ascending_order_without_duplicates(env: Env) -> None:
    result = _extract(env).execute(PageSelectionRequest(A, OUT, "4, 2-3, 2"), _noop, env.token)
    assert env.labels(OUT) == ["a#2", "a#3", "a#4"]
    assert result.page_counts == (3,)
    assert len(env.labels(A)) == 5
    env.assert_clean()


@pytest.mark.parametrize(
    ("text", "error"),
    [("", EmptyRange), ("9", PageOutOfBounds), ("0", PageOutOfBounds)],
)
def test_extract_invalid_range_never_begins_a_write(
    env: Env, text: str, error: type[Exception]
) -> None:
    before = env.snapshot()
    with pytest.raises(error):
        _extract(env).execute(PageSelectionRequest(A, OUT, text), _noop, env.token)
    assert not env.began_write()
    assert env.snapshot() == before


def test_extract_rejects_syntax_errors(env: Env) -> None:
    with pytest.raises(Exception) as info:
        _extract(env).execute(PageSelectionRequest(A, OUT, "1;2"), _noop, env.token)
    assert getattr(info.value, "code", None) == ErrorCode.RANGE_SYNTAX
    assert not env.began_write()


def test_extract_rejects_destination_equal_to_source(env: Env) -> None:
    with pytest.raises(DestinationIsSourceError):
        _extract(env).execute(PageSelectionRequest(A, A, "1"), _noop, env.token)
    assert env.labels(A) == ["a#1", "a#2", "a#3", "a#4", "a#5"]


def test_extract_existing_destination_and_locked_destination(env: Env) -> None:
    env.files.put(OUT, b"viejo")
    with pytest.raises(DestinationExistsError):
        _extract(env).execute(PageSelectionRequest(A, OUT, "1"), _noop, env.token)
    env.files.locked_destinations.add(OUT)
    with pytest.raises(DestinationLockedError):
        _extract(env).execute(PageSelectionRequest(A, OUT, "1", overwrite=True), _noop, env.token)
    assert env.files.files[OUT] == b"viejo"
    env.assert_clean()


def test_extract_validates_the_source_first(env: Env) -> None:
    with pytest.raises(InputUnreadableError):
        _extract(env).execute(
            PageSelectionRequest(Path("C:/docs/no.pdf"), OUT, "1"), _noop, env.token
        )
    assert not env.began_write()


def test_delete_keeps_the_other_pages_in_original_order(env: Env) -> None:
    result = _delete(env).execute(PageSelectionRequest(A, OUT, "2, 4"), _noop, env.token)
    assert env.labels(OUT) == ["a#1", "a#3", "a#5"]
    assert result.page_counts == (3,)
    assert len(env.labels(A)) == 5


def test_delete_all_pages_is_rejected_without_writing(env: Env) -> None:
    with pytest.raises(CannotDeleteAllPagesError):
        _delete(env).execute(PageSelectionRequest(A, OUT, "1-5"), _noop, env.token)
    assert not env.began_write()
    assert OUT not in env.files.files


def test_delete_invalid_range_never_begins_a_write(env: Env) -> None:
    with pytest.raises(PageOutOfBounds):
        _delete(env).execute(PageSelectionRequest(A, OUT, "6"), _noop, env.token)
    assert not env.began_write()


# --- SplitPdf --------------------------------------------------------------------------------


def test_split_creates_one_pdf_per_range_in_a_new_folder(env: Env) -> None:
    parent = Path("C:/docs")
    result = _split(env).execute(SplitRequest(A, parent, ["1-2", "3", "4-5, 1"]), _noop, env.token)
    folder = parent / "a (cortado)"
    assert result.outputs == (folder / "a_001.pdf", folder / "a_002.pdf", folder / "a_003.pdf")
    assert result.page_counts == (2, 1, 3)
    assert env.labels(folder / "a_001.pdf") == ["a#1", "a#2"]
    assert env.labels(folder / "a_002.pdf") == ["a#3"]
    assert env.labels(folder / "a_003.pdf") == ["a#1", "a#4", "a#5"]
    assert len(env.labels(A)) == 5
    env.assert_clean()


def test_split_picks_a_unique_folder_name(env: Env) -> None:
    env.files.dirs.add(Path("C:/docs/A (Cortado)"))
    env.files.put(Path("C:/docs/a (cortado) (1)"), b"x")
    result = _split(env).execute(SplitRequest(A, Path("C:/docs"), ["1"]), _noop, env.token)
    assert result.outputs[0].parent.name == "a (cortado) (2)"


def test_split_reports_monotonic_progress_over_all_pages(env: Env) -> None:
    updates: list[ProgressUpdate] = []
    _split(env).execute(SplitRequest(A, Path("C:/docs"), ["1-2", "3-5"]), updates.append, env.token)
    percents = [u.percent for u in updates]
    assert percents == sorted(percents) and percents[-1] == 100
    assert all(u.total_units == 5 for u in updates)


@pytest.mark.parametrize("ranges", [[], ["1", "7"], ["1", ""]])
def test_split_invalid_ranges_never_begin_a_write(env: Env, ranges: list[str]) -> None:
    with pytest.raises(Exception) as info:
        _split(env).execute(SplitRequest(A, Path("C:/docs"), ranges), _noop, env.token)
    assert isinstance(getattr(info.value, "code", None), ErrorCode)
    assert not env.began_write()


def test_split_cancellation_leaves_nothing(env: Env) -> None:
    with pytest.raises(OperationCancelledError):
        _split(env).execute(SplitRequest(A, Path("C:/docs"), ["1", "2", "3"]), _noop, CountdownToken(3))
    assert not any("cortado" in str(p) for p in [*env.files.files, *env.files.dirs])
    env.assert_clean()


# --- RotatePages -----------------------------------------------------------------------------


def _rotations(env: Env, path: Path) -> list[int]:
    return [page.rotation for page in env.engine.read_pages(path)]


def test_rotate_without_range_rotates_every_page(env: Env) -> None:
    result = _rotate(env).execute(RotateRequest(A, OUT, 90), _noop, env.token)
    assert _rotations(env, OUT) == [90] * 5
    assert result.page_counts == (5,)
    assert _rotations(env, A) == [0] * 5
    env.assert_clean()


def test_rotate_range_adds_to_current_rotation_and_leaves_the_rest(env: Env) -> None:
    env.engine.add_document(A, [FakePage(f"p{i}", rotation=90 * (i % 4)) for i in range(4)])
    _rotate(env).execute(RotateRequest(A, OUT, -90, "2-3"), _noop, env.token)
    assert _rotations(env, OUT) == [0, 0, 90, 270]


@pytest.mark.parametrize("angle", [0, 360, -720])
def test_rotate_zero_modulo_360_completes_and_keeps_rotations(env: Env, angle: int) -> None:
    env.engine.add_document(A, [FakePage("p", rotation=180), FakePage("q", rotation=90)])
    _rotate(env).execute(RotateRequest(A, OUT, angle), _noop, env.token)
    assert _rotations(env, OUT) == [180, 90]


@pytest.mark.parametrize("angle", [45, 90.5, "90", None, True])
def test_rotate_invalid_angle_writes_nothing(env: Env, angle: object) -> None:
    before = env.snapshot()
    with pytest.raises(InvalidAngleError):
        _rotate(env).execute(RotateRequest(A, OUT, angle), _noop, env.token)
    assert not env.began_write()
    assert env.snapshot() == before
    assert all(handle.closed for handle in env.engine.opened)


def test_rotate_invalid_range_writes_nothing(env: Env) -> None:
    with pytest.raises(PageOutOfBounds):
        _rotate(env).execute(RotateRequest(A, OUT, 90, "9"), _noop, env.token)
    with pytest.raises(EmptyRange):
        _rotate(env).execute(RotateRequest(A, OUT, 90, ""), _noop, env.token)
    assert not env.began_write()


def test_rotate_destination_rules(env: Env) -> None:
    with pytest.raises(DestinationIsSourceError):
        _rotate(env).execute(RotateRequest(A, A, 90), _noop, env.token)
    env.files.put(OUT, b"viejo")
    with pytest.raises(DestinationExistsError):
        _rotate(env).execute(RotateRequest(A, OUT, 90), _noop, env.token)
    env.files.locked_destinations.add(OUT)
    with pytest.raises(DestinationLockedError):
        _rotate(env).execute(RotateRequest(A, OUT, 90, overwrite=True), _noop, env.token)
    assert env.files.files[OUT] == b"viejo"
    env.assert_clean()
    assert all(handle.closed for handle in env.engine.opened)