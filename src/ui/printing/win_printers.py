"""Consultas de impresoras en Windows con ``winspool.drv`` sin retener el GIL de Python.

``QPrinterInfo.supportedDuplexModes()`` de PySide6 mantiene el GIL mientras espera al
controlador (varios segundos con algunas impresoras de inyección), lo que congela la interfaz
aunque se llame desde un ``QThreadPool``. Las llamadas de ``ctypes`` sí liberan el GIL, así que
aquí se consulta directamente la API de Windows. Ninguna función crea un ``QPrinter``.

- ``list_printers`` lee nombre, puerto y hoja predeterminada del ``DEVMODEW`` en caché de
  ``EnumPrintersW`` (nivel 2), sin despertar ningún controlador.
- ``supports_duplex`` usa ``DeviceCapabilitiesW`` (puede tardar: va en un hilo de trabajo).

Fuera de Windows no hace nada. Los registros no incluyen nombres de impresora ni puertos.
"""
from __future__ import annotations

import ctypes
import logging
import sys
from ctypes import wintypes
from dataclasses import dataclass
from enum import Enum
from functools import lru_cache

_LOGGER = logging.getLogger("foliopdf.ui.print")

PRINTER_ENUM_LOCAL = 0x2
PRINTER_ENUM_CONNECTIONS = 0x4
_LEVEL_2 = 2
DC_DUPLEX = 7
_COINIT_MULTITHREADED = 0
_S_OK = 0
_S_FALSE = 1
_DWORD_MAX = 0xFFFFFFFF
_ERROR_INSUFFICIENT_BUFFER = 122

DM_PAPERSIZE = 0x2
DM_PAPERLENGTH = 0x4
DM_PAPERWIDTH = 0x8
DMPAPER_LETTER = 1
DMPAPER_LEGAL = 5
DMPAPER_A3 = 8
DMPAPER_A4 = 9
DMPAPER_A5 = 11

_PT_PER_INCH = 72.0
_MM_PER_INCH = 25.4


def _mm_to_pt(millimetres: float) -> float:
    return millimetres / _MM_PER_INCH * _PT_PER_INCH


_STANDARD_SHEETS_PT: dict[int, tuple[float, float]] = {
    DMPAPER_LETTER: (8.5 * _PT_PER_INCH, 11.0 * _PT_PER_INCH),
    DMPAPER_LEGAL: (8.5 * _PT_PER_INCH, 14.0 * _PT_PER_INCH),
    DMPAPER_A3: (_mm_to_pt(297.0), _mm_to_pt(420.0)),
    DMPAPER_A4: (_mm_to_pt(210.0), _mm_to_pt(297.0)),
    DMPAPER_A5: (_mm_to_pt(148.0), _mm_to_pt(210.0)),
}


PRINTER_ATTRIBUTE_WORK_OFFLINE = 0x00000400
PRINTER_STATUS_PAUSED = 0x00000001
PRINTER_STATUS_ERROR = 0x00000002
PRINTER_STATUS_PAPER_JAM = 0x00000008
PRINTER_STATUS_PAPER_OUT = 0x00000010
PRINTER_STATUS_OFFLINE = 0x00000080
PRINTER_STATUS_NOT_AVAILABLE = 0x00001000
PRINTER_STATUS_NO_TONER = 0x00040000
PRINTER_STATUS_USER_INTERVENTION = 0x00100000
PRINTER_STATUS_OUT_OF_MEMORY = 0x00200000
PRINTER_STATUS_DOOR_OPEN = 0x00400000

_OFFLINE_STATUS = PRINTER_STATUS_OFFLINE | PRINTER_STATUS_NOT_AVAILABLE
_ATTENTION_STATUS = (
    PRINTER_STATUS_ERROR
    | PRINTER_STATUS_PAPER_JAM
    | PRINTER_STATUS_PAPER_OUT
    | PRINTER_STATUS_NO_TONER
    | PRINTER_STATUS_USER_INTERVENTION
    | PRINTER_STATUS_OUT_OF_MEMORY
    | PRINTER_STATUS_DOOR_OPEN
)


class PrinterNotice(Enum):
    """Problema que Windows declara explícitamente para una impresora."""

    OFFLINE = "offline"
    PAUSED = "paused"
    ATTENTION = "attention"


def classify_printer_status(attributes: int, status: int) -> PrinterNotice | None:
    """Aviso que corresponde a ``Attributes`` y ``Status`` de ``PRINTER_INFO_2``.

    Solo se avisa de lo que Windows reporta de forma explícita. Un estado normal (``0``,
    ocupada, imprimiendo…) no genera aviso. Prioridad: sin conexión, requiere atención, en pausa."""
    if attributes & PRINTER_ATTRIBUTE_WORK_OFFLINE or status & _OFFLINE_STATUS:
        return PrinterNotice.OFFLINE
    if status & _ATTENTION_STATUS:
        return PrinterNotice.ATTENTION
    if status & PRINTER_STATUS_PAUSED:
        return PrinterNotice.PAUSED
    return None


