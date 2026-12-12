from __future__ import annotations

from pathlib import Path

import pytest

from application.cancellation import ThreadingCancellationToken
from application.ports.pdf_engine import PdfInfo
from application.use_cases.insert_pages import (
    InsertImageSource,
    InsertPages,
    InsertPagesRequest,
    InsertPdfSource,
)
from application.use_cases.validate_input import ValidateInputFile
from domain.config import AppConfig
from domain.errors import (
    DestinationExistsError,
    DestinationIsSourceError,
    EncryptedInsertNotAllowedError,
    EmptyRange,
    ImageDecodeError,
    InvalidImageCountError,
    LimitExceededError,
    MergeVerificationError,
    NoPagesSelectedError,
    OperationCancelledError,
    PageOutOfBounds,
)
from domain.file_policy import LIMIT_KIND_PAGES, LIMIT_KIND_SIZE
from domain.insert_pages import InsertPlacement
from domain.progress import ProgressUpdate
from domain.security import Password
from tests.support.fakes import (
    CallLog,
    CountdownToken,
    FakeImageConverter,
    FakePdfEngine,
    InMemoryFileStore,
    labeled_pages,
)

BASE = Path("C:/docs/base.pdf")
EXT = Path("C:/docs/ext.pdf")
OTHER = Path("C:/docs/otro.pdf")
IMG1 = Path("C:/docs/uno.png")
IMG2 = Path("C:/docs/dos.jpg")
IMG3 = Path("C:/docs/tres.png")
OUT = Path("C:/docs/salida.pdf")


def _noop(update: ProgressUpdate) -> None:
    return None


class Env:
    def __init__(self, config: AppConfig | None = None) -> None:
        self.log = CallLog()
        self.files = InMemoryFileStore(self.log)
        self.engine = FakePdfEngine(self.files, self.log)
        self.converter = FakeImageConverter(self.files, self.log)
        self.config = config if config is not None else AppConfig()
        validator = ValidateInputFile(self.files, self.engine, self.config)
        self.use_case = InsertPages(validator, self.engine, self.converter, self.files, self.config)
        self.engine.add_document(BASE, labeled_pages("b", 4))
        self.engine.add_document(EXT, labeled_pages("e", 3))
        self.engine.add_document(OTHER, labeled_pages("o", 2))
        for image in (IMG1, IMG2, IMG3):
            self.files.put(image, b"img")

    def run(
        self,
        items: list[InsertPdfSource | InsertImageSource],
        placement: InsertPlacement = InsertPlacement.END,
        *,
        reference_page: int | None = None,
        base: Path = BASE,
        destination: Path = OUT,
        overwrite: bool = False,
        token: ThreadingCancellationToken | CountdownToken | None = None,
    ) -> tuple[Path, ...]:
        request = InsertPagesRequest(
            base_source=base,
            items=items,
            placement=placement,
            destination=destination,
            reference_page=reference_page,
            overwrite=overwrite,
        )
        result = self.use_case.execute(
            request, _noop, token if token is not None else ThreadingCancellationToken()
        )
        assert result.notices == ()
        return result.outputs

    def labels(self, path: Path) -> list[str]:
        return [page.label for page in self.engine.read_pages(path)]

    def snapshot(self) -> dict[Path, bytes]:
        return {p: d for p, d in self.files.files.items() if p in (BASE, EXT, OTHER, IMG1, IMG2, IMG3)}

    def assert_nothing_written(self) -> None:
        assert OUT not in self.files.files
        assert self.files.leftover_temps() == []
        assert not [p for p in self.files.files if p.name.startswith("estimate-")]


@pytest.fixture
def env() -> Env:
    return Env()


