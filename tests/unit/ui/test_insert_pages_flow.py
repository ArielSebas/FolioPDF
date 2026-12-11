"""«Insertar páginas» de punta a punta: ribbon, popup de copia sin contraseña, destino, reintentos
y limpieza de los temporales de las capturas pegadas."""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pytestqt.qtbot import QtBot

from application.cancellation import CancellationToken
from application.messages_es import MessageCatalog
from application.operation_registry import OperationRegistry
from application.ports.pdf_engine import PdfInfo
from application.progress import ProgressCallback
from application.use_cases.common import OperationResult, ResultNotice
from application.use_cases.insert_pages import (
    InsertImageSource,
    InsertPagesRequest,
    InsertPdfSource,
)
from domain.errors import (
    DestinationExistsError,
    DestinationIsSourceError,
    DestinationLockedError,
    OperationCancelledError,
    PageOutOfBounds,
)
from domain.insert_pages import InsertPlacement
from domain.ocr_selection import OperationKind
from ui import strings_es
from ui.dialogs.conflict_dialog import ConflictChoice, LockedChoice
from ui.dialogs.insert_choice import InsertPagesChoice
from ui.dialogs.unprotected_copy_dialog import UnprotectedCopyDecision
from ui.main_window import MainWindow
from ui.operation_controller import FeedbackServices, OperationController, _Pending
from ui.workers.qt_operation_runner import OperationBusyError, QtOperationRunner

DOC = Path("C:/docs/informe.pdf")
EXTERNAL = Path("C:/docs/externo.pdf")
OUT = Path("C:/out/informe (insertado).pdf")
OTHER_OUT = Path("C:/out/otro.pdf")


class _Temp:
    """Temporal de captura pegada: un archivo real que se borra al cerrarlo."""

    def __init__(self, path: Path) -> None:
        self.path = path
        path.write_bytes(b"png")
        self.closed = 0

    def __enter__(self) -> _Temp:
        return self

    def __exit__(self, *exc: object) -> None:
        self.closed += 1
        self.path.unlink(missing_ok=True)


class _BrokenTemp(_Temp):
    def __exit__(self, *exc: object) -> None:
        self.closed += 1
        raise OSError("no se pudo borrar")


class _Dialogs:
    def __init__(
        self,
        choice: InsertPagesChoice | None,
        *,
        save_to: list[Path | None] | None = None,
        conflict: ConflictChoice = ConflictChoice.REPLACE,
        locked: LockedChoice = LockedChoice.RETRY,
        popup: list[UnprotectedCopyDecision] | None = None,
    ) -> None:
        self.choice = choice
        self.save_to = save_to if save_to is not None else [OUT]
        self.conflict_choice = conflict
        self.locked_choice = locked
        self.popup = popup if popup is not None else [UnprotectedCopyDecision(True)]
        self.events: list[str] = []
        self.insert_args: list[tuple[int, int]] = []
        self.saved: list[tuple[str, Path, str]] = []
        self.messages: list[str] = []
        self.infos: list[str] = []
        self.watch: list[_Temp] = []
        self.temps_alive_when: dict[str, list[bool]] = {}

    def _note(self, name: str) -> None:
        self.events.append(name)
        self.temps_alive_when.setdefault(name, []).append(all(t.path.exists() for t in self.watch))

    def confirm_unprotected_copy(self, source_name: str) -> UnprotectedCopyDecision:
        self._note("confirm")
        return self.popup.pop(0) if self.popup else UnprotectedCopyDecision(True)

    def insert_pages_options(self, total_pages: int, current_page: int) -> InsertPagesChoice | None:
        self._note("insert_pages_options")
        self.insert_args.append((total_pages, current_page))
        return self.choice

    def save_file(self, title: str, suggested: Path, file_filter: str) -> Path | None:
        self._note("save_file")
        self.saved.append((title, suggested, file_filter))
        return self.save_to.pop(0) if len(self.save_to) > 1 else self.save_to[0]

    def conflict(self, file_name: str, alternative: str) -> ConflictChoice:
        self._note("conflict")
        return self.conflict_choice

    def locked(self, message: str) -> LockedChoice:
        self._note("locked")
        return self.locked_choice

    def message(self, text: str) -> None:
        self._note("message")
        self.messages.append(text)

    def info(self, text: str) -> None:
        self._note("info")
        self.infos.append(text)


