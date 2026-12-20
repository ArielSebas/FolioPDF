"""Consultas de impresoras con ``winspool.drv``: lectura del ``DEVMODEW`` y doble cara sin bloqueos."""
from __future__ import annotations

import ctypes
from typing import Any

import pytest

from ui.printing import win_printers
from ui.printing.win_printers import (
    DM_PAPERLENGTH,
    DM_PAPERSIZE,
    DM_PAPERWIDTH,
    DMPAPER_A3,
    DMPAPER_A4,
    DMPAPER_A5,
    DMPAPER_LEGAL,
    DMPAPER_LETTER,
    DevModeW,
    PrinterNotice,
)

RPC_E_CHANGED_MODE = 0x80010106
NO_ANSWER = 0xFFFFFFFF


def make_devmode(
    *, fields: int, width: int = 0, length: int = 0, paper: int = 0, size: int | None = None
) -> DevModeW:
    devmode = DevModeW()
    devmode.dmSize = ctypes.sizeof(DevModeW) if size is None else size
    devmode.dmFields = fields
    devmode.dmPaperWidth = width
    devmode.dmPaperLength = length
    devmode.dmPaperSize = paper
    return devmode


def sheet_of(devmode: DevModeW) -> tuple[float, float] | None:
    return win_printers.sheet_from_devmode(ctypes.addressof(devmode))


# -- DEVMODEW ------------------------------------------------------------------------------------


def test_width_and_length_in_tenths_of_mm_become_portrait_points() -> None:
    devmode = make_devmode(fields=DM_PAPERWIDTH | DM_PAPERLENGTH, width=2100, length=2970)
    sheet = sheet_of(devmode)
    assert sheet is not None
    assert sheet == pytest.approx((210.0 / 25.4 * 72.0, 297.0 / 25.4 * 72.0))
    swapped = make_devmode(fields=DM_PAPERWIDTH | DM_PAPERLENGTH, width=2970, length=2100)
    assert sheet_of(swapped) == pytest.approx(sheet)  # siempre (min, max)


@pytest.mark.parametrize(
    ("paper", "expected"),
    [
        (DMPAPER_LETTER, (612.0, 792.0)),
        (DMPAPER_LEGAL, (612.0, 1008.0)),
        (DMPAPER_A3, (841.89, 1190.55)),
        (DMPAPER_A4, (595.28, 841.89)),
        (DMPAPER_A5, (419.53, 595.28)),
    ],
)
def test_standard_paper_sizes_are_the_fallback(paper: int, expected: tuple[float, float]) -> None:
    sheet = sheet_of(make_devmode(fields=DM_PAPERSIZE, paper=paper))
    assert sheet == pytest.approx(expected, abs=0.01)


def test_invalid_width_or_length_falls_back_to_the_standard_paper() -> None:
    devmode = make_devmode(fields=DM_PAPERWIDTH | DM_PAPERLENGTH | DM_PAPERSIZE, width=0, length=2970, paper=DMPAPER_A4)
    assert sheet_of(devmode) == pytest.approx((595.28, 841.89), abs=0.01)
    negative = make_devmode(fields=DM_PAPERWIDTH | DM_PAPERLENGTH, width=-5, length=2970)
    assert sheet_of(negative) is None


def test_unknown_or_unflagged_paper_gives_no_sheet() -> None:
    assert sheet_of(make_devmode(fields=DM_PAPERSIZE, paper=118)) is None  # tamaño no tabulado
    assert sheet_of(make_devmode(fields=0, paper=DMPAPER_A4, width=2100, length=2970)) is None


def test_null_pointer_and_short_dm_size_give_no_sheet() -> None:
    assert win_printers.sheet_from_devmode(None) is None
    assert win_printers.sheet_from_devmode(0) is None
    short = make_devmode(fields=DM_PAPERWIDTH | DM_PAPERLENGTH, width=2100, length=2970, size=60)
    assert sheet_of(short) is None
    # dmSize cubre el tamaño de papel pero no el ancho/alto: se usa el respaldo.
    partial_size = DevModeW.dmPaperLength.offset + DevModeW.dmPaperLength.size
    partial = make_devmode(
        fields=DM_PAPERWIDTH | DM_PAPERLENGTH | DM_PAPERSIZE,
        width=2100,
        length=2970,
        paper=DMPAPER_LETTER,
        size=partial_size,
    )
    assert sheet_of(partial) == pytest.approx((612.0, 792.0))


