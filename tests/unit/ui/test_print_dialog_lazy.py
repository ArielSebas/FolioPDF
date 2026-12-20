"""Diálogo «Imprimir» sin bloqueos: ``QPrinter`` perezoso y consultas del sistema en segundo plano.

Un controlador de red lento o apagado puede tardar decenas de segundos en crear su ``QPrinter`` o en
contestar una consulta. El diálogo debe abrirse al instante, no crear nunca el ``QPrinter`` de una
impresora que se descarta y no tocar widgets con respuestas tardías.
"""
from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, QThread
from PySide6.QtPrintSupport import QPrinter
from PySide6.QtWidgets import QApplication, QDialog, QWidget
from pytestqt.qtbot import QtBot

from domain.printing import PrintDuplex
from ui import strings_es
from ui.printing import win_printers
from ui.printing.win_printers import PrinterNotice, WinPrinterRecord
from ui.printing.print_dialog import (
    PrintDialog,
    SystemPrinterCatalog,
    _PrinterList,
    _PrinterMetadata,
)

from tests.support.printers import pdf_printer

from .test_print_dialog import FakeCatalog, make_dialog

LETTER = (612.0, 792.0)
A4 = (595.0, 842.0)
ALL_DUPLEX = (PrintDuplex.NONE, PrintDuplex.LONG_EDGE, PrintDuplex.SHORT_EDGE)
GATE_TIMEOUT_S = 10.0


class LazyCatalog:
    """Catálogo con consultas ligeras, compuertas para simular respuestas lentas y registro de
    cada ``create`` (con su hilo)."""

    def __init__(
        self,
        names: list[str],
        default: str | None = None,
        *,
        async_queries: bool = False,
        duplex: dict[str, tuple[PrintDuplex, ...]] | None = None,
        sheets: dict[str, tuple[float, float] | None] | None = None,
        names_error: Exception | None = None,
    ) -> None:
        self._names = names
        self._default = default
        self.async_queries = async_queries
        self.duplex = duplex or {}
        self.sheets = sheets or {}
        self.names_error = names_error
        self.create_error: Exception | None = None
        self.names_gate = threading.Event()
        self.names_gate.set()
        self.names_started = threading.Event()
        self.duplex_gates: dict[str, threading.Event] = {}
        self.finished: set[str] = set()
        self.query_threads: dict[str, bool] = {}  # consulta -> ¿corrió en el hilo principal?
        self.created: list[str] = []
        self.created_on_main: list[bool] = []

    def release_all(self) -> None:
        self.names_gate.set()
        for gate in self.duplex_gates.values():
            gate.set()

    @staticmethod
    def _on_main_thread() -> bool:
        return QThread.currentThread() is QApplication.instance().thread()

    def names(self) -> list[str]:
        self.query_threads["names"] = self._on_main_thread()
        self.names_started.set()
        self.names_gate.wait(GATE_TIMEOUT_S)
        if self.names_error is not None:
            self.finished.add("names")
            raise self.names_error
        self.finished.add("names")
        return list(self._names)

    def default_name(self) -> str | None:
        return self._default

    def supported_duplex(self, name: str) -> tuple[PrintDuplex, ...]:
        self.query_threads[f"duplex:{name}"] = self._on_main_thread()
        gate = self.duplex_gates.get(name)
        if gate is not None:
            gate.wait(GATE_TIMEOUT_S)
        self.finished.add(f"duplex:{name}")
        return self.duplex.get(name, ALL_DUPLEX)

    def default_sheet(self, name: str) -> tuple[float, float] | None:
        self.query_threads[f"sheet:{name}"] = self._on_main_thread()
        return self.sheets.get(name)

    def create(self, name: str) -> QPrinter:
        self.created.append(name)
        self.created_on_main.append(self._on_main_thread())
        if self.create_error is not None:
            raise self.create_error
        return pdf_printer()


@pytest.fixture
def lazy() -> Iterator[Callable[..., LazyCatalog]]:
    made: list[LazyCatalog] = []

    def build(*args: object, **kwargs: object) -> LazyCatalog:
        catalog = LazyCatalog(*args, **kwargs)  # type: ignore[arg-type]
        made.append(catalog)
        return catalog

    yield build
    for catalog in made:  # ningún trabajador queda bloqueado al terminar la prueba
        catalog.release_all()


def open_dialog(
    qtbot: QtBot, tmp_path: Path, catalog: LazyCatalog, options: object = None
) -> PrintDialog:
    dialog, _ = make_dialog(qtbot, tmp_path, printers=catalog, options=options)  # type: ignore[arg-type]
    return dialog


def wait_loaded(qtbot: QtBot, dialog: PrintDialog) -> None:
    qtbot.waitUntil(lambda: dialog.loading_label.isHidden(), timeout=5000)


def sheet_width(dialog: PrintDialog) -> int:
    sheet = dialog.preview.sheet
    assert sheet is not None
    return round(sheet.width)


# -- apertura inmediata -------------------------------------------------------------------------


def test_the_dialog_opens_at_once_with_a_loading_state_while_the_printers_load(
    qtbot: QtBot, tmp_path: Path, lazy: Callable[..., LazyCatalog]
) -> None:
    catalog = lazy(["Lenta", "PDF"], "Lenta", async_queries=True)
    catalog.names_gate.clear()  # el sistema tarda en listar las impresoras
    started = time.monotonic()
    dialog = open_dialog(qtbot, tmp_path, catalog)
    assert time.monotonic() - started < GATE_TIMEOUT_S / 2  # no esperó al sistema
    assert catalog.names_started.wait(3)  # la consulta corre, pero fuera de este hilo
    assert catalog.query_threads["names"] is False

    assert dialog.loading_label.text() == strings_es.Print.LOADING_PRINTERS == "Cargando impresoras…"
    assert not dialog.loading_label.isHidden() and dialog.no_printers_label.isHidden()
    assert not dialog.printer_combo.isEnabled() and dialog.printer_combo.count() == 0
    assert not dialog.more_button.isEnabled() and not dialog.print_button.isEnabled()
    assert dialog.cancel_button.isEnabled()
    # La vista previa no espera: muestra la página sobre una hoja estándar.
    assert dialog.preview.image is not None and dialog.preview.message == ""
    assert sheet_width(dialog) in (595, 612)
    assert catalog.created == []


