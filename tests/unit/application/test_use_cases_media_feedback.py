from __future__ import annotations

from pathlib import Path

import pytest

from application.messages_es import MessageCatalog
from application.ports.feedback import DeliveryStatus
from application.ports.file_store import CleanupReport
from application.use_cases.cleanup_orphans import CleanupOrphans
from application.use_cases.images_to_pdf import ImagesToPdfRequest
from application.use_cases.pdf_to_images import ImageExportRequest
from application.use_cases.send_feedback import CopyFeedback, FeedbackRequest, SendFeedback
from domain.config import AppConfig
from domain.errors import (
    ClipboardError,
    DestinationExistsError,
    DestinationIsSourceError,
    EmptyFeedbackError,
    EmptyRange,
    ErrorCode,
    FeedbackTooLongError,
    ImageDecodeError,
    ImageTooLargeDpiError,
    InputUnreadableError,
    InvalidFeedbackCategoryError,
    InvalidImageCountError,
    InvalidJpgQualityError,
    InvalidRangeSyntax,
    LimitExceededError,
    OperationCancelledError,
    PageOutOfBounds,
    UnexpectedError,
)
from domain.images import ImageFormat, ImageQuality
from tests.support.fakes import (
    CountdownToken,
    FakeClipboard,
    FakeFeedbackPort,
    InMemoryFileStore,
)
from tests.support.use_case_env import UseCaseEnv, noop_progress

SRC = Path("C:/docs/informe.pdf")
PARENT = Path("C:/docs")
OUT = Path("C:/docs/out.pdf")
CATALOG = MessageCatalog()


def _export(env: UseCaseEnv, **kwargs: object) -> object:
    request = ImageExportRequest(SRC, PARENT, **kwargs)  # type: ignore[arg-type]
    return env.to_images.execute(request, noop_progress, env.token)


@pytest.fixture
def env() -> UseCaseEnv:
    e = UseCaseEnv()
    e.add_pdf(SRC, 5)
    return e


# --- PdfToImages ----------------------------------------------------------------------------


def test_export_without_range_creates_one_png_per_page_in_a_new_folder(env: UseCaseEnv) -> None:
    result = _export(env)
    folder = PARENT / "informe (imágenes)"
    assert [p.name for p in result.outputs] == [  # type: ignore[attr-defined]
        f"informe_{n:03d}.png" for n in range(1, 6)
    ]
    assert all(p.parent == folder for p in result.outputs)  # type: ignore[attr-defined]
    assert all(p in env.files.files for p in result.outputs)  # type: ignore[attr-defined]
    assert env.files.leftover_temps() == []


def test_export_range_selects_only_those_pages_and_jpg_extension(env: UseCaseEnv) -> None:
    result = _export(env, range_text="2-3, 5", format=ImageFormat.JPG)
    assert [p.name for p in result.outputs] == [  # type: ignore[attr-defined]
        "informe_002.jpg", "informe_003.jpg", "informe_005.jpg",
    ]


def test_export_valid_range_reports_nothing_unusual_for_single_page(env: UseCaseEnv) -> None:
    result = _export(env, range_text="4")
    assert len(result.outputs) == 1  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    ("text", "error"),
    [("", EmptyRange), ("6", PageOutOfBounds), ("0", PageOutOfBounds), ("1;2", InvalidRangeSyntax)],
)
def test_export_invalid_range_writes_nothing_and_carries_the_total(
    env: UseCaseEnv, text: str, error: type[Exception]
) -> None:
    before = env.snapshot()
    with pytest.raises(error) as info:
        _export(env, range_text=text)
    assert info.value.params["total"] == 5  # type: ignore[attr-defined]
    assert "5 páginas" in CATALOG.message_for(info.value)  # type: ignore[arg-type]
    assert not env.began_write()
    env.assert_nothing_left(before)


