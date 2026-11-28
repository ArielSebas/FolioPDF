"""«Archivos recientes»: bienvenida, menú «Recientes» y recuperación de archivos movidos."""
from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path

from pytestqt.qtbot import QtBot

from application.ports.file_store import FileStorePort, InputFileStat
from application.ports.pdf_engine import PdfInfo
from application.use_cases.recent_files import RecentFiles
from ui import strings_es
from ui.dialogs import missing_recent_dialog
from ui.dialogs.missing_recent_dialog import MissingChoice, MissingRecentOutcome
from ui.main_window import MainWindow
from ui.styles.loader import read_stylesheet
from ui.welcome.welcome_view import MAX_WELCOME_RECENT


class MemoryPort:
    def __init__(self) -> None:
        self.stored: tuple[str, ...] = ()

    def load(self) -> tuple[str, ...]:
        return self.stored

    def save(self, entries: Sequence[str]) -> None:
        self.stored = tuple(entries)


class DiskStats:
    def exists(self, path: Path) -> bool:
        return path.exists()

    def stat_input(self, path: Path) -> InputFileStat:
        return InputFileStat(path.exists(), path.is_file(), path.is_file(), 0)


class Scenario:
    """Respuestas inyectadas para el diálogo de archivo movido y el selector de archivos."""

    def __init__(self, outcome: MissingRecentOutcome | None = None, picked: Path | None = None):
        self.outcome = outcome or MissingRecentOutcome(MissingChoice.CANCEL)
        self.picked = picked
        self.prompts: list[Path] = []
        self.picker_folders: list[Path | None] = []

    def prompt(self, path: Path) -> MissingRecentOutcome:
        self.prompts.append(path)
        return self.outcome

    def pick_from(self, folder: Path | None, _title: str) -> Path | None:
        self.picker_folders.append(folder)
        return self.picked