# -- inserción correcta -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("placement", "reference", "expected"),
    [
        (InsertPlacement.BEGINNING, None, ["e#1", "e#2", "e#3", "b#1", "b#2", "b#3", "b#4"]),
        (InsertPlacement.BEFORE_PAGE, 3, ["b#1", "b#2", "e#1", "e#2", "e#3", "b#3", "b#4"]),
        (InsertPlacement.AFTER_PAGE, 3, ["b#1", "b#2", "b#3", "e#1", "e#2", "e#3", "b#4"]),
        (InsertPlacement.END, None, ["b#1", "b#2", "b#3", "b#4", "e#1", "e#2", "e#3"]),
    ],
)
def test_a_whole_pdf_goes_to_each_of_the_four_positions(
    env: Env, placement: InsertPlacement, reference: int | None, expected: list[str]
) -> None:
    before = env.snapshot()
    outputs = env.run([InsertPdfSource(EXT)], placement, reference_page=reference)
    assert outputs == (OUT,)
    assert env.labels(OUT) == expected
    assert env.snapshot() == before  # los originales no cambian
    assert env.files.leftover_temps() == []


def test_the_result_reports_the_expected_page_count(env: Env) -> None:
    request = InsertPagesRequest(BASE, [InsertPdfSource(EXT)], InsertPlacement.END, OUT)
    result = env.use_case.execute(request, _noop, ThreadingCancellationToken())
    assert result.outputs == (OUT,) and result.page_counts == (7,)


def test_a_text_range_selects_pages_of_the_external_pdf(env: Env) -> None:
    env.run([InsertPdfSource(EXT, range_text="1, 3")], InsertPlacement.BEGINNING)
    assert env.labels(OUT) == ["e#1", "e#3", "b#1", "b#2", "b#3", "b#4"]


def test_explicit_pages_keep_their_custom_order_and_win_over_the_range(env: Env) -> None:
    env.run(
        [InsertPdfSource(EXT, range_text="1", pages=(2, 0))],
        InsertPlacement.AFTER_PAGE,
        reference_page=1,
    )
    assert env.labels(OUT) == ["b#1", "e#3", "e#1", "b#2", "b#3", "b#4"]


def test_a_range_error_carries_the_total_pages_of_the_external_pdf(env: Env) -> None:
    with pytest.raises(EmptyRange) as info:
        env.run([InsertPdfSource(EXT, range_text="")])
    assert info.value.params.get("total") == 3
    env.assert_nothing_written()


def test_a_page_outside_the_external_pdf_is_rejected(env: Env) -> None:
    with pytest.raises(PageOutOfBounds):
        env.run([InsertPdfSource(EXT, range_text="9")])
    with pytest.raises(PageOutOfBounds):
        env.run([InsertPdfSource(EXT, pages=(3,))])
    env.assert_nothing_written()


def test_images_become_one_page_each_in_order(env: Env) -> None:
    env.run([InsertImageSource(IMG2), InsertImageSource(IMG1)], InsertPlacement.AFTER_PAGE, reference_page=2)
    assert env.labels(OUT) == ["b#1", "b#2", "dos.jpg", "uno.png", "b#3", "b#4"]
    assert env.log.names("images.images_to_pdf") == ["images.images_to_pdf"]  # un solo bloque
    assert env.files.leftover_temps() == []
    assert not [p for p in env.files.files if p.name.startswith("estimate-")]


def test_a_mix_of_pdfs_and_images_keeps_the_exact_order(env: Env) -> None:
    items: list[InsertPdfSource | InsertImageSource] = [
        InsertImageSource(IMG1),
        InsertImageSource(IMG2),
        InsertPdfSource(EXT, range_text="2-3"),
        InsertImageSource(IMG3),
        InsertPdfSource(OTHER),
    ]
    env.run(items, InsertPlacement.BEFORE_PAGE, reference_page=2)
    assert env.labels(OUT) == [
        "b#1",
        "uno.png", "dos.jpg", "e#2", "e#3", "tres.png", "o#1", "o#2",
        "b#2", "b#3", "b#4",
    ]
    assert env.log.names("images.images_to_pdf") == ["images.images_to_pdf"] * 2  # dos bloques
    assert not [p for p in env.files.files if p.name.startswith("estimate-")]


def test_the_same_pdf_can_be_inserted_twice(env: Env) -> None:
    env.run([InsertPdfSource(EXT, pages=(0,)), InsertPdfSource(EXT, pages=(0,))])
    assert env.labels(OUT)[-2:] == ["e#1", "e#1"]