# -- COM y DeviceCapabilitiesW ---------------------------------------------------------------------


class FakeOle32:
    def __init__(self, result: int) -> None:
        self.result = result
        self.uninitialized = 0
        self.init_args: tuple[object, ...] = ()

    def CoInitializeEx(self, *args: object) -> int:  # noqa: N802
        self.init_args = args
        return self.result

    def CoUninitialize(self) -> None:  # noqa: N802
        self.uninitialized += 1


class FakeWinspool:
    def __init__(self, answer: int | Exception) -> None:
        self.answer = answer
        self.calls: list[tuple[object, ...]] = []

    def DeviceCapabilitiesW(self, *args: object) -> int:  # noqa: N802
        self.calls.append(args)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


@pytest.fixture
def fakes(monkeypatch: pytest.MonkeyPatch) -> Any:
    def install(com_result: int, answer: int | Exception) -> tuple[FakeOle32, FakeWinspool]:
        ole32, winspool = FakeOle32(com_result), FakeWinspool(answer)
        monkeypatch.setattr(win_printers, "is_supported", lambda: True)
        monkeypatch.setattr(win_printers, "_ole32", lambda: ole32)
        monkeypatch.setattr(win_printers, "_winspool", lambda: winspool)
        return ole32, winspool

    return install


@pytest.mark.parametrize("com_result", [0, 1], ids=["S_OK", "S_FALSE"])
def test_com_is_released_when_it_was_initialized(fakes: Any, com_result: int) -> None:
    ole32, winspool = fakes(com_result, 2)
    assert win_printers.supports_duplex("Impresora", "USB001") is True
    assert ole32.init_args == (None, 0)  # COINIT_MULTITHREADED
    assert ole32.uninitialized == 1
    assert winspool.calls == [("Impresora", "USB001", win_printers.DC_DUPLEX, None, None)]


def test_com_is_not_released_when_the_thread_already_uses_another_mode(fakes: Any) -> None:
    ole32, winspool = fakes(RPC_E_CHANGED_MODE, 1)
    assert win_printers.supports_duplex("Impresora", "USB001") is True
    assert ole32.uninitialized == 0
    assert len(winspool.calls) == 1  # igual se consulta


def test_com_is_released_even_if_the_query_raises(fakes: Any) -> None:
    ole32, _ = fakes(0, OSError("falla"))
    assert win_printers.supports_duplex("Impresora", "USB001") is None
    assert ole32.uninitialized == 1


@pytest.mark.parametrize(
    ("answer", "expected"),
    [(1, True), (2, True), (0, False), (NO_ANSWER, None), (-1, None)],
)
def test_device_capabilities_result_is_interpreted(fakes: Any, answer: int, expected: bool | None) -> None:
    fakes(0, answer)
    assert win_printers.supports_duplex("Impresora", "USB001") is expected


def test_exceptions_are_not_propagated_and_the_log_has_no_printer_name(
    fakes: Any, caplog: pytest.LogCaptureFixture
) -> None:
    fakes(0, RuntimeError("Epson Secreta falló"))
    with caplog.at_level("WARNING", logger="foliopdf.ui.print"):
        assert win_printers.supports_duplex("Epson Secreta", "USB001") is None
    assert "RuntimeError" in caplog.text
    assert "Epson Secreta" not in caplog.text and "USB001" not in caplog.text


def test_the_first_of_several_ports_is_used(fakes: Any) -> None:
    _, winspool = fakes(0, 1)
    win_printers.supports_duplex("Impresora", "USB001, USB002")
    assert winspool.calls[0][1] == "USB001"