@dataclass(frozen=True)
class WinPrinterRecord:
    name: str
    port: str
    sheet_pt: tuple[float, float] | None  # (ancho, alto) en vertical; ``None`` si no se informa
    notice: PrinterNotice | None = None  # estado declarado por Windows; ``None`` si es normal


class DevModeW(ctypes.Structure):
    """``DEVMODEW`` hasta ``dmPrintQuality`` (la parte de impresora de la unión)."""

    _fields_ = [
        ("dmDeviceName", wintypes.WCHAR * 32),
        ("dmSpecVersion", wintypes.WORD),
        ("dmDriverVersion", wintypes.WORD),
        ("dmSize", wintypes.WORD),
        ("dmDriverExtra", wintypes.WORD),
        ("dmFields", wintypes.DWORD),
        ("dmOrientation", ctypes.c_short),
        ("dmPaperSize", ctypes.c_short),
        ("dmPaperLength", ctypes.c_short),
        ("dmPaperWidth", ctypes.c_short),
        ("dmScale", ctypes.c_short),
        ("dmCopies", ctypes.c_short),
        ("dmDefaultSource", ctypes.c_short),
        ("dmPrintQuality", ctypes.c_short),
    ]


class PrinterInfo2W(ctypes.Structure):
    """``PRINTER_INFO_2W``."""

    _fields_ = [
        ("pServerName", wintypes.LPWSTR),
        ("pPrinterName", wintypes.LPWSTR),
        ("pShareName", wintypes.LPWSTR),
        ("pPortName", wintypes.LPWSTR),
        ("pDriverName", wintypes.LPWSTR),
        ("pComment", wintypes.LPWSTR),
        ("pLocation", wintypes.LPWSTR),
        ("pDevMode", ctypes.c_void_p),
        ("pSepFile", wintypes.LPWSTR),
        ("pPrintProcessor", wintypes.LPWSTR),
        ("pDatatype", wintypes.LPWSTR),
        ("pParameters", wintypes.LPWSTR),
        ("pSecurityDescriptor", ctypes.c_void_p),
        ("Attributes", wintypes.DWORD),
        ("Priority", wintypes.DWORD),
        ("DefaultPriority", wintypes.DWORD),
        ("StartTime", wintypes.DWORD),
        ("UntilTime", wintypes.DWORD),
        ("Status", wintypes.DWORD),
        ("cJobs", wintypes.DWORD),
        ("AveragePPM", wintypes.DWORD),
    ]


def is_supported() -> bool:
    return sys.platform == "win32"