class _Inserter:
    """Caso de uso simulado: cada llamada sigue el guion ``script`` (resultado o error)."""

    def __init__(self, *script: object, watch: list[_Temp] | None = None) -> None:
        self.script = list(script)
        self.requests: list[InsertPagesRequest] = []
        self.watch = watch if watch is not None else []
        self.alive_during_run: list[bool] = []

    def execute(
        self, request: InsertPagesRequest, progress: ProgressCallback, token: CancellationToken
    ) -> OperationResult:
        self.requests.append(request)
        self.alive_during_run.append(all(t.path.exists() for t in self.watch))
        step = self.script.pop(0) if self.script else OperationResult((request.destination,), (9,))
        if isinstance(step, Exception):
            raise step
        assert isinstance(step, OperationResult)
        return step


class _Opener:
    def open_path(self, path: Path) -> None: ...
    def reveal_in_folder(self, path: Path) -> None: ...


def make(
    qtbot: QtBot,
    dialogs: _Dialogs,
    inserter: _Inserter,
    *,
    protected: bool = False,
) -> tuple[MainWindow, OperationController, list[tuple[tuple[Path, ...], tuple[ResultNotice, ...]]]]:
    window = MainWindow(
        validate_pdf=lambda path: PdfInfo(7, protected, False, True),
        shell_opener=_Opener(),  # type: ignore[arg-type]
    )
    qtbot.addWidget(window)
    assert window.open_pdf(DOC) and window.document_protected is protected
    shown: list[tuple[tuple[Path, ...], tuple[ResultNotice, ...]]] = []
    original = window.show_result

    def spy(outputs: Sequence[Path], notices: Sequence[ResultNotice] = (), summary: str | None = None) -> None:
        shown.append((tuple(outputs), tuple(notices)))
        original(outputs, notices, summary)

    window.show_result = spy  # type: ignore[method-assign]
    runner = QtOperationRunner(OperationRegistry(), MessageCatalog(), parent=window)
    feedback = FeedbackServices(send=None, copy=None, app_version="0", mail_configured=False)  # type: ignore[arg-type]
    files = SimpleNamespace(list_names=lambda folder: frozenset({"informe (insertado).pdf"}))
    controller = OperationController(
        window, runner, SimpleNamespace(insert_pages=inserter), files, feedback, dialogs  # type: ignore[arg-type]
    )
    return window, controller, shown


def choice_with(temps: Sequence[_Temp] = ()) -> InsertPagesChoice:
    items: list[Any] = [InsertPdfSource(EXTERNAL, pages=(0, 2))]
    items.extend(InsertImageSource(t.path) for t in temps)
    return InsertPagesChoice(
        InsertPlacement.AFTER_PAGE, 3, tuple(items), tuple(temps)  # type: ignore[arg-type]
    )


def settle(qtbot: QtBot, controller: OperationController) -> None:
    qtbot.waitUntil(lambda: not controller.is_running, timeout=5000)


# -- flujo completo -------------------------------------------------------------------------------


