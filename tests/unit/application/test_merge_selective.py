"""«Unir» con páginas elegidas por archivo: orden, prioridad, repetidos, límites y cifrados."""
from __future__ import annotations

from pathlib import Path

import pytest

from application.cancellation import ThreadingCancellationToken
from application.input_problems import InputProblemsError
from application.messages_es import MessageCatalog
from application.ports.pdf_engine import PdfInfo
from application.use_cases.merge_pdfs import MergePdfs, MergeRequest
from application.use_cases.validate_input import ValidateInputFile
from domain.config import AppConfig
from domain.errors import (
    EmptyRange,
    ErrorCode,
    InvalidTotalPages,
    LimitExceededError,
    MergeVerificationError,
    NoPagesSelectedError,
    OperationCancelledError,
    PageOutOfBounds,
)
from domain.file_policy import LIMIT_KIND_PAGES
from domain.progress import ProgressUpdate
from tests.support.fakes import (
    CallLog,
    CountdownToken,
    FakePdfEngine,
    InMemoryFileStore,
    labeled_pages,
)

A = Path("C:/docs/a.pdf")  # 12 páginas: a#1 ... a#12
B = Path("C:/docs/b.pdf")  # 3 páginas
C = Path("C:/docs/c.pdf")  # 2 páginas
OUT = Path("C:/docs/unido.pdf")
CATALOG = MessageCatalog()


def _noop(update: ProgressUpdate) -> None:
    return None


class Env:
    def __init__(self, config: AppConfig | None = None) -> None:
        self.log = CallLog()
        self.files = InMemoryFileStore(self.log)
        self.engine = FakePdfEngine(self.files, self.log)
        self.config = config if config is not None else AppConfig()
        self.engine.add_document(A, labeled_pages("a", 12))
        self.engine.add_document(B, labeled_pages("b", 3))
        self.engine.add_document(C, labeled_pages("c", 2))
        self.use_case = MergePdfs(
            ValidateInputFile(self.files, self.engine, self.config),
            self.engine,
            self.files,
            self.config,
        )

    def merge(self, request: MergeRequest, token: object | None = None) -> list[str]:
        result = self.use_case.execute(
            request, _noop, token if token is not None else ThreadingCancellationToken()  # type: ignore[arg-type]
        )
        assert result.outputs == (request.destination,)
        return [page.label for page in self.engine.read_pages(request.destination)]

    def snapshot(self) -> dict[Path, bytes]:
        return {p: d for p, d in self.files.files.items() if p in (A, B, C)}

    def assert_nothing_written(self) -> None:
        assert OUT not in self.files.files
        assert self.files.leftover_temps() == []
        assert not self.log.names("store.begin_write")


@pytest.fixture
def env() -> Env:
    return Env()


def test_without_selections_the_engine_is_called_exactly_as_before(env: Env) -> None:
    labels = env.merge(MergeRequest([B, C], OUT))
    assert labels == ["b#1", "b#2", "b#3", "c#1", "c#2"]
    assert env.engine.merge_selections == [None]  # sin ``page_selections``


def test_all_none_selections_also_mean_whole_files(env: Env) -> None:
    labels = env.merge(MergeRequest([B, C], OUT, page_selections=[None, None], range_texts=[None, None]))
    assert labels == ["b#1", "b#2", "b#3", "c#1", "c#2"]
    assert env.engine.merge_selections == [None]


def test_a_mix_of_a_whole_file_a_page_selection_and_a_range(env: Env) -> None:
    labels = env.merge(
        MergeRequest(
            [B, A, C],
            OUT,
            page_selections=[None, (4, 1), None],  # a#5 y a#2, en ese orden
            range_texts=[None, None, "2"],  # c#2
        )
    )
    assert labels == ["b#1", "b#2", "b#3", "a#5", "a#2", "c#2"]
    assert env.engine.merge_selections == [[None, (4, 1), (1,)]]


def test_the_same_file_twice_with_different_ranges(env: Env) -> None:
    labels = env.merge(
        MergeRequest([A, B, A], OUT, range_texts=["3-5", None, "9-10"])
    )
    assert labels == ["a#3", "a#4", "a#5", "b#1", "b#2", "b#3", "a#9", "a#10"]
    result = env.use_case.execute(
        MergeRequest([A, B, A], Path("C:/docs/otro.pdf"), range_texts=["3-5", None, "9-10"]),
        _noop,
        ThreadingCancellationToken(),
    )
    assert result.page_counts == (8,)