@lru_cache(maxsize=1)
def _winspool() -> ctypes.WinDLL:
    lib = ctypes.WinDLL("winspool.drv", use_last_error=True)
    lib.EnumPrintersW.argtypes = [
        wintypes.DWORD,
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
    ]
    lib.EnumPrintersW.restype = wintypes.BOOL
    lib.GetDefaultPrinterW.argtypes = [wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    lib.GetDefaultPrinterW.restype = wintypes.BOOL
    lib.DeviceCapabilitiesW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.WORD,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    lib.DeviceCapabilitiesW.restype = wintypes.DWORD
    return lib


@lru_cache(maxsize=1)
def _ole32() -> ctypes.WinDLL:
    # ``WinDLL`` y no ``OleDLL``: ``RPC_E_CHANGED_MODE`` es un resultado esperado, no una excepción.
    lib = ctypes.WinDLL("ole32.dll")
    lib.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    lib.CoInitializeEx.restype = ctypes.c_long
    lib.CoUninitialize.argtypes = []
    lib.CoUninitialize.restype = None
    return lib


# -- hoja predeterminada desde el DEVMODEW en caché ------------------------------------------------

_DM_SIZE_OFFSET = int(DevModeW.dmSize.offset)
_DM_FIELDS_END = int(DevModeW.dmFields.offset) + int(DevModeW.dmFields.size)
_DM_PAPERSIZE_END = int(DevModeW.dmPaperSize.offset) + int(DevModeW.dmPaperSize.size)
_DM_PAPERWIDTH_END = int(DevModeW.dmPaperWidth.offset) + int(DevModeW.dmPaperWidth.size)


def _portrait(width: float, height: float) -> tuple[float, float] | None:
    if width <= 0 or height <= 0:
        return None
    return (min(width, height), max(width, height))


def sheet_from_devmode(address: int | None) -> tuple[float, float] | None:
    """Hoja ``(ancho, alto)`` en puntos y en vertical, leída del ``DEVMODEW`` en ``address``.

    ``None`` si el puntero es nulo, ``dmSize`` no cubre los campos necesarios o no hay datos
    válidos. Solo se leen bytes que ``dmSize`` declara dentro de la estructura."""
    if not address:
        return None
    dm_size = int(wintypes.WORD.from_address(address + _DM_SIZE_OFFSET).value)
    if dm_size < _DM_FIELDS_END:
        return None
    devmode = DevModeW.from_address(address)
    fields = int(devmode.dmFields)
    if (
        fields & DM_PAPERWIDTH
        and fields & DM_PAPERLENGTH
        and dm_size >= _DM_PAPERWIDTH_END
        and devmode.dmPaperWidth > 0
        and devmode.dmPaperLength > 0
    ):
        width_pt = devmode.dmPaperWidth / 10.0 * _PT_PER_INCH / _MM_PER_INCH
        height_pt = devmode.dmPaperLength / 10.0 * _PT_PER_INCH / _MM_PER_INCH
        return _portrait(width_pt, height_pt)
    if fields & DM_PAPERSIZE and dm_size >= _DM_PAPERSIZE_END:
        standard = _STANDARD_SHEETS_PT.get(int(devmode.dmPaperSize))
        if standard is not None:
            return _portrait(*standard)
    return None


# -- impresoras -----------------------------------------------------------------------------------


def list_printers() -> list[WinPrinterRecord]:
    """Impresoras locales y conectadas con su puerto y hoja (vacío si no es Windows o falla)."""
    if not is_supported():
        return []
    try:
        lib = _winspool()
        flags = wintypes.DWORD(PRINTER_ENUM_LOCAL | PRINTER_ENUM_CONNECTIONS)
        needed = wintypes.DWORD(0)
        returned = wintypes.DWORD(0)
        lib.EnumPrintersW(
            flags, None, _LEVEL_2, None, 0, ctypes.byref(needed), ctypes.byref(returned)
        )
        if needed.value == 0:
            return []
        buffer = ctypes.create_string_buffer(needed.value)
        ok = lib.EnumPrintersW(
            flags,
            None,
            _LEVEL_2,
            ctypes.cast(buffer, ctypes.c_void_p),
            needed.value,
            ctypes.byref(needed),
            ctypes.byref(returned),
        )
        if not ok:
            return []
        records: list[WinPrinterRecord] = []
        size = ctypes.sizeof(PrinterInfo2W)
        for index in range(returned.value):
            info = PrinterInfo2W.from_buffer_copy(buffer, index * size)
            if not info.pPrinterName:
                continue
            records.append(
                WinPrinterRecord(
                    info.pPrinterName,
                    info.pPortName or "",
                    sheet_from_devmode(info.pDevMode),
                    classify_printer_status(int(info.Attributes), int(info.Status)),
                )
            )
        return records
    except Exception as error:
        _LOGGER.warning("No se pudo listar las impresoras de Windows (%s)", type(error).__name__)
        return []


def default_printer_name() -> str | None:
    """Nombre de la impresora predeterminada, o ``None`` si no hay o no se pudo leer."""
    if not is_supported():
        return None
    try:
        lib = _winspool()
        size = wintypes.DWORD(0)
        lib.GetDefaultPrinterW(None, ctypes.byref(size))
        if size.value == 0:
            return None
        buffer = ctypes.create_unicode_buffer(size.value)
        if not lib.GetDefaultPrinterW(buffer, ctypes.byref(size)):
            return None
        return buffer.value or None
    except Exception as error:
        _LOGGER.warning("No se pudo leer la impresora predeterminada (%s)", type(error).__name__)
        return None


def supports_duplex(name: str, port: str) -> bool | None:
    """``True``/``False`` según ``DeviceCapabilitiesW(DC_DUPLEX)``; ``None`` si no se pudo saber.

    Bloquea mientras responde el controlador, pero libera el GIL. Debe llamarse fuera del hilo
    de la interfaz."""
    if not is_supported():
        return None
    initialized = False
    ole32 = None
    try:
        ole32 = _ole32()
        result = int(ole32.CoInitializeEx(None, _COINIT_MULTITHREADED)) & _DWORD_MAX
        initialized = result in (_S_OK, _S_FALSE)  # otro resultado (p. ej. cambio de modo): no se desinicializa
        first_port = port.split(",")[0].strip()  # una impresora puede listar varios puertos
        value = int(_winspool().DeviceCapabilitiesW(name, first_port or None, DC_DUPLEX, None, None))
        value &= _DWORD_MAX
        if value == _DWORD_MAX:
            return None
        return value > 0
    except Exception as error:
        _LOGGER.warning("No se pudo consultar la doble cara (%s)", type(error).__name__)
        return None
    finally:
        if initialized and ole32 is not None:
            try:
                ole32.CoUninitialize()
            except Exception as error:
                _LOGGER.warning("No se pudo cerrar COM (%s)", type(error).__name__)