def test_the_dialog_can_be_cancelled_while_it_is_still_loading(
    qtbot: QtBot, tmp_path: Path, lazy: Callable[..., LazyCatalog]
) -> None:
    catalog = lazy(["Lenta"], "Lenta", async_queries=True)
    catalog.names_gate.clear()
    dialog = open_dialog(qtbot, tmp_path, catalog)
    dialog.cancel_button.click()
    assert dialog.result() == QDialog.DialogCode.Rejected
    assert catalog.created == []


def test_when_the_list_arrives_the_controls_are_enabled_and_the_default_is_selected(
    qtbot: QtBot, tmp_path: Path, lazy: Callable[..., LazyCatalog]
) -> None:
    catalog = lazy(["Lenta", "PDF"], "PDF", async_queries=True, sheets={"PDF": A4})
    catalog.names_gate.clear()
    dialog = open_dialog(qtbot, tmp_path, catalog)
    assert catalog.names_started.wait(3)
    catalog.names_gate.set()
    qtbot.waitUntil(lambda: dialog.printer_combo.isEnabled(), timeout=5000)
    assert dialog.loading_label.isHidden() and dialog.no_printers_label.isHidden()
    assert [dialog.printer_combo.itemText(i) for i in range(dialog.printer_combo.count())] == ["Lenta", "PDF"]
    assert dialog.printer_combo.currentText() == "PDF"
    assert dialog.more_button.isEnabled() and dialog.print_button.isEnabled()
    qtbot.waitUntil(lambda: dialog._light_sheet_pt == A4, timeout=5000)
    assert sheet_width(dialog) == 595
    assert catalog.created == []


def test_the_duplex_combo_waits_for_the_printer_answer_without_losing_the_choice(
    qtbot: QtBot, tmp_path: Path, lazy: Callable[..., LazyCatalog]
) -> None:
    catalog = lazy(
        ["Lenta"], "Lenta", async_queries=True, duplex={"Lenta": (PrintDuplex.NONE, PrintDuplex.LONG_EDGE)}
    )
    catalog.duplex_gates["Lenta"] = threading.Event()
    dialog = open_dialog(qtbot, tmp_path, catalog)
    wait_loaded(qtbot, dialog)
    assert not dialog.duplex_combo.isEnabled() and dialog.duplex_hint.isHidden()  # esperando
    assert dialog.print_button.isEnabled()  # imprimir no depende de la doble cara
    catalog.duplex_gates["Lenta"].set()
    qtbot.waitUntil(lambda: dialog.duplex_combo.isEnabled(), timeout=5000)
    assert [dialog.duplex_combo.itemData(i) for i in range(dialog.duplex_combo.count())] == [
        PrintDuplex.NONE,
        PrintDuplex.LONG_EDGE,
    ]
    assert dialog.duplex_hint.isHidden()


# -- QPrinter perezoso ---------------------------------------------------------------------------


@pytest.mark.parametrize("asynchronous", [False, True], ids=["sincrono", "asincrono"])
def test_no_qprinter_is_created_when_opening_or_switching_printers(
    qtbot: QtBot, tmp_path: Path, lazy: Callable[..., LazyCatalog], asynchronous: bool
) -> None:
    catalog = lazy(
        ["Lenta", "PDF", "Otra"],
        "Lenta",
        async_queries=asynchronous,
        sheets={"Lenta": LETTER, "PDF": A4, "Otra": LETTER},
    )
    dialog = open_dialog(qtbot, tmp_path, catalog)
    wait_loaded(qtbot, dialog)
    for index in (1, 2, 0, 1, 2):
        dialog.printer_combo.setCurrentIndex(index)
    qtbot.wait(100)
    assert catalog.created == []
    assert dialog.printer_combo.currentText() == "Otra"
    assert dialog.print_button.isEnabled() and dialog.more_button.isEnabled()


def test_create_is_called_when_opening_system_options_only_for_the_active_printer(
    qtbot: QtBot, tmp_path: Path, lazy: Callable[..., LazyCatalog]
) -> None:
    catalog = lazy(["Lenta", "PDF"], "Lenta", sheets={"Lenta": LETTER, "PDF": A4})
    received: list[QPrinter] = []

    def options(printer: QPrinter, parent: QWidget) -> bool:
        received.append(printer)
        return False

    dialog = open_dialog(qtbot, tmp_path, catalog, options)
    dialog.printer_combo.setCurrentIndex(1)  # la persona descarta la impresora lenta
    assert catalog.created == []
    dialog.more_button.click()
    assert catalog.created == ["PDF"] and catalog.created_on_main == [True]
    assert received == [dialog._printer] and received[0] is not None
    dialog.more_button.click()  # ya existe: no se vuelve a crear
    assert catalog.created == ["PDF"]
    assert "Lenta" not in catalog.created


def test_create_is_called_when_building_the_request_only_for_the_active_printer(
    qtbot: QtBot, tmp_path: Path, lazy: Callable[..., LazyCatalog]
) -> None:
    catalog = lazy(["Lenta", "PDF"], "Lenta", sheets={"Lenta": LETTER, "PDF": A4})
    dialog = open_dialog(qtbot, tmp_path, catalog)
    dialog.printer_combo.setCurrentIndex(1)
    assert catalog.created == []
    request = dialog.request()
    assert request is not None and request.printer is dialog._printer
    assert catalog.created == ["PDF"] and catalog.created_on_main == [True]
    assert dialog.request() is not None  # se reutiliza el mismo QPrinter
    assert catalog.created == ["PDF"]


