"""Cancelación real de un trabajo en la cola de impresión de Windows.

``QPrinter.abort()`` no hace nada en el motor de impresión de Windows de Qt (devuelve ``False``)
y ``QPainter.end()`` cierra el documento con ``EndDoc``: sin más, cancelar a media impresión
termina enviando las páginas ya pintadas (por ejemplo, un PDF parcial en «Microsoft Print to
PDF»). Por eso, al cancelar se elimina el trabajo del spooler *antes* de ``painter.end()``.

Se identifica el trabajo propio comparando la lista de trabajos antes de empezar y después:
solo se borra un trabajo nuevo, de la misma impresora, del mismo usuario y con el nombre del
documento. Nunca se tocan trabajos de otros programas. Fuera de Windows no hace nada.
Los registros no incluyen nombres de impresora ni de documento.
"""
from __future__ import annotations

import ctypes
import logging
import os
import sys
from ctypes import wintypes
from dataclasses import dataclass

_LOGGER = logging.getLogger("foliopdf.ui.print")

_JOB_CONTROL_DELETE = 5
_JOB_STATUS_DELETING = 0x4
_JOB_STATUS_DELETED = 0x100
_ALL_JOBS = 0xFFFFFFFF
_LEVEL_1 = 1
_ERROR_INSUFFICIENT_BUFFER = 122


@dataclass(frozen=True)
class SpoolJob:
    job_id: int
    document: str
    user: str
    status: int


class _SystemTime(ctypes.Structure):
    _fields_ = [(name, wintypes.WORD) for name in (
        "year", "month", "day_of_week", "day", "hour", "minute", "second", "milliseconds"
    )]


class _JobInfo1(ctypes.Structure):
    _fields_ = [
        ("job_id", wintypes.DWORD),
        ("printer_name", wintypes.LPWSTR),
        ("machine_name", wintypes.LPWSTR),
        ("user_name", wintypes.LPWSTR),
        ("document", wintypes.LPWSTR),
        ("datatype", wintypes.LPWSTR),
        ("status_text", wintypes.LPWSTR),
        ("status", wintypes.DWORD),
        ("priority", wintypes.DWORD),
        ("position", wintypes.DWORD),
        ("total_pages", wintypes.DWORD),
        ("pages_printed", wintypes.DWORD),
        ("submitted", _SystemTime),
    ]


def is_supported() -> bool:
    return sys.platform == "win32"


def _winspool() -> ctypes.WinDLL:
    return ctypes.WinDLL("winspool.drv", use_last_error=True)


def list_jobs(printer_name: str) -> list[SpoolJob]:
    """Trabajos de la cola de ``printer_name`` (vacío si no es Windows o no se pudo leer)."""
    if not is_supported() or not printer_name:
        return []
    try:
        lib = _winspool()
        handle = wintypes.HANDLE()
        if not lib.OpenPrinterW(printer_name, ctypes.byref(handle), None):
            return []
        try:
            return _enum_jobs(lib, handle)
        finally:
            lib.ClosePrinter(handle)
    except Exception as error:  # ctypes/winspool: nunca debe romper la impresión
        _LOGGER.warning("No se pudo leer la cola de impresión (%s)", type(error).__name__)
        return []


def _enum_jobs(lib: ctypes.WinDLL, handle: wintypes.HANDLE) -> list[SpoolJob]:
    needed = wintypes.DWORD(0)
    returned = wintypes.DWORD(0)
    lib.EnumJobsW(handle, 0, _ALL_JOBS, _LEVEL_1, None, 0, ctypes.byref(needed), ctypes.byref(returned))
    if needed.value == 0:
        return []
    buffer = ctypes.create_string_buffer(needed.value)
    ok = lib.EnumJobsW(
        handle, 0, _ALL_JOBS, _LEVEL_1, buffer, needed.value, ctypes.byref(needed), ctypes.byref(returned)
    )
    if not ok:
        return []
    jobs: list[SpoolJob] = []
    size = ctypes.sizeof(_JobInfo1)
    for index in range(returned.value):
        info = _JobInfo1.from_buffer_copy(buffer, index * size)
        jobs.append(
            SpoolJob(int(info.job_id), info.document or "", info.user_name or "", int(info.status))
        )
    return jobs


def snapshot_job_ids(printer_name: str) -> frozenset[int]:
    """Identificadores de los trabajos que ya existen, para distinguir luego el propio."""
    return frozenset(job.job_id for job in list_jobs(printer_name))


def own_jobs(
    printer_name: str, document: str, before: frozenset[int], user: str | None = None
) -> list[SpoolJob]:
    """Trabajos nuevos (no están en ``before``) con el nombre del documento y del mismo usuario."""
    me = (user if user is not None else os.environ.get("USERNAME", "")).lower()
    return [
        job
        for job in list_jobs(printer_name)
        if job.job_id not in before
        and job.document == document
        and (not me or not job.user or job.user.lower() == me)
        and not job.status & (_JOB_STATUS_DELETING | _JOB_STATUS_DELETED)
    ]


def delete_own_jobs(printer_name: str, document: str, before: frozenset[int]) -> int:
    """Elimina del spooler los trabajos propios nuevos. Devuelve cuántos se eliminaron."""
    if not is_supported() or not printer_name:
        return 0
    jobs = own_jobs(printer_name, document, before)
    if not jobs:
        return 0
    deleted = 0
    try:
        lib = _winspool()
        handle = wintypes.HANDLE()
        if not lib.OpenPrinterW(printer_name, ctypes.byref(handle), None):
            return 0
        try:
            for job in jobs:
                if lib.SetJobW(handle, job.job_id, 0, None, _JOB_CONTROL_DELETE):
                    deleted += 1
        finally:
            lib.ClosePrinter(handle)
    except Exception as error:
        _LOGGER.warning("No se pudo cancelar el trabajo en la cola (%s)", type(error).__name__)
    return deleted