def test_a_successful_insert_runs_the_use_case_and_shows_the_result(qtbot: QtBot, tmp_path: Path) -> None:
    temp = _Temp(tmp_path / "captura.png")
    dialogs = _Dialogs(choice_with([temp]))
    dialogs.watch = [temp]
    inserter = _Inserter(watch=[temp])
    window, controller, shown = make(qtbot, dialogs, inserter)
    controller.insert_pages()
    settle(qtbot, controller)
    qtbot.waitUntil(lambda: bool(shown), timeout=3000)
    assert dialogs.events == ["insert_pages_options", "save_file"]  # sin popup: el PDF no está protegido
    assert dialogs.insert_args == [(7, 1)]  # páginas del PDF abierto y página visible (base 1)
    title, suggested, _filter = dialogs.saved[0]
    assert suggested == DOC.with_name("informe (insertado).pdf") and title == strings_es.FileDialogs.SAVE_PDF_TITLE
    (request,) = inserter.requests
    assert request.base_source == DOC and request.destination == OUT
    assert request.placement is InsertPlacement.AFTER_PAGE and request.reference_page == 3
    assert request.items == (InsertPdfSource(EXTERNAL, pages=(0, 2)), InsertImageSource(temp.path))
    assert inserter.alive_during_run == [True]  # la captura existe mientras se inserta
    assert shown == [((OUT,), ())]
    assert window.confirmation_panel is not None and not window.confirmation_panel.protection_box.isVisibleTo(window)
    assert not temp.path.exists() and temp.closed == 1  # y se limpia al terminar


def test_a_cancelled_insert_dialog_does_nothing(qtbot: QtBot) -> None:
    dialogs = _Dialogs(None)
    inserter = _Inserter()
    _window, controller, _shown = make(qtbot, dialogs, inserter)
    controller.insert_pages()
    assert dialogs.events == ["insert_pages_options"] and inserter.requests == []


def test_nothing_happens_without_an_open_document(qtbot: QtBot) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    runner = QtOperationRunner(OperationRegistry(), MessageCatalog(), parent=window)
    dialogs = _Dialogs(choice_with())
    controller = OperationController(
        window, runner, SimpleNamespace(), SimpleNamespace(), None, dialogs  # type: ignore[arg-type]
    )
    controller.insert_pages()
    assert dialogs.events == []


# -- PDF protegido abierto ----------------------------------------------------------------------------


def test_a_protected_document_asks_before_opening_the_dialog(qtbot: QtBot) -> None:
    dialogs = _Dialogs(choice_with(), popup=[UnprotectedCopyDecision(True)])
    inserter = _Inserter()
    window, controller, shown = make(qtbot, dialogs, inserter, protected=True)
    controller.insert_pages()
    settle(qtbot, controller)
    qtbot.waitUntil(lambda: bool(shown), timeout=3000)
    assert dialogs.events[:3] == ["confirm", "insert_pages_options", "save_file"]
    assert shown == [((OUT,), (ResultNotice.PROTECTION_NOT_KEPT,))]
    panel = window.confirmation_panel
    assert panel is not None and panel.protection_box.isVisibleTo(window)


def test_cancelling_the_popup_opens_nothing_and_runs_nothing(qtbot: QtBot) -> None:
    dialogs = _Dialogs(choice_with(), popup=[UnprotectedCopyDecision(False)])
    inserter = _Inserter()
    _window, controller, shown = make(qtbot, dialogs, inserter, protected=True)
    controller.insert_pages()
    qtbot.wait(100)
    assert dialogs.events == ["confirm"]
    assert inserter.requests == [] and shown == [] and not controller.is_running


def test_do_not_warn_again_works_like_in_the_other_tools(qtbot: QtBot) -> None:
    dialogs = _Dialogs(choice_with(), popup=[UnprotectedCopyDecision(True, remember=True)])
    inserter = _Inserter()
    _window, controller, shown = make(qtbot, dialogs, inserter, protected=True)
    controller.insert_pages()
    settle(qtbot, controller)
    qtbot.waitUntil(lambda: len(shown) == 1, timeout=3000)
    controller.insert_pages()
    settle(qtbot, controller)
    qtbot.waitUntil(lambda: len(shown) == 2, timeout=3000)
    assert dialogs.events.count("confirm") == 1


def test_the_notice_is_driven_by_the_base_source_of_the_request(qtbot: QtBot) -> None:
    """Si el origen no es el PDF abierto, no hay aviso (aunque el abierto esté protegido)."""
    dialogs = _Dialogs(choice_with())
    inserter = _Inserter()
    _window, controller, shown = make(qtbot, dialogs, inserter, protected=True)
    request = SimpleNamespace(base_source=Path("C:/docs/otro.pdf"), items=(), destination=OUT)
    controller._start(
        _Pending(
            OperationKind.INSERT_PAGES, request, lambda r, progress, token: OperationResult((OUT,), (1,))
        )
    )
    settle(qtbot, controller)
    qtbot.waitUntil(lambda: bool(shown), timeout=3000)
    assert shown == [((OUT,), ())]