def test_pressing_print_creates_the_printer_on_the_ui_thread_before_closing(
    qtbot: QtBot, tmp_path: Path, lazy: Callable[..., LazyCatalog]
) -> None:
    catalog = lazy(["Lenta", "PDF"], "Lenta", sheets={"Lenta": LETTER, "PDF": A4})
    dialog = open_dialog(qtbot, tmp_path, catalog)
    dialog.printer_combo.setCurrentIndex(1)
    dialog.print_button.click()
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert catalog.created == ["PDF"] and catalog.created_on_main == [True]
    request = dialog.request()  # lo que hace run_print_dialog tras cerrar
    assert request is not None and request.printer is dialog._printer


def test_the_printer_property_creates_it_on_first_use_and_reuses_it(
    qtbot: QtBot, tmp_path: Path, lazy: Callable[..., LazyCatalog]
) -> None:
    catalog = lazy(["Lenta"], "Lenta", sheets={"Lenta": LETTER})
    dialog = open_dialog(qtbot, tmp_path, catalog)
    assert catalog.created == []
    first = dialog.printer
    assert first is not None and dialog.printer is first
    assert catalog.created == ["Lenta"]


def test_changing_the_selection_drops_the_printer_that_was_already_created(
    qtbot: QtBot, tmp_path: Path, lazy: Callable[..., LazyCatalog]
) -> None:
    catalog = lazy(["Lenta", "PDF"], "Lenta", sheets={"Lenta": LETTER, "PDF": A4})
    dialog = open_dialog(qtbot, tmp_path, catalog)
    assert dialog.printer is not None
    dialog.printer_combo.setCurrentIndex(1)
    assert dialog._printer is None  # el de «Lenta» ya no corresponde
    request = dialog.request()
    assert request is not None
    assert catalog.created == ["Lenta", "PDF"]


def test_the_sheet_comes_from_the_light_query_without_creating_the_printer(
    qtbot: QtBot, tmp_path: Path, lazy: Callable[..., LazyCatalog]
) -> None:
    catalog = lazy(["A4", "Carta"], "A4", sheets={"A4": A4, "Carta": LETTER})
    dialog = open_dialog(qtbot, tmp_path, catalog)
    assert sheet_width(dialog) == 595
    dialog.printer_combo.setCurrentIndex(1)
    sheet = dialog.preview.sheet
    assert sheet is not None and (round(sheet.width), round(sheet.height)) == (612, 792)
    dialog.orientation_combo.setCurrentIndex(2)  # horizontal forzada: la hoja gira
    sheet = dialog.preview.sheet
    assert sheet is not None and (round(sheet.width), round(sheet.height)) == (792, 612)
    assert 0 < sheet.printable.width() < sheet.width and 0 < sheet.printable.height() < sheet.height
    assert catalog.created == []


def test_the_async_sheet_replaces_the_standard_one_when_it_arrives(
    qtbot: QtBot, tmp_path: Path, lazy: Callable[..., LazyCatalog]
) -> None:
    catalog = lazy(["A4", "Carta"], "Carta", async_queries=True, sheets={"A4": A4, "Carta": LETTER})
    dialog = open_dialog(qtbot, tmp_path, catalog)
    wait_loaded(qtbot, dialog)
    qtbot.waitUntil(lambda: sheet_width(dialog) == 612 and dialog._light_sheet_pt == LETTER, timeout=5000)
    dialog.printer_combo.setCurrentIndex(0)
    qtbot.waitUntil(lambda: sheet_width(dialog) == 595 and dialog._light_sheet_pt == A4, timeout=5000)
    assert catalog.created == []
    assert catalog.query_threads["sheet:A4"] is False and catalog.query_threads["duplex:A4"] is False


@pytest.mark.parametrize("size", [None, (0.0, 0.0), (float("nan"), 842.0)], ids=["sin-dato", "cero", "nan"])
def test_without_a_usable_size_the_preview_uses_a_standard_sheet(
    qtbot: QtBot, tmp_path: Path, lazy: Callable[..., LazyCatalog], size: tuple[float, float] | None
) -> None:
    catalog = lazy(["Rara"], "Rara", sheets={"Rara": size})
    dialog = open_dialog(qtbot, tmp_path, catalog)
    assert sheet_width(dialog) in (595, 612)
    assert dialog.preview.image is not None
    assert catalog.created == []


def test_a_catalog_without_the_light_query_still_gets_its_paper_from_create(
    qtbot: QtBot, tmp_path: Path
) -> None:
    catalog = FakeCatalog(["Impresora A4", "Impresora Carta"], "Impresora A4")  # sin default_sheet
    dialog, _ = make_dialog(qtbot, tmp_path, printers=catalog)
    assert sheet_width(dialog) == 595 and catalog.created == ["Impresora A4"]
    dialog.printer_combo.setCurrentIndex(1)
    assert sheet_width(dialog) == 612 and catalog.created == ["Impresora A4", "Impresora Carta"]


# -- cambios rápidos y respuestas tardías --------------------------------------------------------------