def test_an_authenticated_protected_base_is_accepted_and_the_copy_is_plain(env: Env) -> None:
    locked = Path("C:/docs/base cifrado.pdf")
    env.engine.add_encrypted_document(locked, labeled_pages("c", 2), "clave")
    assert env.engine.authenticate(locked, Password("clave"))
    before = env.files.files[locked]
    env.run([InsertPdfSource(EXT)], InsertPlacement.BEGINNING, base=locked)
    assert env.labels(OUT) == ["e#1", "e#2", "e#3", "c#1", "c#2"]
    assert env.files.files[locked] == before
    assert OUT not in env.engine.passwords  # la copia no se registra como cifrada


def test_a_protected_base_without_session_key_asks_for_the_password(env: Env) -> None:
    from domain.errors import PasswordProtectedError

    locked = Path("C:/docs/base cifrado.pdf")
    env.engine.add_encrypted_document(locked, labeled_pages("c", 2), "clave")
    with pytest.raises(PasswordProtectedError):
        env.run([InsertPdfSource(EXT)], base=locked)
    env.assert_nothing_written()


# -- PDFs externos cifrados --------------------------------------------------------------------


def test_a_locked_external_pdf_is_rejected_with_its_name(env: Env) -> None:
    locked = Path("C:/docs/secreto.pdf")
    env.engine.add_encrypted_document(locked, labeled_pages("s", 2), "clave")
    with pytest.raises(EncryptedInsertNotAllowedError) as info:
        env.run([InsertPdfSource(EXT), InsertPdfSource(locked)])
    assert info.value.params == {"name": "secreto.pdf"}
    env.assert_nothing_written()
    assert not env.log.names("store.begin_write")


def test_an_external_pdf_unlocked_in_the_session_is_still_rejected(env: Env) -> None:
    locked = Path("C:/docs/secreto.pdf")
    env.engine.add_encrypted_document(locked, labeled_pages("s", 2), "clave")
    assert env.engine.authenticate(locked, Password("clave"))
    assert env.engine.inspect(locked).page_count == 2  # la sesión sí la recuerda
    with pytest.raises(EncryptedInsertNotAllowedError):
        env.run([InsertPdfSource(locked)])
    env.assert_nothing_written()


def test_an_external_pdf_with_permissions_only_is_rejected(env: Env) -> None:
    restricted = Path("C:/docs/restringido.pdf")
    env.engine.add_document(restricted, labeled_pages("r", 2))
    env.engine.info_overrides[restricted] = PdfInfo(2, False, False, True, uses_encryption=True)
    with pytest.raises(EncryptedInsertNotAllowedError):
        env.run([InsertPdfSource(restricted)])
    env.assert_nothing_written()


# -- límites y entradas ------------------------------------------------------------------------


def test_no_items_is_rejected_before_touching_anything(env: Env) -> None:
    with pytest.raises(NoPagesSelectedError):
        env.run([])
    assert env.log.entries == []


def test_more_images_than_allowed_is_rejected() -> None:
    env = Env(AppConfig(max_images=2))
    with pytest.raises(InvalidImageCountError) as info:
        env.run([InsertImageSource(IMG1), InsertImageSource(IMG2), InsertImageSource(IMG3)])
    assert (info.value.count, info.value.minimum, info.value.maximum) == (3, 1, 2)
    env.assert_nothing_written()
    env.run([InsertImageSource(IMG1), InsertImageSource(IMG2)])  # el límite exacto se acepta


def test_exceeding_max_pages_is_rejected_and_the_exact_limit_is_accepted() -> None:
    env = Env(AppConfig(max_pages=7))
    env.run([InsertPdfSource(EXT)])  # 4 + 3 = 7
    assert len(env.labels(OUT)) == 7
    other_out = Path("C:/docs/otra salida.pdf")
    with pytest.raises(LimitExceededError) as info:
        env.run([InsertPdfSource(EXT), InsertImageSource(IMG1)], destination=other_out)
    assert (info.value.name, info.value.kind, info.value.limit) == (
        "otra salida.pdf", LIMIT_KIND_PAGES, 7,
    )
    assert other_out not in env.files.files


def test_an_oversized_image_is_rejected_by_weight() -> None:
    env = Env(AppConfig(max_image_bytes=2))
    with pytest.raises(LimitExceededError) as info:
        env.run([InsertImageSource(IMG1)])
    assert (info.value.kind, info.value.limit) == (LIMIT_KIND_SIZE, 2)
    env.assert_nothing_written()