@pytest.mark.parametrize("quality", [0, 101, -5, 85.5, "85", None, True])
def test_export_invalid_jpg_quality_is_rejected_before_writing(
    env: UseCaseEnv, quality: object
) -> None:
    before = env.snapshot()
    with pytest.raises(InvalidJpgQualityError):
        _export(env, format=ImageFormat.JPG, jpg_quality=quality)
    assert not env.began_write()
    env.assert_nothing_left(before)


def test_export_png_ignores_the_jpg_quality(env: UseCaseEnv) -> None:
    _export(env, format=ImageFormat.PNG, jpg_quality=0)


def test_export_pixel_limit_is_checked_before_writing() -> None:
    env = UseCaseEnv(AppConfig(max_image_side_px=1200))
    env.add_pdf(SRC, 2)
    before = env.snapshot()
    with pytest.raises(ImageTooLargeDpiError):
        _export(env, quality=ImageQuality.HIGH_300)
    assert not env.began_write()
    env.assert_nothing_left(before)
    _export(env, quality=ImageQuality.SCREEN_96)  # 794 x 1123 px: cabe


def test_export_folder_name_is_unique(env: UseCaseEnv) -> None:
    env.files.dirs.add(PARENT / "informe (imágenes)")
    result = _export(env)
    assert result.outputs[0].parent.name == "informe (imágenes) (1)"  # type: ignore[attr-defined]


def test_export_failure_removes_partial_files_and_folder(env: UseCaseEnv) -> None:
    before = env.snapshot()
    with pytest.raises(OperationCancelledError):
        env.to_images.execute(
            ImageExportRequest(SRC, PARENT), noop_progress, CountdownToken(2)
        )
    env.assert_nothing_left(before)


def test_export_insufficient_space_creates_nothing() -> None:
    env = UseCaseEnv()
    env.add_pdf(SRC, 2)
    env.files.free_bytes = 1
    before = env.snapshot()
    with pytest.raises(Exception) as info:
        _export(env)
    assert getattr(info.value, "code", None) == ErrorCode.INSUFFICIENT_SPACE
    env.assert_nothing_left(before)


# --- ImagesToPdf ----------------------------------------------------------------------------


def _images(env: UseCaseEnv, count: int) -> list[Path]:
    paths = [Path(f"C:/img/foto {n:03d}.png") for n in range(count)]
    for path in paths:
        env.add_image(path)
    return paths


def _to_pdf(env: UseCaseEnv, images: list[Path], **kwargs: object) -> object:
    request = ImagesToPdfRequest(images, OUT, **kwargs)  # type: ignore[arg-type]
    return env.from_images.execute(request, noop_progress, env.token)


@pytest.mark.parametrize("count", [0, 201])
def test_image_count_outside_1_to_200_is_rejected_without_writing(count: int) -> None:
    env = UseCaseEnv()
    images = _images(env, count)
    before = env.snapshot()
    with pytest.raises(InvalidImageCountError) as info:
        _to_pdf(env, images)
    message = CATALOG.message_for(info.value)
    assert "entre 1 y 200" in message
    assert not env.began_write()
    env.assert_nothing_left(before)


@pytest.mark.parametrize("count", [1, 200])
def test_image_count_limits_are_accepted(count: int) -> None:
    env = UseCaseEnv()
    result = _to_pdf(env, _images(env, count))
    assert result.page_counts == (count,)  # type: ignore[attr-defined]


def test_pages_follow_the_list_order() -> None:
    env = UseCaseEnv()
    images = list(reversed(_images(env, 4)))
    _to_pdf(env, images)
    assert [p.label for p in env.engine.read_pages(OUT)] == [p.name for p in images]
    assert env.files.leftover_temps() == []


def test_first_problem_file_is_named_and_nothing_is_written() -> None:
    env = UseCaseEnv()
    images = _images(env, 4)
    env.images.invalid = frozenset({images[1], images[3]})
    before = env.snapshot()
    with pytest.raises(ImageDecodeError) as info:
        _to_pdf(env, images)
    assert info.value.name == images[1].name
    assert images[1].name in CATALOG.message_for(info.value)
    assert not env.began_write()
    env.assert_nothing_left(before)