def test_a_late_answer_for_the_previous_printer_is_discarded(
    qtbot: QtBot, tmp_path: Path, lazy: Callable[..., LazyCatalog]
) -> None:
    catalog = lazy(
        ["Lenta", "PDF"],
        "Lenta",
        async_queries=True,
        duplex={"Lenta": (PrintDuplex.NONE, PrintDuplex.LONG_EDGE), "PDF": (PrintDuplex.NONE,)},
        sheets={"Lenta": LETTER, "PDF": A4},
    )
    catalog.duplex_gates["Lenta"] = threading.Event()  # «Lenta» tarda en contestar
    dialog = open_dialog(qtbot, tmp_path, catalog)
    wait_loaded(qtbot, dialog)
    first_generation = dialog._printer_generation
    dialog.printer_combo.setCurrentIndex(1)  # la persona elige «PDF»
    assert dialog._printer_generation == first_generation + 1
    qtbot.waitUntil(lambda: dialog._light_sheet_pt == A4, timeout=5000)
    assert not dialog.duplex_hint.isHidden() and not dialog.duplex_combo.isEnabled()  # «PDF»: una cara

    catalog.duplex_gates["Lenta"].set()  # ahora responde «Lenta», con datos distintos
    qtbot.waitUntil(lambda: "duplex:Lenta" in catalog.finished, timeout=5000)
    qtbot.wait(150)  # deja entregar la señal en cola
    assert dialog._light_sheet_pt == A4 and sheet_width(dialog) == 595
    assert not dialog.duplex_hint.isHidden() and not dialog.duplex_combo.isEnabled()
    assert dialog.duplex_combo.count() == 1
    assert catalog.created == []


def test_stale_generations_and_other_owners_are_ignored(
    qtbot: QtBot, tmp_path: Path, lazy: Callable[..., LazyCatalog]
) -> None:
    catalog = lazy(["A", "B"], "A", async_queries=True, sheets={"A": A4, "B": A4})
    dialog = open_dialog(qtbot, tmp_path, catalog)
    wait_loaded(qtbot, dialog)
    dialog.printer_combo.setCurrentIndex(1)
    qtbot.waitUntil(lambda: dialog._light_sheet_pt == A4, timeout=5000)
    stale = _PrinterMetadata((PrintDuplex.NONE,), LETTER)
    generation = dialog._printer_generation
    dialog._on_query_finished(dialog._owner_id, "metadata", generation - 1, stale)  # generación vieja
    dialog._on_query_finished(dialog._owner_id + 1, "metadata", generation, stale)  # otro diálogo
    assert dialog._light_sheet_pt == A4 and dialog.duplex_combo.count() == 3
    current = _PrinterList(("Otra",), "Otra")
    dialog._on_query_finished(dialog._owner_id, "names", dialog._load_generation - 1, current)
    assert [dialog.printer_combo.itemText(i) for i in range(dialog.printer_combo.count())] == ["A", "B"]
    dialog._on_query_finished(dialog._owner_id, "metadata", generation, stale)  # la vigente sí aplica
    assert dialog._light_sheet_pt == LETTER and not dialog.duplex_hint.isHidden()


def test_a_second_list_load_discards_the_first_answer(
    qtbot: QtBot, tmp_path: Path, lazy: Callable[..., LazyCatalog]
) -> None:
    catalog = lazy(["A"], "A", async_queries=True)
    dialog = open_dialog(qtbot, tmp_path, catalog)
    wait_loaded(qtbot, dialog)
    loaded = dialog._load_generation
    dialog._begin_loading_printers()  # recarga: la respuesta anterior ya no vale
    assert dialog._load_generation == loaded + 1 and not dialog.loading_label.isHidden()
    dialog._on_query_finished(dialog._owner_id, "names", loaded, _PrinterList(("Vieja",), "Vieja"))
    assert not dialog.loading_label.isHidden() and dialog.printer_combo.count() == 1
    qtbot.waitUntil(lambda: dialog.loading_label.isHidden(), timeout=5000)
    assert dialog.printer_combo.currentText() == "A"


# -- cierre anticipado --------------------------------------------------------------------------------------


def test_closing_while_the_list_is_loading_is_safe(
    qtbot: QtBot, tmp_path: Path, lazy: Callable[..., LazyCatalog]
) -> None:
    catalog = lazy(["Lenta"], "Lenta", async_queries=True)
    catalog.names_gate.clear()
    dialog = open_dialog(qtbot, tmp_path, catalog)
    assert catalog.names_started.wait(3)
    with qtbot.capture_exceptions() as exceptions:
        dialog.reject()
        assert dialog._closed
        dialog.deleteLater()
        catalog.names_gate.set()  # el trabajador termina con el diálogo ya destruido
        qtbot.waitUntil(lambda: "names" in catalog.finished, timeout=5000)
        qtbot.wait(150)
    assert exceptions == []
    assert catalog.created == []


def test_closing_while_a_printer_query_is_running_is_safe(
    qtbot: QtBot, tmp_path: Path, lazy: Callable[..., LazyCatalog]
) -> None:
    catalog = lazy(["Lenta"], "Lenta", async_queries=True, sheets={"Lenta": LETTER})
    catalog.duplex_gates["Lenta"] = threading.Event()
    dialog = open_dialog(qtbot, tmp_path, catalog)
    wait_loaded(qtbot, dialog)
    with qtbot.capture_exceptions() as exceptions:
        dialog.close()
        assert dialog._closed
        catalog.duplex_gates["Lenta"].set()
        qtbot.waitUntil(lambda: "duplex:Lenta" in catalog.finished, timeout=5000)
        qtbot.wait(150)
    assert exceptions == []
    assert dialog._light_sheet_pt is None  # la respuesta tardía no se aplicó
    assert catalog.created == []