def test_a_missing_or_invalid_image_is_rejected(env: Env) -> None:
    from domain.errors import InputUnreadableError

    with pytest.raises(InputUnreadableError):
        env.run([InsertImageSource(Path("C:/docs/no existe.png"))])
    env.converter.invalid = frozenset({IMG2})
    with pytest.raises(ImageDecodeError):
        env.run([InsertImageSource(IMG1), InsertImageSource(IMG2)])
    env.assert_nothing_written()


def test_a_bad_reference_page_is_rejected_before_writing(env: Env) -> None:
    with pytest.raises(PageOutOfBounds):
        env.run([InsertPdfSource(EXT)], InsertPlacement.AFTER_PAGE, reference_page=5)
    env.assert_nothing_written()
    assert not env.log.names("store.begin_write")


# -- destino -----------------------------------------------------------------------------------


@pytest.mark.parametrize("clash", [BASE, EXT, IMG1])
def test_the_destination_cannot_be_the_base_or_any_source(env: Env, clash: Path) -> None:
    before = env.snapshot()
    with pytest.raises(DestinationIsSourceError):
        env.run([InsertPdfSource(EXT), InsertImageSource(IMG1)], destination=clash, overwrite=True)
    assert env.snapshot() == before
    assert not env.log.names("store.begin_write")


def test_an_existing_destination_needs_permission_to_overwrite(env: Env) -> None:
    env.files.put(OUT, b"viejo")
    with pytest.raises(DestinationExistsError):
        env.run([InsertPdfSource(EXT)])
    assert env.files.files[OUT] == b"viejo"
    env.run([InsertPdfSource(EXT)], overwrite=True)
    assert len(env.labels(OUT)) == 7


# -- cancelación y verificación ----------------------------------------------------------------


def test_cancelling_at_any_checkpoint_leaves_no_file_behind() -> None:
    items: list[InsertPdfSource | InsertImageSource] = [
        InsertImageSource(IMG1),
        InsertPdfSource(EXT),
        InsertImageSource(IMG2),
    ]
    cancelled = 0
    for k in range(0, 30):
        env = Env()
        before = env.snapshot()
        try:
            env.run(items, InsertPlacement.AFTER_PAGE, reference_page=2, token=CountdownToken(k))
        except OperationCancelledError:
            cancelled += 1
            env.assert_nothing_written()
        else:
            assert len(env.labels(OUT)) == 4 + 1 + 3 + 1
            break
        assert env.snapshot() == before
    assert cancelled >= 3  # hubo varios puntos de cancelación reales y el último k sí termina


def test_a_wrong_page_count_is_never_committed(env: Env) -> None:
    env.engine.insert_drops_a_page = True
    with pytest.raises(MergeVerificationError):
        env.run([InsertPdfSource(EXT)])
    env.assert_nothing_written()
    assert not env.log.names("store.commit")


def test_the_engine_receives_the_resolved_index_and_parts_in_order(env: Env) -> None:
    env.run(
        [InsertImageSource(IMG1), InsertPdfSource(EXT, range_text="2-3")],
        InsertPlacement.BEFORE_PAGE,
        reference_page=3,
    )
    (call,) = env.engine.insert_calls
    assert list(call) == [2]  # un solo hueco: delante de la tercera página original
    parts = call[2]
    assert [indices for _path, indices in parts] == [(0,), (1, 2)]
    assert parts[1][0] == EXT


# -- varias posiciones en una sola operación ----------------------------------------------------------------


def test_two_pdfs_go_to_two_places_of_the_original_numbering(env: Env) -> None:
    env.engine.add_document(Path("C:/docs/largo.pdf"), labeled_pages("L", 6))
    base = Path("C:/docs/largo.pdf")
    env.run(
        [
            InsertPdfSource(EXT, placement=InsertPlacement.AFTER_PAGE, reference_page=2),
            InsertPdfSource(OTHER, placement=InsertPlacement.AFTER_PAGE, reference_page=4),
        ],
        base=base,
    )
    assert env.labels(OUT) == [
        "L#1", "L#2", "e#1", "e#2", "e#3", "L#3", "L#4", "o#1", "o#2", "L#5", "L#6",
    ]  # «después de la 4» es la 4 del PDF base, no la 4 del resultado parcial
    assert list(env.engine.insert_calls[0]) == [2, 4]