# -- estado de la impresora ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("attributes", "status", "expected"),
    [
        (win_printers.PRINTER_ATTRIBUTE_WORK_OFFLINE, 0, PrinterNotice.OFFLINE),
        (0, win_printers.PRINTER_STATUS_OFFLINE, PrinterNotice.OFFLINE),
        (0, win_printers.PRINTER_STATUS_NOT_AVAILABLE, PrinterNotice.OFFLINE),
        (0, win_printers.PRINTER_STATUS_PAUSED, PrinterNotice.PAUSED),
        (0, win_printers.PRINTER_STATUS_ERROR, PrinterNotice.ATTENTION),
        (0, win_printers.PRINTER_STATUS_PAPER_JAM, PrinterNotice.ATTENTION),
        (0, win_printers.PRINTER_STATUS_PAPER_OUT, PrinterNotice.ATTENTION),
        (0, win_printers.PRINTER_STATUS_NO_TONER, PrinterNotice.ATTENTION),
        (0, win_printers.PRINTER_STATUS_USER_INTERVENTION, PrinterNotice.ATTENTION),
        (0, win_printers.PRINTER_STATUS_OUT_OF_MEMORY, PrinterNotice.ATTENTION),
        (0, win_printers.PRINTER_STATUS_DOOR_OPEN, PrinterNotice.ATTENTION),
    ],
)
def test_each_explicit_problem_flag_gives_its_notice(
    attributes: int, status: int, expected: PrinterNotice
) -> None:
    assert win_printers.classify_printer_status(attributes, status) is expected


def test_the_flag_values_match_the_windows_headers() -> None:
    assert win_printers.PRINTER_ATTRIBUTE_WORK_OFFLINE == 0x400
    assert win_printers.PRINTER_STATUS_PAUSED == 0x1
    assert win_printers.PRINTER_STATUS_ERROR == 0x2
    assert win_printers.PRINTER_STATUS_PAPER_JAM == 0x8
    assert win_printers.PRINTER_STATUS_PAPER_OUT == 0x10
    assert win_printers.PRINTER_STATUS_OFFLINE == 0x80
    assert win_printers.PRINTER_STATUS_NOT_AVAILABLE == 0x1000
    assert win_printers.PRINTER_STATUS_NO_TONER == 0x40000
    assert win_printers.PRINTER_STATUS_USER_INTERVENTION == 0x100000
    assert win_printers.PRINTER_STATUS_OUT_OF_MEMORY == 0x200000
    assert win_printers.PRINTER_STATUS_DOOR_OPEN == 0x400000


def test_status_priority_is_offline_then_attention_then_paused() -> None:
    paused = win_printers.PRINTER_STATUS_PAUSED
    jam = win_printers.PRINTER_STATUS_PAPER_JAM
    offline = win_printers.PRINTER_STATUS_OFFLINE
    assert win_printers.classify_printer_status(0, paused | jam) is PrinterNotice.ATTENTION
    assert win_printers.classify_printer_status(0, paused | offline) is PrinterNotice.OFFLINE
    assert win_printers.classify_printer_status(0, jam | offline) is PrinterNotice.OFFLINE
    assert win_printers.classify_printer_status(0, paused | jam | offline) is PrinterNotice.OFFLINE
    assert (
        win_printers.classify_printer_status(win_printers.PRINTER_ATTRIBUTE_WORK_OFFLINE, paused | jam)
        is PrinterNotice.OFFLINE
    )


@pytest.mark.parametrize(
    "status",
    [
        0,
        0x4,  # PENDING_DELETION
        0x20,  # MANUAL_FEED
        0x100,  # IO_ACTIVE
        0x200,  # BUSY
        0x400,  # PRINTING
        0x200 | 0x400,
        0x800,  # OUTPUT_BIN_FULL
        0x2000,  # WAITING
        0x4000,  # PROCESSING
    ],
)
def test_normal_or_unrelated_states_give_no_notice(status: int) -> None:
    assert win_printers.classify_printer_status(0, status) is None


@pytest.mark.skipif(not win_printers.is_supported(), reason="Solo Windows")
def test_the_real_windows_api_answers_without_failing() -> None:
    records = win_printers.list_printers()
    assert all(record.name for record in records)
    default = win_printers.default_printer_name()
    assert default is None or isinstance(default, str)
    for record in records:
        assert record.sheet_pt is None or 0 < record.sheet_pt[0] <= record.sheet_pt[1]