def test_each_dialog_only_receives_its_own_answers(
    qtbot: QtBot, tmp_path: Path, lazy: Callable[..., LazyCatalog]
) -> None:
    slow = lazy(["Lenta"], "Lenta", async_queries=True)
    slow.names_gate.clear()
    (tmp_path / "uno").mkdir()
    (tmp_path / "dos").mkdir()
    first = open_dialog(qtbot, tmp_path / "uno", slow)
    fast = lazy(["PDF"], "PDF", async_queries=True)
    second = open_dialog(qtbot, tmp_path / "dos", fast)
    qtbot.waitUntil(lambda: second.printer_combo.isEnabled(), timeout=5000)
    assert second.printer_combo.currentText() == "PDF"
    assert not first.loading_label.isHidden() and first.printer_combo.count() == 0
    slow.names_gate.set()
    qtbot.waitUntil(lambda: first.printer_combo.isEnabled(), timeout=5000)
    assert first.printer_combo.currentText() == "Lenta" and second.printer_combo.currentText() == "PDF"


# -- sin impresoras o con error ---------------------------------------------------------------------------------


@pytest.mark.parametrize("asynchronous", [False, True], ids=["sincrono", "asincrono"])
@pytest.mark.parametrize("failure", ["vacio", "error"])
def test_no_printers_or_a_listing_error_shows_the_notice_and_blocks_printing(
    qtbot: QtBot,
    tmp_path: Path,
    lazy: Callable[..., LazyCatalog],
    asynchronous: bool,
    failure: str,
) -> None:
    error = RuntimeError("el sistema no responde") if failure == "error" else None
    catalog = lazy(["Fantasma"], None, async_queries=asynchronous, names_error=error)
    if failure == "vacio":
        catalog._names = []
    dialog = open_dialog(qtbot, tmp_path, catalog)
    wait_loaded(qtbot, dialog)
    assert not dialog.no_printers_label.isHidden()
    assert dialog.no_printers_label.text() == strings_es.Print.NO_PRINTERS
    assert dialog.loading_label.isHidden()
    assert dialog.printer_combo.count() == 0 and not dialog.printer_combo.isEnabled()
    assert not dialog.print_button.isEnabled() and not dialog.more_button.isEnabled()
    assert dialog.request() is None and dialog.printer is None
    qtbot.wait(50)
    assert dialog.preview.message == strings_es.Print.PREVIEW_NO_PRINTER
    assert not dialog.duplex_combo.isEnabled() and dialog.duplex_hint.isHidden()
    assert catalog.created == []


# -- si el controlador falla al crear la impresora ---------------------------------------------------------------


def test_a_printer_that_cannot_be_prepared_keeps_the_dialog_open_and_explains_it(
    qtbot: QtBot, tmp_path: Path, lazy: Callable[..., LazyCatalog]
) -> None:
    catalog = lazy(["Rota", "PDF"], "Rota", sheets={"Rota": LETTER, "PDF": A4})
    catalog.create_error = RuntimeError("controlador dañado")
    dialog = open_dialog(qtbot, tmp_path, catalog)
    dialog.print_button.click()
    assert dialog.result() != QDialog.DialogCode.Accepted  # sigue abierto
    assert catalog.created == ["Rota"]
    assert not dialog.print_button.isEnabled()
    assert not dialog.no_printers_label.isHidden()
    assert dialog.no_printers_label.text() == strings_es.Print.PRINTER_UNAVAILABLE
    assert dialog.request() is None and catalog.created == ["Rota"]  # no insiste

    catalog.create_error = None
    dialog.printer_combo.setCurrentIndex(1)  # otra impresora
    assert dialog.no_printers_label.isHidden() and dialog.print_button.isEnabled()
    assert dialog.request() is not None
    assert catalog.created == ["Rota", "PDF"]


# -- catálogo del sistema ----------------------------------------------------------------------------------------------


def test_windows_catalog_uses_winspool_data_and_caches_the_duplex_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    queries: list[tuple[str, str]] = []

    def fake_duplex(name: str, port: str) -> bool | None:
        queries.append((name, port))
        return {"Epson": True, "PDF": False, "Rara": None}[name]

    monkeypatch.setattr(win_printers, "is_supported", lambda: True)
    monkeypatch.setattr(
        win_printers,
        "list_printers",
        lambda: [
            WinPrinterRecord("Epson", "USB001", A4),
            WinPrinterRecord("PDF", "PORTPROMPT:", None),
            WinPrinterRecord("Rara", "LPT1:", LETTER),
        ],
    )
    monkeypatch.setattr(win_printers, "default_printer_name", lambda: "PDF")
    monkeypatch.setattr(win_printers, "supports_duplex", fake_duplex)
    catalog = SystemPrinterCatalog()
    assert catalog.names() == ["Epson", "PDF", "Rara"] and catalog.default_name() == "PDF"
    assert catalog.default_sheet("Epson") == A4 and catalog.default_sheet("PDF") is None
    assert queries == []  # la hoja no consulta al controlador

    for name in ("Epson", "PDF", "Epson", "PDF", "Epson"):  # A -> B -> A ...
        expected = ALL_DUPLEX if name == "Epson" else (PrintDuplex.NONE,)
        assert catalog.supported_duplex(name) == expected
    assert queries == [("Epson", "USB001"), ("PDF", "PORTPROMPT:")]  # una consulta por impresora

    assert catalog.supported_duplex("Rara") == (PrintDuplex.NONE,)  # indeterminado: seguro
    assert catalog.supported_duplex("Rara") == (PrintDuplex.NONE,)
    assert queries.count(("Rara", "LPT1:")) == 2  # lo indeterminado no se guarda en la caché


def test_windows_catalog_reports_the_status_read_when_listing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(win_printers, "is_supported", lambda: True)
    monkeypatch.setattr(
        win_printers,
        "list_printers",
        lambda: [
            WinPrinterRecord("Apagada", "USB001", A4, PrinterNotice.OFFLINE),
            WinPrinterRecord("Normal", "USB002", A4),
        ],
    )
    catalog = SystemPrinterCatalog()
    assert catalog.printer_status("Apagada") is None  # aún no se listó
    catalog.names()
    assert catalog.printer_status("Apagada") is PrinterNotice.OFFLINE
    assert catalog.printer_status("Normal") is None and catalog.printer_status("Otra") is None
    monkeypatch.setattr(win_printers, "is_supported", lambda: False)
    assert catalog.printer_status("Apagada") is None