def test_missing_oversized_and_unreadable_images_are_rejected() -> None:
    env = UseCaseEnv(AppConfig(max_image_bytes=10))
    ok = Path("C:/img/ok.png")
    env.files.put(ok, b"x")
    with pytest.raises(InputUnreadableError):
        _to_pdf(env, [ok, Path("C:/img/falta.png")])
    big = Path("C:/img/grande.png")
    env.files.put(big, b"x" * 11)
    with pytest.raises(LimitExceededError) as info:
        _to_pdf(env, [ok, big])
    assert info.value.name == "grande.png"
    assert not env.began_write()


def test_images_destination_rules() -> None:
    env = UseCaseEnv()
    images = _images(env, 2)
    with pytest.raises(DestinationIsSourceError):
        env.from_images.execute(
            ImagesToPdfRequest(images, images[0]), noop_progress, env.token
        )
    env.files.put(OUT, b"viejo")
    with pytest.raises(DestinationExistsError):
        _to_pdf(env, images)
    _to_pdf(env, images, overwrite=True)
    assert len(env.engine.read_pages(OUT)) == 2


def test_images_cancellation_leaves_nothing() -> None:
    env = UseCaseEnv()
    images = _images(env, 3)
    before = env.snapshot()
    with pytest.raises(OperationCancelledError):
        env.from_images.execute(ImagesToPdfRequest(images, OUT), noop_progress, CountdownToken(1))
    env.assert_nothing_left(before)


# --- Sugerencias ----------------------------------------------------------------------------


def _request(**kwargs: object) -> FeedbackRequest:
    values: dict[str, object] = {"category": "Idea", "text": "Me gustaría X", "app_version": "1.2.3"}
    values.update(kwargs)
    return FeedbackRequest(**values)  # type: ignore[arg-type]


def test_send_delivers_only_category_text_and_version() -> None:
    port = FakeFeedbackPort()
    result = SendFeedback(port).execute(_request(text="  hola\x00 mundo  "))
    assert result.status is DeliveryStatus.OPENED
    message, version = port.delivered[0]
    assert (message.category.value, message.text, version) == ("Idea", "hola mundo", "1.2.3")


@pytest.mark.parametrize(
    "status",
    [DeliveryStatus.URL_TOO_LONG, DeliveryStatus.NO_MAIL_CLIENT, DeliveryStatus.NOT_CONFIGURED],
)
def test_delivery_statuses_are_returned_not_raised(status: DeliveryStatus) -> None:
    result = SendFeedback(FakeFeedbackPort(status=status)).execute(_request())
    assert result.status is status
    assert CATALOG.delivery_message(status)


@pytest.mark.parametrize(
    ("kwargs", "error"),
    [
        ({"text": "   "}, EmptyFeedbackError),
        ({"text": "x" * 2001}, FeedbackTooLongError),
        ({"category": "Otra"}, InvalidFeedbackCategoryError),
    ],
)
def test_invalid_messages_never_reach_the_port_or_the_clipboard(
    kwargs: dict[str, object], error: type[Exception]
) -> None:
    port, clipboard = FakeFeedbackPort(), FakeClipboard()
    with pytest.raises(error):
        SendFeedback(port).execute(_request(**kwargs))
    with pytest.raises(error):
        CopyFeedback(clipboard).execute(_request(**kwargs))
    assert port.delivered == [] and clipboard.text is None


def test_port_exception_becomes_a_controlled_error() -> None:
    class Broken:
        def deliver(self, message: object, app_version: str) -> object:
            raise RuntimeError("boom")

    with pytest.raises(UnexpectedError):
        SendFeedback(Broken()).execute(_request())  # type: ignore[arg-type]


def test_copy_puts_category_text_and_version_on_the_clipboard() -> None:
    clipboard = FakeClipboard()
    copied = CopyFeedback(clipboard).execute(_request(category="Problema", text="Falla\nal abrir"))
    assert clipboard.text == copied
    assert "Problema" in copied and "1.2.3" in copied and "Falla\nal abrir" in copied