def test_a_human_range_accepts_several_parts(env: Env) -> None:
    assert env.merge(MergeRequest([A, B], OUT, range_texts=["1-2, 5", None])) == [
        "a#1", "a#2", "a#5", "b#1", "b#2", "b#3",
    ]


def test_page_selections_win_over_range_texts_for_the_same_file(env: Env) -> None:
    labels = env.merge(
        MergeRequest(
            [A, B],
            OUT,
            page_selections=[(10, 0), None],
            range_texts=["1-3", "2"],  # el de A se ignora; el de B sí vale
        )
    )
    assert labels == ["a#11", "a#1", "b#2"]


def test_a_custom_order_and_repeated_pages_are_kept_exactly(env: Env) -> None:
    labels = env.merge(MergeRequest([B, C], OUT, page_selections=[(2, 0, 2), (1,)]))
    assert labels == ["b#3", "b#1", "b#3", "c#2"]


def test_the_result_reports_only_the_chosen_pages(env: Env) -> None:
    result = env.use_case.execute(
        MergeRequest([A, B], OUT, range_texts=["1-4", None]), _noop, ThreadingCancellationToken()
    )
    assert (result.outputs, result.page_counts) == ((OUT,), (7,))


def test_the_originals_are_never_modified(env: Env) -> None:
    before = env.snapshot()
    env.merge(MergeRequest([A, B, A], OUT, range_texts=["1", "2", "3"]))
    assert env.snapshot() == before
    assert env.files.leftover_temps() == []


@pytest.mark.parametrize("field", ["page_selections", "range_texts"])
@pytest.mark.parametrize("length", [0, 1, 3])
def test_a_selection_list_of_another_length_is_a_programming_error(env: Env, field: str, length: int) -> None:
    request = MergeRequest([A, B], OUT, **{field: [None] * length})  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        env.use_case.execute(request, _noop, ThreadingCancellationToken())
    env.assert_nothing_written()


def test_a_range_outside_the_file_says_how_many_pages_it_has(env: Env) -> None:
    with pytest.raises(PageOutOfBounds) as info:
        env.merge(MergeRequest([A, B], OUT, range_texts=[None, "2-9"]))
    assert (info.value.page, info.value.total) == (9, 3)
    assert "3 páginas" in CATALOG.message_for(info.value)
    env.assert_nothing_written()


def test_a_page_selection_outside_the_file_is_rejected(env: Env) -> None:
    with pytest.raises(PageOutOfBounds):
        env.merge(MergeRequest([A, B], OUT, page_selections=[None, (0, 3)]))
    env.assert_nothing_written()


def test_an_empty_range_or_an_empty_selection_is_rejected(env: Env) -> None:
    with pytest.raises(EmptyRange) as info:
        env.merge(MergeRequest([A, B], OUT, range_texts=["", None]))
    assert info.value.params.get("total") == 12  # el mensaje sabe cuántas páginas tiene el archivo
    with pytest.raises((NoPagesSelectedError, EmptyRange, InvalidTotalPages)):
        env.merge(MergeRequest([A, B], OUT, page_selections=[(), None]))
    env.assert_nothing_written()


def test_a_syntax_error_in_a_range_is_reported(env: Env) -> None:
    from domain.errors import InvalidRangeSyntax

    with pytest.raises(InvalidRangeSyntax):
        env.merge(MergeRequest([A, B], OUT, range_texts=["1-x", None]))
    env.assert_nothing_written()


def test_exceeding_max_pages_with_the_chosen_pages_is_rejected() -> None:
    env = Env(AppConfig(max_pages=12))  # cada archivo cabe solo; la suma de lo elegido no
    with pytest.raises(LimitExceededError) as info:
        env.merge(MergeRequest([A, B], OUT, range_texts=["1-10", None]))  # 10 + 3 = 13 > 12
    assert (info.value.name, info.value.kind, info.value.limit) == (OUT.name, LIMIT_KIND_PAGES, 12)
    env.assert_nothing_written()
    assert len(env.merge(MergeRequest([A, B], OUT, range_texts=["1-9", None]))) == 12  # el límite exacto