# -- aviso de estado de la impresora ---------------------------------------------------------------------------


class StatusCatalog(LazyCatalog):
    """Catálogo que además informa el estado declarado por Windows de cada impresora."""

    def __init__(
        self, *args: object, statuses: dict[str, PrinterNotice | None], **kwargs: object
    ) -> None:
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]
        self.statuses = statuses
        self.status_error: Exception | None = None

    def printer_status(self, name: str) -> PrinterNotice | None:
        if self.status_error is not None:
            raise self.status_error
        return self.statuses.get(name)


STATUS_TEXTS = {
    PrinterNotice.OFFLINE: strings_es.Print.STATUS_OFFLINE,
    PrinterNotice.PAUSED: strings_es.Print.STATUS_PAUSED,
    PrinterNotice.ATTENTION: strings_es.Print.STATUS_ATTENTION,
}


@pytest.mark.parametrize("asynchronous", [False, True], ids=["sincrono", "asincrono"])
@pytest.mark.parametrize("notice", list(PrinterNotice))
def test_the_status_notice_shows_for_the_selected_printer_and_hides_for_a_normal_one(
    qtbot: QtBot, tmp_path: Path, notice: PrinterNotice, asynchronous: bool
) -> None:
    catalog = StatusCatalog(
        ["Normal", "Con aviso"], "Con aviso", async_queries=asynchronous,
        statuses={"Con aviso": notice, "Normal": None},
    )
    dialog = open_dialog(qtbot, tmp_path, catalog)
    wait_loaded(qtbot, dialog)
    label = dialog.printer_status_label
    assert not label.isHidden() and label.text() == STATUS_TEXTS[notice]
    assert label.objectName() == "hintText" and label.wordWrap()
    # Solo informa: nada se deshabilita.
    assert dialog.print_button.isEnabled() and dialog.more_button.isEnabled()
    assert dialog.printer_combo.isEnabled()

    dialog.printer_combo.setCurrentIndex(0)  # impresora normal
    assert label.isHidden() and label.text() == ""
    assert dialog.print_button.isEnabled() and dialog.more_button.isEnabled()
    dialog.printer_combo.setCurrentIndex(1)  # y de vuelta
    assert not label.isHidden() and label.text() == STATUS_TEXTS[notice]


def test_the_status_notice_is_hidden_while_the_printers_are_loading(
    qtbot: QtBot, tmp_path: Path
) -> None:
    catalog = StatusCatalog(["Uno"], "Uno", async_queries=True, statuses={"Uno": PrinterNotice.PAUSED})
    dialog = open_dialog(qtbot, tmp_path, catalog)
    wait_loaded(qtbot, dialog)
    assert not dialog.printer_status_label.isHidden()
    catalog.names_gate.clear()
    dialog._begin_loading_printers()
    assert dialog.printer_status_label.isHidden()
    catalog.names_gate.set()
    qtbot.waitUntil(lambda: not dialog.printer_status_label.isHidden(), timeout=5000)


def test_the_status_notice_is_hidden_without_printers_or_when_the_printer_fails(
    qtbot: QtBot, tmp_path: Path
) -> None:
    empty = StatusCatalog([], None, statuses={})
    dialog = open_dialog(qtbot, tmp_path, empty)
    assert dialog.printer_status_label.isHidden()

    broken = StatusCatalog(
        ["Rota"], "Rota", sheets={"Rota": LETTER}, statuses={"Rota": PrinterNotice.OFFLINE}
    )
    broken.create_error = RuntimeError("controlador dañado")
    (tmp_path / "dos").mkdir()
    dialog = open_dialog(qtbot, tmp_path / "dos", broken)
    assert not dialog.printer_status_label.isHidden()
    dialog.print_button.click()  # ``create`` falla
    assert dialog.printer_status_label.isHidden()
    assert not dialog.no_printers_label.isHidden()


def test_a_catalog_without_status_or_with_a_failing_status_keeps_the_dialog_working(
    qtbot: QtBot, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    (tmp_path / "uno").mkdir()
    (tmp_path / "dos").mkdir()
    plain = LazyCatalog(["Impresora"], "Impresora", sheets={"Impresora": A4})  # sin printer_status
    dialog = open_dialog(qtbot, tmp_path / "uno", plain)
    assert dialog.printer_status_label.isHidden()
    assert dialog.print_button.isEnabled() and dialog.more_button.isEnabled()

    failing = StatusCatalog(["Secreta"], "Secreta", sheets={"Secreta": A4}, statuses={})
    failing.status_error = RuntimeError("Secreta falló")
    with caplog.at_level("WARNING", logger="foliopdf.ui.print"):
        dialog = open_dialog(qtbot, tmp_path / "dos", failing)
    assert dialog.printer_status_label.isHidden()
    assert dialog.print_button.isEnabled() and dialog.more_button.isEnabled()
    assert "RuntimeError" in caplog.text and "Secreta" not in caplog.text


# -- aviso de estado en vivo -----------------------------------------------------------------------------------


class LiveStatusCatalog(StatusCatalog):
    """Catálogo asíncrono cuyo estado cambia mientras el diálogo sigue abierto."""

    def __init__(self, *args: object, **kwargs: object) -> None:
        kwargs.setdefault("async_queries", True)
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]
        self.refresh_started = 0
        self.refresh_finished = 0
        self.refresh_gate = threading.Event()
        self.refresh_gate.set()
        self.duplex_queries = 0
        self.refresh_on_main: list[bool] = []

    def supported_duplex(self, name: str) -> tuple[PrintDuplex, ...]:
        self.duplex_queries += 1
        return super().supported_duplex(name)

    def refresh_statuses(self) -> None:
        self.refresh_started += 1
        self.refresh_on_main.append(self._on_main_thread())
        self.refresh_gate.wait(GATE_TIMEOUT_S)
        self.refresh_finished += 1

    def release_all(self) -> None:
        super().release_all()
        self.refresh_gate.set()