# -- destino y limpieza de temporales --------------------------------------------------------------------


def test_cancelling_the_save_dialog_cleans_every_capture_at_once(qtbot: QtBot, tmp_path: Path) -> None:
    temps = [_Temp(tmp_path / "uno.png"), _Temp(tmp_path / "dos.png")]
    dialogs = _Dialogs(choice_with(temps), save_to=[None])
    inserter = _Inserter()
    _window, controller, _shown = make(qtbot, dialogs, inserter)
    controller.insert_pages()
    assert [t.path.exists() for t in temps] == [False, False] and [t.closed for t in temps] == [1, 1]
    assert inserter.requests == [] and not controller.is_running


def test_a_failing_temp_does_not_stop_the_others_from_being_cleaned(qtbot: QtBot, tmp_path: Path) -> None:
    broken, good = _BrokenTemp(tmp_path / "rota.png"), _Temp(tmp_path / "buena.png")
    dialogs = _Dialogs(choice_with([broken, good]), save_to=[None])
    _window, controller, _shown = make(qtbot, dialogs, _Inserter())
    controller.insert_pages()
    assert broken.closed == 1 and good.closed == 1 and not good.path.exists()


def test_replacing_keeps_the_captures_alive_for_the_retry_and_cleans_after_it(
    qtbot: QtBot, tmp_path: Path
) -> None:
    temp = _Temp(tmp_path / "captura.png")
    dialogs = _Dialogs(choice_with([temp]), conflict=ConflictChoice.REPLACE)
    dialogs.watch = [temp]
    inserter = _Inserter(DestinationExistsError(OUT.name), watch=[temp])
    _window, controller, shown = make(qtbot, dialogs, inserter)
    controller.insert_pages()
    qtbot.waitUntil(lambda: bool(shown), timeout=5000)
    settle(qtbot, controller)
    assert [r.overwrite for r in inserter.requests] == [False, True]
    assert dialogs.temps_alive_when["conflict"] == [True]  # durante la decisión siguen ahí
    assert inserter.alive_during_run == [True, True]  # y durante el reintento
    assert temp.closed == 1 and not temp.path.exists()  # solo se limpian al concluir el reintento


def test_using_an_alternative_name_keeps_the_captures_for_the_retry(qtbot: QtBot, tmp_path: Path) -> None:
    temp = _Temp(tmp_path / "captura.png")
    dialogs = _Dialogs(choice_with([temp]), conflict=ConflictChoice.USE_ALTERNATIVE)
    inserter = _Inserter(DestinationExistsError(OUT.name), watch=[temp])
    _window, controller, shown = make(qtbot, dialogs, inserter)
    controller.insert_pages()
    qtbot.waitUntil(lambda: bool(shown), timeout=5000)
    settle(qtbot, controller)
    first, second = inserter.requests
    assert second.destination != first.destination and second.overwrite is False
    assert inserter.alive_during_run == [True, True]
    assert temp.closed == 1


def test_a_locked_destination_retried_keeps_the_captures(qtbot: QtBot, tmp_path: Path) -> None:
    temp = _Temp(tmp_path / "captura.png")
    dialogs = _Dialogs(choice_with([temp]), locked=LockedChoice.RETRY)
    inserter = _Inserter(DestinationLockedError(), watch=[temp])
    _window, controller, shown = make(qtbot, dialogs, inserter)
    controller.insert_pages()
    qtbot.waitUntil(lambda: bool(shown), timeout=5000)
    settle(qtbot, controller)
    assert len(inserter.requests) == 2 and inserter.alive_during_run == [True, True]
    assert temp.closed == 1