def test_items_with_their_own_position_and_items_that_inherit_the_default(env: Env) -> None:
    env.run(
        [
            InsertPdfSource(EXT, placement=InsertPlacement.BEGINNING),
            InsertPdfSource(OTHER),  # hereda: antes de la página 3
            InsertImageSource(IMG1, placement=InsertPlacement.END),
        ],
        InsertPlacement.BEFORE_PAGE,
        reference_page=3,
    )
    assert env.labels(OUT) == [
        "e#1", "e#2", "e#3", "b#1", "b#2", "o#1", "o#2", "b#3", "b#4", "uno.png",
    ]
    assert list(env.engine.insert_calls[0]) == [0, 2, 4]


def test_a_per_item_reference_overrides_the_request_reference(env: Env) -> None:
    env.run(
        [
            InsertPdfSource(EXT, pages=(0,), placement=InsertPlacement.AFTER_PAGE, reference_page=1),
            InsertPdfSource(OTHER, pages=(0,)),
        ],
        InsertPlacement.AFTER_PAGE,
        reference_page=4,
    )
    assert env.labels(OUT) == ["b#1", "e#1", "b#2", "b#3", "b#4", "o#1"]


def test_several_items_in_the_same_slot_keep_their_relative_order(env: Env) -> None:
    env.run(
        [
            InsertPdfSource(OTHER, pages=(1,), placement=InsertPlacement.AFTER_PAGE, reference_page=2),
            InsertPdfSource(EXT, pages=(0,), placement=InsertPlacement.BEFORE_PAGE, reference_page=3),
            InsertPdfSource(OTHER, pages=(0,), placement=InsertPlacement.AFTER_PAGE, reference_page=2),
        ],
    )
    assert env.labels(OUT) == ["b#1", "b#2", "o#2", "e#1", "o#1", "b#3", "b#4"]
    ((slot, parts),) = [(s, p) for call in env.engine.insert_calls for s, p in call.items()]
    assert slot == 2 and [(path, idx) for path, idx in parts] == [
        (OTHER, (1,)), (EXT, (0,)), (OTHER, (0,)),
    ]


def test_images_in_different_slots_get_independent_temporaries(env: Env) -> None:
    env.run(
        [
            InsertImageSource(IMG1, placement=InsertPlacement.BEGINNING),
            InsertImageSource(IMG2, placement=InsertPlacement.BEGINNING),
            InsertImageSource(IMG3, placement=InsertPlacement.END),
        ],
    )
    assert env.labels(OUT) == ["uno.png", "dos.jpg", "b#1", "b#2", "b#3", "b#4", "tres.png"]
    assert env.log.names("images.images_to_pdf") == ["images.images_to_pdf"] * 2  # un bloque por hueco
    (call,) = env.engine.insert_calls
    assert sorted(call) == [0, 4]
    assert [idx for _p, idx in call[0]] == [(0, 1)] and [idx for _p, idx in call[4]] == [(0,)]
    assert call[0][0][0] != call[4][0][0]  # temporales distintos
    assert not [p for p in env.files.files if p.name.startswith("estimate-")]


def test_an_image_block_is_split_by_a_pdf_inside_the_same_slot(env: Env) -> None:
    env.run(
        [
            InsertImageSource(IMG1, placement=InsertPlacement.END),
            InsertPdfSource(EXT, pages=(0,), placement=InsertPlacement.END),
            InsertImageSource(IMG2, placement=InsertPlacement.END),
        ],
    )
    assert env.labels(OUT)[-3:] == ["uno.png", "e#1", "dos.jpg"]
    assert env.log.names("images.images_to_pdf") == ["images.images_to_pdf"] * 2