def open_live(
    qtbot: QtBot, tmp_path: Path, catalog: LiveStatusCatalog
) -> PrintDialog:
    dialog = open_dialog(qtbot, tmp_path, catalog)
    wait_loaded(qtbot, dialog)
    qtbot.waitUntil(lambda: dialog._light_sheet_pt is not None, timeout=5000)
    return dialog


def wait_refreshed(qtbot: QtBot, dialog: PrintDialog) -> None:
    qtbot.waitUntil(lambda: not dialog._status_refresh_in_flight, timeout=5000)


def test_the_status_notice_appears_and_disappears_live_while_the_dialog_stays_open(
    qtbot: QtBot, tmp_path: Path
) -> None:
    catalog = LiveStatusCatalog(["Epson"], "Epson", sheets={"Epson": A4}, statuses={})
    dialog = open_live(qtbot, tmp_path, catalog)
    try:
        label = dialog.printer_status_label
        assert label.isHidden() and dialog._status_timer.isActive()
        assert dialog._status_timer.interval() == 2500

        catalog.statuses["Epson"] = PrinterNotice.OFFLINE  # la persona apaga la impresora
        dialog._status_timer.timeout.emit()
        qtbot.waitUntil(lambda: not label.isHidden(), timeout=5000)
        assert label.text() == strings_es.Print.STATUS_OFFLINE
        wait_refreshed(qtbot, dialog)

        catalog.statuses["Epson"] = PrinterNotice.PAUSED
        dialog._status_timer.timeout.emit()
        qtbot.waitUntil(lambda: label.text() == strings_es.Print.STATUS_PAUSED, timeout=5000)
        wait_refreshed(qtbot, dialog)

        catalog.statuses["Epson"] = None  # la enciende de nuevo
        dialog._status_timer.timeout.emit()
        qtbot.waitUntil(lambda: label.isHidden(), timeout=5000)
        assert catalog.refresh_on_main == [False, False, False]  # siempre fuera del hilo de la UI
        assert dialog.result() == QDialog.DialogCode.Rejected  # sigue abierto y sin resolver
    finally:
        catalog.release_all()
        dialog.close_resources()


def test_activating_the_window_refreshes_the_status_at_once(
    qtbot: QtBot, tmp_path: Path
) -> None:
    catalog = LiveStatusCatalog(["Epson"], "Epson", sheets={"Epson": A4}, statuses={})
    dialog = open_live(qtbot, tmp_path, catalog)
    try:
        before = catalog.refresh_started
        catalog.statuses["Epson"] = PrinterNotice.ATTENTION
        QApplication.sendEvent(dialog, QEvent(QEvent.Type.WindowActivate))
        qtbot.waitUntil(lambda: not dialog.printer_status_label.isHidden(), timeout=5000)
        assert catalog.refresh_started == before + 1
        assert dialog.printer_status_label.text() == strings_es.Print.STATUS_ATTENTION
        wait_refreshed(qtbot, dialog)
        QApplication.sendEvent(dialog, QEvent(QEvent.Type.WindowDeactivate))  # otros eventos no
        qtbot.wait(50)
        assert catalog.refresh_started == before + 1
    finally:
        catalog.release_all()
        dialog.close_resources()


def test_status_refreshes_do_not_overlap(qtbot: QtBot, tmp_path: Path) -> None:
    catalog = LiveStatusCatalog(["Epson"], "Epson", sheets={"Epson": A4}, statuses={})
    dialog = open_live(qtbot, tmp_path, catalog)
    try:
        before = catalog.refresh_started
        catalog.refresh_gate.clear()  # la lectura tarda
        dialog._schedule_status_refresh()
        qtbot.waitUntil(lambda: catalog.refresh_started == before + 1, timeout=5000)
        assert dialog._status_refresh_in_flight
        for _ in range(3):  # temporizador y activación mientras hay una en curso
            dialog._status_timer.timeout.emit()
            QApplication.sendEvent(dialog, QEvent(QEvent.Type.WindowActivate))
        qtbot.wait(100)
        assert catalog.refresh_started == before + 1

        catalog.refresh_gate.set()
        wait_refreshed(qtbot, dialog)
        dialog._schedule_status_refresh()  # terminada la anterior, ya se puede otra
        qtbot.waitUntil(lambda: catalog.refresh_started == before + 2, timeout=5000)
        wait_refreshed(qtbot, dialog)
    finally:
        catalog.release_all()
        dialog.close_resources()


def test_a_status_refresh_only_touches_the_notice(qtbot: QtBot, tmp_path: Path) -> None:
    catalog = LiveStatusCatalog(
        ["Epson", "PDF"], "PDF", sheets={"Epson": LETTER, "PDF": A4}, statuses={}
    )
    dialog = open_live(qtbot, tmp_path, catalog)
    try:
        queries = catalog.duplex_queries
        generation = dialog._printer_generation
        items = [dialog.printer_combo.itemText(i) for i in range(dialog.printer_combo.count())]
        sheet = dialog._light_sheet_pt
        catalog.statuses["PDF"] = PrinterNotice.PAUSED
        dialog._schedule_status_refresh()
        qtbot.waitUntil(lambda: not dialog.printer_status_label.isHidden(), timeout=5000)
        wait_refreshed(qtbot, dialog)
        qtbot.wait(50)
        assert catalog.duplex_queries == queries  # sin consultar la doble cara de nuevo
        assert dialog._printer_generation == generation
        assert dialog.printer_combo.currentText() == "PDF"
        assert [dialog.printer_combo.itemText(i) for i in range(dialog.printer_combo.count())] == items
        assert dialog._light_sheet_pt == sheet
        assert dialog.print_button.isEnabled() and dialog.more_button.isEnabled()
        assert catalog.created == []  # ni se crea un QPrinter
    finally:
        catalog.release_all()
        dialog.close_resources()