def make_pdf(folder: Path, name: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(b"%PDF-1.4")
    return path


def make(
    qtbot: QtBot, messages: list[str] | None = None, scenario: Scenario | None = None
) -> tuple[MainWindow, RecentFiles, Scenario]:
    files: FileStorePort = DiskStats()  # type: ignore[assignment]
    recent = RecentFiles(MemoryPort(), files)
    chosen = scenario or Scenario()
    window = MainWindow(
        validate_pdf=lambda path: PdfInfo(3, False, False, True),
        pick_pdf=lambda: None,
        show_message=(messages if messages is not None else []).append,
        recent_files=recent,
        pick_pdf_from=chosen.pick_from,
        missing_recent_prompt=chosen.prompt,
    )
    qtbot.addWidget(window)
    window.resize(1000, 700)
    window.show()
    return window, recent, chosen


def menu_texts(window: MainWindow) -> list[str]:
    return [a.text() for a in window.home_tab.recent_menu.actions() if not a.isSeparator()]


# -- historial y bienvenida --------------------------------------------------------------


def test_welcome_section_is_hidden_without_history(qtbot: QtBot) -> None:
    window, _recent, _scenario = make(qtbot)
    assert not window.welcome_view.recent_section.isVisible()


def test_every_open_path_registers_the_pdf(qtbot: QtBot, tmp_path: Path) -> None:
    window, recent, _scenario = make(qtbot)
    first, second, third = (make_pdf(tmp_path, f"{n}.pdf") for n in "abc")
    assert window.open_pdf(first)
    window.welcome_view.handle_dropped([second])  # arrastrar y soltar
    window._pick_pdf = lambda: third  # type: ignore[method-assign]
    assert window.prompt_open_pdf()  # botón Abrir / Cambiar PDF
    assert recent.list_recent() == (third, second, first)


def test_failed_open_is_not_registered(qtbot: QtBot, tmp_path: Path) -> None:
    window, recent, _scenario = make(qtbot)
    window._validate_pdf = lambda path: (_ for _ in ()).throw(ValueError())  # type: ignore[assignment]
    assert not window.open_pdf(make_pdf(tmp_path, "a.pdf"))
    assert recent.list_recent() == ()


def test_welcome_card_shows_name_folder_tooltip_and_opens_on_click(
    qtbot: QtBot, tmp_path: Path
) -> None:
    window, _recent, _scenario = make(qtbot)
    pdf = make_pdf(tmp_path / "Documentos", "Informe & datos.pdf")
    window.open_pdf(pdf)
    window.set_document_open(None)
    view = window.welcome_view
    assert view.recent_section.isVisible()
    card = view.recent_cards[0]
    assert card.name_label.full_text == "Informe & datos.pdf"
    assert card.folder_label.full_text == "Documentos"
    assert card.toolTip() == str(pdf)
    with qtbot.waitSignal(view.recent_open_requested) as blocker:
        card.click()
    assert blocker.args == [pdf]


def test_welcome_shows_at_most_five_and_clear_button_empties_everything(
    qtbot: QtBot, tmp_path: Path
) -> None:
    window, recent, _scenario = make(qtbot)
    for number in range(8):
        window.open_pdf(make_pdf(tmp_path, f"f{number}.pdf"))
    window.set_document_open(None)
    assert len(window.welcome_view.recent_cards) == MAX_WELCOME_RECENT == 5
    assert len(window.home_tab.recent_actions) == 8
    window.welcome_view.clear_recent_button.click()
    assert recent.list_recent() == ()
    assert not window.welcome_view.recent_section.isVisible()
    assert menu_texts(window)[0] == strings_es.Recent.EMPTY


def test_cards_do_not_squash_the_drop_zone_at_minimum_size(qtbot: QtBot, tmp_path: Path) -> None:
    window, _recent, _scenario = make(qtbot)
    for number in range(5):
        window.open_pdf(make_pdf(tmp_path, f"f{number}.pdf"))
    window.set_document_open(None)
    window.resize(window.minimumWidth(), window.minimumHeight())
    qtbot.wait(50)
    assert window.welcome_view.drop_zone.height() >= 100


# -- menú «Recientes» ---------------------------------------------------------------------


def test_menu_is_available_with_a_document_open_and_lists_files(
    qtbot: QtBot, tmp_path: Path
) -> None:
    window, _recent, _scenario = make(qtbot)
    first = make_pdf(tmp_path / "Docs", "a.pdf")
    second = make_pdf(tmp_path / "Docs", "b.pdf")
    window.open_pdf(first)
    window.open_pdf(second)
    assert window.has_document and window.home_tab.recent_button.isEnabled()
    assert menu_texts(window) == [
        "b.pdf  —  Docs",
        "a.pdf  —  Docs",
        strings_es.Recent.CLEAR.label,
    ]
    assert window.home_tab.recent_actions[1].toolTip() == str(first)
    window.home_tab.recent_actions[1].trigger()
    assert window.document_path == first
    assert len(strings_es.Ribbon.RECENT.tooltip) <= strings_es.RIBBON_TOOLTIP_MAX_CHARS


def test_menu_items_have_pdf_icon_and_escape_ampersand_in_name_and_folder(
    qtbot: QtBot, tmp_path: Path
) -> None:
    window, _recent, _scenario = make(qtbot)
    window.open_pdf(make_pdf(tmp_path / "Ropa & Moda", "Informe & datos.pdf"))
    action = window.home_tab.recent_actions[0]
    assert not action.icon().isNull()
    assert action.text() == "Informe && datos.pdf  —  Ropa && Moda"
    assert action.toolTip().endswith("Informe & datos.pdf")


def test_empty_menu_says_no_recent_files_and_disables_clear(qtbot: QtBot) -> None:
    window, _recent, _scenario = make(qtbot)
    actions = [a for a in window.home_tab.recent_menu.actions() if not a.isSeparator()]
    assert [a.text() for a in actions] == [strings_es.Recent.EMPTY, strings_es.Recent.CLEAR.label]
    assert not actions[0].isEnabled() and not actions[1].isEnabled()


def test_clear_from_menu(qtbot: QtBot, tmp_path: Path) -> None:
    window, recent, _scenario = make(qtbot)
    window.open_pdf(make_pdf(tmp_path, "a.pdf"))
    window.home_tab.clear_recent_action.trigger()
    assert recent.list_recent() == ()
    assert window.home_tab.recent_actions == []


def _qss_block(selector: str) -> str:
    match = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", read_stylesheet())
    assert match is not None, selector
    return match.group(1)


def test_menu_hover_is_light_blue_with_dark_blue_text() -> None:
    selected = _qss_block("QMenu::item:selected")
    assert "background-color: #e8effc" in selected
    assert "color: #1d4ed8" in selected  # texto legible sobre el fondo azul muy suave
    assert "background-color: #ffffff" in _qss_block("QMenu")
    assert "color: #1e293b" in _qss_block("QMenu::item")


# -- archivo reciente movido o borrado ----------------------------------------------------


def test_missing_file_asks_and_cancel_changes_nothing(qtbot: QtBot, tmp_path: Path) -> None:
    window, recent, scenario = make(qtbot)
    gone, kept = make_pdf(tmp_path, "gone.pdf"), make_pdf(tmp_path, "kept.pdf")
    window.open_pdf(gone)
    window.open_pdf(kept)
    window.set_document_open(None)
    gone.unlink()
    assert not window.open_recent(gone)
    assert scenario.prompts == [gone]
    assert recent.list_recent() == (kept, gone)
    assert not window.has_document


def test_remove_from_history_drops_only_the_broken_entry(qtbot: QtBot, tmp_path: Path) -> None:
    scenario = Scenario(MissingRecentOutcome(MissingChoice.REMOVE))
    window, recent, _ = make(qtbot, scenario=scenario)
    gone, kept = make_pdf(tmp_path, "gone.pdf"), make_pdf(tmp_path, "kept.pdf")
    window.open_pdf(gone)
    window.open_pdf(kept)
    window.set_document_open(None)
    gone.unlink()
    assert not window.open_recent(gone)
    assert recent.list_recent() == (kept,)
    assert len(window.welcome_view.recent_cards) == 1
    assert not window.has_document


def test_confirmed_search_result_replaces_the_old_path(qtbot: QtBot, tmp_path: Path) -> None:
    old = make_pdf(tmp_path / "viejo", "informe.pdf")
    other = make_pdf(tmp_path, "otro.pdf")
    new = make_pdf(tmp_path / "nuevo", "informe.pdf")
    scenario = Scenario(MissingRecentOutcome(MissingChoice.OPEN_FOUND, new))
    window, recent, _ = make(qtbot, scenario=scenario)
    window.open_pdf(old)
    window.open_pdf(other)
    window.set_document_open(None)
    old.unlink()
    assert window.open_recent(old)
    assert window.document_path == new
    assert recent.list_recent() == (new, other)


def test_manual_locate_starts_in_nearest_existing_folder_and_replaces(
    qtbot: QtBot, tmp_path: Path
) -> None:
    old = make_pdf(tmp_path / "carpeta" / "sub", "informe.pdf")
    new = make_pdf(tmp_path / "otra", "informe.pdf")
    scenario = Scenario(MissingRecentOutcome(MissingChoice.LOCATE), picked=new)
    window, recent, _ = make(qtbot, scenario=scenario)
    window.open_pdf(old)
    window.set_document_open(None)
    old.unlink()
    (tmp_path / "carpeta" / "sub").rmdir()  # la carpeta original tampoco existe
    assert window.open_recent(old)
    assert scenario.picker_folders == [tmp_path / "carpeta"]
    assert recent.list_recent() == (new,)
    assert window.document_path == new


def test_manual_locate_cancelled_keeps_the_entry(qtbot: QtBot, tmp_path: Path) -> None:
    old = make_pdf(tmp_path, "informe.pdf")
    scenario = Scenario(MissingRecentOutcome(MissingChoice.LOCATE), picked=None)
    window, recent, _ = make(qtbot, scenario=scenario)
    window.open_pdf(old)
    window.set_document_open(None)
    old.unlink()
    assert not window.open_recent(old)
    assert recent.list_recent() == (old,)
    assert not window.has_document


def test_relocated_file_that_fails_to_open_keeps_the_old_entry(
    qtbot: QtBot, tmp_path: Path
) -> None:
    old = make_pdf(tmp_path, "informe.pdf")
    new = make_pdf(tmp_path / "otra", "informe.pdf")
    scenario = Scenario(MissingRecentOutcome(MissingChoice.OPEN_FOUND, new))
    messages: list[str] = []
    window, recent, _ = make(qtbot, messages, scenario)
    window.open_pdf(old)
    window.set_document_open(None)
    old.unlink()
    window._validate_pdf = lambda path: (_ for _ in ()).throw(ValueError())  # type: ignore[assignment]
    assert not window.open_recent(old)
    assert len(messages) == 1
    assert recent.list_recent() == (old,)


def test_missing_file_clicked_in_menu_uses_the_same_flow(qtbot: QtBot, tmp_path: Path) -> None:
    scenario = Scenario(MissingRecentOutcome(MissingChoice.REMOVE))
    window, recent, _ = make(qtbot, scenario=scenario)
    gone = make_pdf(tmp_path, "gone.pdf")
    window.open_pdf(gone)
    gone.unlink()
    window.home_tab.recent_actions[0].trigger()
    assert scenario.prompts == [gone]
    assert recent.list_recent() == ()


def test_window_without_history_service_still_works(qtbot: QtBot, tmp_path: Path) -> None:
    window = MainWindow(validate_pdf=lambda path: PdfInfo(1, False, False, True))
    qtbot.addWidget(window)
    assert window.open_pdf(make_pdf(tmp_path, "a.pdf"))
    assert not window.open_recent(tmp_path / "a.pdf")


def test_dialog_chosen_file_is_opened_without_asking_the_picker_again(
    qtbot: QtBot, tmp_path: Path
) -> None:
    old = make_pdf(tmp_path / "viejo", "informe.pdf")
    new = make_pdf(tmp_path / "nuevo", "informe.pdf")
    scenario = Scenario(MissingRecentOutcome(MissingChoice.LOCATE, new))
    window, recent, _ = make(qtbot, scenario=scenario)
    window.open_pdf(old)
    window.set_document_open(None)
    old.unlink()
    assert window.open_recent(old)
    assert scenario.picker_folders == []  # el diálogo ya trajo el archivo elegido
    assert recent.list_recent() == (new,)


class _FakeDialog:
    """Sustituye al diálogo real para comprobar el selector que recibe de la ventana."""

    instances: list[_FakeDialog] = []

    def __init__(self, missing: Path, search: object, parent: object = None, *, locate: object = None):
        self.locate = locate
        self.locate_answer: Path | None = None
        self.outcome = MissingRecentOutcome(MissingChoice.CANCEL)
        _FakeDialog.instances.append(self)

    def exec(self) -> int:
        assert callable(self.locate)
        self.locate_answer = self.locate()  # «Ubicar manualmente…» sin cerrar el diálogo
        return 0

    def deleteLater(self) -> None:
        pass


def test_default_dialog_receives_a_picker_that_starts_in_the_nearest_folder(
    qtbot: QtBot, tmp_path: Path, monkeypatch: object
) -> None:
    import pytest

    assert isinstance(monkeypatch, pytest.MonkeyPatch)
    monkeypatch.setattr("ui.main_window.MissingRecentDialog", _FakeDialog)
    _FakeDialog.instances = []
    scenario = Scenario(picked=None)  # la persona cancela el explorador
    files: FileStorePort = DiskStats()  # type: ignore[assignment]
    recent = RecentFiles(MemoryPort(), files)
    window = MainWindow(
        validate_pdf=lambda path: PdfInfo(3, False, False, True),
        show_message=lambda text: None,
        recent_files=recent,
        pick_pdf_from=scenario.pick_from,
    )
    qtbot.addWidget(window)
    gone = make_pdf(tmp_path / "carpeta", "x.pdf")
    window.open_pdf(gone)
    window.set_document_open(None)
    gone.unlink()
    (tmp_path / "carpeta").rmdir()
    assert not window.open_recent(gone)
    dialog = _FakeDialog.instances[0]
    assert scenario.picker_folders == [tmp_path]
    assert dialog.locate_answer is None  # cancelar el explorador no cierra ni cambia nada
    assert recent.list_recent() == (gone,)
    assert missing_recent_dialog.MissingChoice.CANCEL is dialog.outcome.choice