def test_choosing_fewer_pages_makes_a_big_merge_fit() -> None:
    env = Env(AppConfig(max_pages=12))
    with pytest.raises(LimitExceededError):
        env.merge(MergeRequest([A, B], OUT))  # 12 + 3 completos
    assert env.merge(MergeRequest([A, B], OUT, range_texts=["1-2", None])) == [
        "a#1", "a#2", "b#1", "b#2", "b#3",
    ]

def test_the_file_count_limit_still_counts_every_entry() -> None:
    env = Env(AppConfig(max_merge_files=2))
    from domain.errors import InvalidMergeCountError

    with pytest.raises(InvalidMergeCountError):
        env.merge(MergeRequest([A, B, A], OUT, range_texts=["1", None, "2"]))
    env.assert_nothing_written()


# -- PDF cifrados: se rechazan siempre, también con páginas elegidas ------------------------------------------


def test_an_encrypted_pdf_is_refused_even_with_a_page_selection(env: Env) -> None:
    locked = Path("C:/docs/secreto.pdf")
    env.engine.add_encrypted_document(locked, labeled_pages("s", 4), "clave")
    before = env.snapshot()
    with pytest.raises(InputProblemsError) as info:
        env.merge(MergeRequest([B, locked], OUT, page_selections=[None, (0, 1)]))
    assert [p.code for p in info.value.problems] == [ErrorCode.MERGE_ENCRYPTED_NOT_ALLOWED]
    assert "Quitar contraseña" in CATALOG.message_for(info.value)
    env.assert_nothing_written()
    assert env.snapshot() == before


def test_the_encrypted_check_comes_before_resolving_ranges(env: Env) -> None:
    """Un rango inválido no tapa el aviso del PDF cifrado: primero se validan las entradas."""
    locked = Path("C:/docs/secreto.pdf")
    env.engine.add_encrypted_document(locked, labeled_pages("s", 2), "clave")
    with pytest.raises(InputProblemsError):
        env.merge(MergeRequest([B, locked], OUT, range_texts=["99", "99"]))
    env.assert_nothing_written()


def test_an_encrypted_pdf_unlocked_in_the_session_is_still_refused(env: Env) -> None:
    from domain.security import Password

    locked = Path("C:/docs/secreto.pdf")
    env.engine.add_encrypted_document(locked, labeled_pages("s", 2), "clave")
    assert env.engine.authenticate(locked, Password("clave"))
    with pytest.raises(InputProblemsError):
        env.merge(MergeRequest([B, locked], OUT, range_texts=[None, "1"]))
    env.assert_nothing_written()


def test_a_permissions_only_pdf_is_refused_even_with_a_range(env: Env) -> None:
    restricted = Path("C:/docs/restringido.pdf")
    env.engine.add_document(restricted, labeled_pages("r", 2))
    env.engine.info_overrides[restricted] = PdfInfo(2, False, False, True, uses_encryption=True)
    with pytest.raises(InputProblemsError):
        env.merge(MergeRequest([B, restricted], OUT, range_texts=[None, "1"]))
    env.assert_nothing_written()


# -- verificación y cancelación -----------------------------------------------------------------------------------


def test_a_wrong_page_count_is_never_committed(env: Env) -> None:
    original = env.engine.merge

    def short_merge(*args: object, **kwargs: object) -> None:
        original(*args, **kwargs)  # type: ignore[arg-type]
        dest = args[1]
        assert isinstance(dest, Path)
        env.files.write(dest, _drop_last_page(env, dest))

    env.engine.merge = short_merge  # type: ignore[method-assign]
    with pytest.raises(MergeVerificationError):
        env.merge(MergeRequest([A, B], OUT, range_texts=["1-2", None]))
    assert OUT not in env.files.files and env.files.leftover_temps() == []  # el temporal se descartó
    assert not env.log.names("store.commit")


def _drop_last_page(env: Env, dest: Path) -> bytes:
    from tests.support.fakes import encode_pages

    return encode_pages(env.engine.read_pages(dest)[:-1])


def test_cancelling_a_selective_merge_leaves_nothing_behind() -> None:
    cancelled = 0
    for k in range(0, 30):
        env = Env()
        before = env.snapshot()
        try:
            env.merge(MergeRequest([A, B, A], OUT, range_texts=["3-5", None, "9-10"]), CountdownToken(k))
        except OperationCancelledError:
            cancelled += 1
            assert OUT not in env.files.files and env.files.leftover_temps() == []
            assert env.snapshot() == before
        else:
            assert len(env.engine.read_pages(OUT)) == 8
            break
    assert cancelled >= 2