def test_no_live_refresh_when_it_does_not_apply(qtbot: QtBot, tmp_path: Path) -> None:
    sync = LiveStatusCatalog(["A"], "A", async_queries=False, sheets={"A": A4}, statuses={})
    dialog = open_dialog(qtbot, tmp_path, sync)
    assert not dialog._status_timer.isActive()
    dialog._schedule_status_refresh()
    qtbot.wait(50)
    assert sync.refresh_started == 0 and not dialog._status_refresh_in_flight

    (tmp_path / "dos").mkdir()
    no_refresh = StatusCatalog(["A"], "A", async_queries=True, sheets={"A": A4}, statuses={})
    second = open_dialog(qtbot, tmp_path / "dos", no_refresh)
    wait_loaded(qtbot, second)
    assert not second._status_timer.isActive()
    second._schedule_status_refresh()
    assert not second._status_refresh_in_flight
    no_refresh.release_all()


def test_nothing_is_refreshed_while_loading_or_without_a_selected_printer(
    qtbot: QtBot, tmp_path: Path
) -> None:
    catalog = LiveStatusCatalog(["Epson"], "Epson", sheets={"Epson": A4}, statuses={})
    catalog.names_gate.clear()
    dialog = open_dialog(qtbot, tmp_path, catalog)
    try:
        assert catalog.names_started.wait(3)
        dialog._schedule_status_refresh()  # todavía cargando la lista
        assert catalog.refresh_started == 0 and not dialog._status_refresh_in_flight
    finally:
        catalog.release_all()
        dialog.close_resources()


def test_closing_stops_the_timer_and_a_late_status_answer_is_ignored(
    qtbot: QtBot, tmp_path: Path
) -> None:
    catalog = LiveStatusCatalog(["Epson"], "Epson", sheets={"Epson": A4}, statuses={})
    dialog = open_live(qtbot, tmp_path, catalog)
    before = catalog.refresh_started
    catalog.refresh_gate.clear()
    catalog.statuses["Epson"] = PrinterNotice.OFFLINE
    dialog._schedule_status_refresh()
    qtbot.waitUntil(lambda: catalog.refresh_started == before + 1, timeout=5000)
    with qtbot.capture_exceptions() as exceptions:
        dialog.close_resources()
        assert not dialog._status_timer.isActive()
        catalog.refresh_gate.set()  # la lectura termina con el diálogo ya cerrado
        qtbot.waitUntil(lambda: catalog.refresh_finished == before + 1, timeout=5000)
        qtbot.wait(150)
        dialog._schedule_status_refresh()  # cerrado: no lanza nada
        QApplication.sendEvent(dialog, QEvent(QEvent.Type.WindowActivate))
        qtbot.wait(50)
    assert exceptions == []
    assert catalog.refresh_started == before + 1
    assert dialog.printer_status_label.isHidden()  # la respuesta tardía no se aplicó


def test_the_system_catalog_refreshes_statuses_without_touching_the_duplex_cache(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    state = {"notice": None}
    calls = {"duplex": 0, "fail": False}

    def listing() -> list[WinPrinterRecord]:
        if calls["fail"]:
            raise OSError("Epson Secreta")
        return [WinPrinterRecord("Epson Secreta", "USB001", A4, state["notice"])]  # type: ignore[arg-type]

    def duplex(name: str, port: str) -> bool | None:
        calls["duplex"] += 1
        return True

    monkeypatch.setattr(win_printers, "is_supported", lambda: True)
    monkeypatch.setattr(win_printers, "list_printers", listing)
    monkeypatch.setattr(win_printers, "supports_duplex", duplex)
    catalog = SystemPrinterCatalog()
    catalog.names()
    assert catalog.supported_duplex("Epson Secreta") == ALL_DUPLEX and calls["duplex"] == 1

    state["notice"] = PrinterNotice.PAUSED  # type: ignore[assignment]
    catalog.refresh_statuses()
    assert catalog.printer_status("Epson Secreta") is PrinterNotice.PAUSED
    assert catalog.default_sheet("Epson Secreta") == A4
    assert catalog.supported_duplex("Epson Secreta") == ALL_DUPLEX and calls["duplex"] == 1  # caché

    calls["fail"] = True  # un fallo puntual no rompe nada ni borra lo conocido
    with caplog.at_level("WARNING", logger="foliopdf.ui.print"):
        catalog.refresh_statuses()
    assert catalog.printer_status("Epson Secreta") is PrinterNotice.PAUSED
    assert "OSError" in caplog.text and "Secreta" not in caplog.text

    monkeypatch.setattr(win_printers, "is_supported", lambda: False)
    catalog.refresh_statuses()  # fuera de Windows no hace nada


def test_the_system_catalog_is_asynchronous_and_answers_without_creating_a_printer(qapp: object) -> None:
    catalog = SystemPrinterCatalog()
    assert catalog.async_queries is True
    size = catalog.default_sheet("impresora que no existe")
    assert size is None or (0 < size[0] <= size[1])
    assert PrintDuplex.NONE in catalog.supported_duplex("impresora que no existe")