def test_an_invalid_position_in_one_item_fails_before_writing_anything(env: Env) -> None:
    before = env.snapshot()
    with pytest.raises(PageOutOfBounds) as info:
        env.run(
            [
                InsertPdfSource(EXT, placement=InsertPlacement.AFTER_PAGE, reference_page=2),
                InsertPdfSource(OTHER, placement=InsertPlacement.AFTER_PAGE, reference_page=9),
            ],
        )
    assert (info.value.page, info.value.total) == (9, 4)
    env.assert_nothing_written()
    assert env.snapshot() == before
    assert not env.log.names("store.begin_write") and not env.log.names("images.images_to_pdf")


def test_a_missing_reference_in_one_item_is_an_invalid_page_input(env: Env) -> None:
    from domain.errors import InvalidPageInputError

    with pytest.raises(InvalidPageInputError):
        env.run([InsertPdfSource(EXT, placement=InsertPlacement.BEFORE_PAGE)])
    env.assert_nothing_written()


def test_an_encrypted_external_pdf_is_refused_in_any_slot(env: Env) -> None:
    locked = Path("C:/docs/secreto.pdf")
    env.engine.add_encrypted_document(locked, labeled_pages("s", 2), "clave")
    assert env.engine.authenticate(locked, Password("clave"))  # ni con la clave en sesión
    with pytest.raises(EncryptedInsertNotAllowedError) as info:
        env.run(
            [
                InsertPdfSource(EXT, placement=InsertPlacement.BEGINNING),
                InsertPdfSource(locked, placement=InsertPlacement.AFTER_PAGE, reference_page=3),
            ],
        )
    assert info.value.params == {"name": "secreto.pdf"}
    env.assert_nothing_written()


def test_the_adapter_level_guard_also_rejects_a_locked_part_in_a_later_slot(env: Env) -> None:
    locked = Path("C:/docs/secreto.pdf")
    env.engine.add_encrypted_document(locked, labeled_pages("s", 2), "clave")
    with env.engine.open(BASE) as doc:
        with pytest.raises(EncryptedInsertNotAllowedError):
            env.engine.insert_pages(
                doc,
                {0: [(EXT, (0,))], 3: [(locked, (0,))]},
                Path("C:/docs/directo.pdf"),
                _noop,
                ThreadingCancellationToken(),
            )
    assert Path("C:/docs/directo.pdf") not in env.files.files


def test_the_page_limit_counts_every_slot(env: Env) -> None:
    env2 = Env(AppConfig(max_pages=8))
    env2.run(
        [
            InsertPdfSource(EXT, placement=InsertPlacement.BEGINNING),  # 4 + 3 + 1 = 8
            InsertPdfSource(OTHER, pages=(0,), placement=InsertPlacement.END),
        ],
    )
    assert len(env2.labels(OUT)) == 8
    other_out = Path("C:/docs/otra salida.pdf")
    with pytest.raises(LimitExceededError):
        env2.run(
            [
                InsertPdfSource(EXT, placement=InsertPlacement.BEGINNING),
                InsertPdfSource(OTHER, placement=InsertPlacement.END),  # 4 + 3 + 2 = 9
            ],
            destination=other_out,
        )
    assert other_out not in env2.files.files


def test_cancelling_a_multi_slot_insert_leaves_nothing_behind() -> None:
    items: list[InsertPdfSource | InsertImageSource] = [
        InsertImageSource(IMG1, placement=InsertPlacement.BEGINNING),
        InsertPdfSource(EXT, placement=InsertPlacement.AFTER_PAGE, reference_page=2),
        InsertImageSource(IMG2, placement=InsertPlacement.END),
    ]
    cancelled = 0
    for k in range(0, 40):
        env = Env()
        before = env.snapshot()
        try:
            env.run(items, token=CountdownToken(k))
        except OperationCancelledError:
            cancelled += 1
            env.assert_nothing_written()
            assert env.snapshot() == before
        else:
            assert len(env.labels(OUT)) == 4 + 1 + 3 + 1
            break
    assert cancelled >= 3


def test_a_wrong_count_in_a_multi_slot_result_is_never_committed(env: Env) -> None:
    env.engine.insert_drops_a_page = True
    with pytest.raises(MergeVerificationError):
        env.run(
            [
                InsertPdfSource(EXT, placement=InsertPlacement.BEGINNING),
                InsertPdfSource(OTHER, placement=InsertPlacement.END),
            ],
        )
    env.assert_nothing_written()
    assert not env.log.names("store.commit")