def test_destination_is_source_with_a_new_name_keeps_the_captures(qtbot: QtBot, tmp_path: Path) -> None:
    temp = _Temp(tmp_path / "captura.png")
    dialogs = _Dialogs(choice_with([temp]), save_to=[DOC, OTHER_OUT])
    inserter = _Inserter(DestinationIsSourceError(), watch=[temp])
    _window, controller, shown = make(qtbot, dialogs, inserter)
    controller.insert_pages()
    qtbot.waitUntil(lambda: bool(shown), timeout=5000)
    settle(qtbot, controller)
    assert [r.destination for r in inserter.requests] == [DOC, OTHER_OUT]
    assert inserter.alive_during_run == [True, True] and temp.closed == 1


@pytest.mark.parametrize(
    "decision",
    [
        {"conflict": ConflictChoice.CANCEL},
        {"locked": LockedChoice.CANCEL},
    ],
    ids=["conflicto-cancelado", "bloqueo-cancelado"],
)
def test_giving_up_after_a_destination_problem_cleans_the_captures(
    qtbot: QtBot, tmp_path: Path, decision: dict[str, Any]
) -> None:
    temp = _Temp(tmp_path / "captura.png")
    error = DestinationExistsError(OUT.name) if "conflict" in decision else DestinationLockedError()
    dialogs = _Dialogs(choice_with([temp]), **decision)
    dialogs.watch = [temp]
    inserter = _Inserter(error, watch=[temp])
    _window, controller, _shown = make(qtbot, dialogs, inserter)
    controller.insert_pages()
    qtbot.waitUntil(lambda: temp.closed == 1, timeout=5000)
    settle(qtbot, controller)
    key = "conflict" if "conflict" in decision else "locked"
    assert dialogs.temps_alive_when[key] == [True]  # la decisión se tomó con las capturas vivas
    assert len(inserter.requests) == 1 and not temp.path.exists()


def test_a_definitive_failure_shows_the_message_and_cleans_the_captures(qtbot: QtBot, tmp_path: Path) -> None:
    temp = _Temp(tmp_path / "captura.png")
    dialogs = _Dialogs(choice_with([temp]))
    inserter = _Inserter(PageOutOfBounds(9, 7), watch=[temp])
    _window, controller, shown = make(qtbot, dialogs, inserter)
    controller.insert_pages()
    qtbot.waitUntil(lambda: temp.closed == 1, timeout=5000)
    settle(qtbot, controller)
    assert shown == [] and len(dialogs.messages) == 1 and "7 páginas" in dialogs.messages[0]
    assert not temp.path.exists() and len(inserter.requests) == 1


def test_cancelling_while_running_cleans_the_captures(qtbot: QtBot, tmp_path: Path) -> None:
    temp = _Temp(tmp_path / "captura.png")
    dialogs = _Dialogs(choice_with([temp]))
    inserter = _Inserter(OperationCancelledError(), watch=[temp])
    _window, controller, shown = make(qtbot, dialogs, inserter)
    controller.insert_pages()
    qtbot.waitUntil(lambda: temp.closed == 1, timeout=5000)
    settle(qtbot, controller)
    assert dialogs.infos == [strings_es.Dialogs.OPERATION_CANCELLED] and shown == []
    assert not temp.path.exists()


def test_each_run_cleans_its_captures_exactly_once(qtbot: QtBot, tmp_path: Path) -> None:
    temp = _Temp(tmp_path / "captura.png")
    dialogs = _Dialogs(choice_with([temp]))
    inserter = _Inserter()
    _window, controller, shown = make(qtbot, dialogs, inserter)
    controller.insert_pages()
    qtbot.waitUntil(lambda: bool(shown), timeout=5000)
    settle(qtbot, controller)
    qtbot.wait(50)
    assert temp.closed == 1