def test_clipboard_failure_is_a_controlled_error() -> None:
    with pytest.raises(ClipboardError) as info:
        CopyFeedback(FakeClipboard(fail=True)).execute(_request())
    assert "portapapeles" in CATALOG.message_for(info.value)


# --- Limpieza -------------------------------------------------------------------------------


def test_cleanup_removes_orphans_with_the_configured_budget() -> None:
    env = UseCaseEnv(AppConfig(orphan_cleanup_budget_s=1.5))
    pending = env.files.begin_write(Path("C:/docs/x.pdf"), 1)
    budgets: list[float] = []
    real = env.files.cleanup_orphans

    def spy(budget_s: float) -> CleanupReport:
        budgets.append(budget_s)
        return real(budget_s)

    env.files.cleanup_orphans = spy  # type: ignore[method-assign]
    report = CleanupOrphans(env.files, env.clock, env.config).execute()
    assert budgets == [1.5]
    assert (report.removed, report.budget_exhausted) == (1, False)
    assert pending.temp_path not in env.files.files and env.files.journal == []


def test_cleanup_reports_an_exhausted_budget_according_to_the_fake_clock() -> None:
    env = UseCaseEnv()
    real = env.files.cleanup_orphans

    def slow(budget_s: float) -> CleanupReport:
        env.clock.advance(budget_s + 0.5)
        return real(budget_s)

    env.files.cleanup_orphans = slow  # type: ignore[method-assign]
    assert CleanupOrphans(env.files, env.clock, env.config).execute().budget_exhausted


def test_cleanup_within_budget_is_not_flagged() -> None:
    env = UseCaseEnv()
    env.clock.advance(100.0)
    assert not CleanupOrphans(env.files, env.clock, env.config).execute().budget_exhausted


def test_cleanup_never_raises() -> None:
    store = InMemoryFileStore()

    def broken(budget_s: float) -> CleanupReport:
        raise OSError("disco")

    store.cleanup_orphans = broken  # type: ignore[method-assign]
    env = UseCaseEnv()
    report = CleanupOrphans(store, env.clock, env.config).execute()
    assert report.failed == 1

class _Instances:
    """Candado de instancia falso: ``alone`` dice si esta es la única copia de la aplicación."""

    def __init__(self, alone: bool | Exception) -> None:
        self.alone = alone
        self.checks = 0

    def register(self) -> bool:
        return True

    def is_only_instance(self) -> bool:
        self.checks += 1
        if isinstance(self.alone, Exception):
            raise self.alone
        return self.alone

    def release(self) -> None:
        return None


def test_cleanup_runs_when_this_is_the_only_instance() -> None:
    env = UseCaseEnv()
    pending = env.files.begin_write(Path("C:/docs/x.pdf"), 1)
    instances = _Instances(alone=True)
    report = CleanupOrphans(env.files, env.clock, env.config, instances).execute()
    assert instances.checks == 1 and report.removed == 1
    assert pending.temp_path not in env.files.files


def test_cleanup_is_skipped_without_error_when_another_instance_is_alive() -> None:
    env = UseCaseEnv()
    pending = env.files.begin_write(Path("C:/docs/x.pdf"), 1)
    env.files.cleanup_orphans = lambda budget_s: (_ for _ in ()).throw(AssertionError("no debe limpiar"))  # type: ignore[method-assign]
    report = CleanupOrphans(env.files, env.clock, env.config, _Instances(alone=False)).execute()
    assert (report.removed, report.failed, report.budget_exhausted) == (0, 0, False)
    assert pending.temp_path in env.files.files and env.files.journal != []


def test_cleanup_is_skipped_when_the_instance_check_itself_fails() -> None:
    env = UseCaseEnv()
    env.files.begin_write(Path("C:/docs/x.pdf"), 1)
    report = CleanupOrphans(env.files, env.clock, env.config, _Instances(alone=OSError("candado"))).execute()
    assert (report.removed, report.failed) == (0, 0)
    assert env.files.journal != []