def test_a_busy_controller_cleans_the_pending_captures_straight_away(qtbot: QtBot, tmp_path: Path) -> None:
    temp = _Temp(tmp_path / "captura.png")
    dialogs = _Dialogs(None)
    _window, controller, _shown = make(qtbot, dialogs, _Inserter())
    controller._current = object()  # type: ignore[assignment]  # hay otra operación en curso
    cleaned: list[int] = []
    pending = _Pending(
        OperationKind.INSERT_PAGES,
        SimpleNamespace(base_source=DOC, items=(), destination=OUT),
        lambda request, progress, token: None,
        lambda: (cleaned.append(1), temp.__exit__(None, None, None)),  # type: ignore[arg-type,return-value]
    )
    controller._start(pending)
    assert cleaned == [1] and temp.closed == 1
    assert dialogs.messages == [strings_es.Dialogs.OPERATION_BUSY]
    controller._current = None


def test_the_runner_refusing_to_start_cleans_the_pending_captures(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    temp = _Temp(tmp_path / "captura.png")
    dialogs = _Dialogs(choice_with([temp]))
    _window, controller, _shown = make(qtbot, dialogs, _Inserter())

    def refuse(*args: object, **kwargs: object) -> None:
        raise OperationBusyError

    monkeypatch.setattr(controller._runner, "start", refuse)
    controller.insert_pages()
    assert temp.closed == 1 and not temp.path.exists()
    assert dialogs.messages == [strings_es.Dialogs.OPERATION_BUSY] and not controller.is_running


# -- _Pending ---------------------------------------------------------------------------------------------------


def test_pending_locks_the_base_the_destination_and_every_item() -> None:
    image = Path("C:/docs/foto.png")
    request = InsertPagesRequest(
        base_source=DOC,
        items=(InsertPdfSource(EXTERNAL), InsertImageSource(image)),
        placement=InsertPlacement.END,
        destination=OUT,
    )
    pending = _Pending(OperationKind.INSERT_PAGES, request, lambda r, p, t: None)
    assert set(pending.locked_paths()) == {DOC, OUT, EXTERNAL, image}
    assert len(pending.locked_paths()) == 4


def test_changed_keeps_the_cleanup_and_updates_the_request() -> None:
    calls: list[int] = []
    request = InsertPagesRequest(DOC, (InsertImageSource(Path("C:/a.png")),), InsertPlacement.END, OUT)
    pending = _Pending(OperationKind.INSERT_PAGES, request, lambda r, p, t: None, lambda: calls.append(1))
    again = pending.changed(overwrite=True, destination=OTHER_OUT)
    assert again.request.overwrite is True and again.request.destination == OTHER_OUT
    assert again.cleanup is pending.cleanup
    again.finish()
    assert calls == [1]
    assert _Pending(OperationKind.INSERT_PAGES, request, lambda r, p, t: None).changed().cleanup is None


# -- Ribbon ------------------------------------------------------------------------------------------------------


class _Actions:
    def __init__(self) -> None:
        self.inserted = 0

    def insert_pages(self) -> None:
        self.inserted += 1

    def __getattr__(self, name: str) -> Any:
        return lambda *args, **kwargs: None


def test_the_ribbon_button_follows_the_document_and_triggers_the_action(qtbot: QtBot) -> None:
    window = MainWindow(validate_pdf=lambda path: PdfInfo(7, False, False, True))
    qtbot.addWidget(window)
    button = window.organize_tab.insert_button
    assert button.text() == strings_es.Ribbon.INSERT_PAGES.label
    assert button in window.organize_tab.document_tools and button.icon_name == "insert_pages"
    assert not button.isEnabled() and button.blocked_reason == strings_es.Ribbon.NEEDS_DOCUMENT_TOOLTIP
    actions = _Actions()
    window.bind_operations(actions)  # type: ignore[arg-type]
    button.click()
    assert actions.inserted == 0  # deshabilitado: no dispara
    assert window.open_pdf(DOC)
    assert button.isEnabled()
    button.click()
    assert actions.inserted == 1
    window.set_document_open(None)
    assert not button.isEnabled()


def test_the_current_page_comes_from_the_window(qtbot: QtBot) -> None:
    window = MainWindow(validate_pdf=lambda path: PdfInfo(7, False, False, True))
    qtbot.addWidget(window)
    assert window.current_page == 1
