"""Impresoras para las pruebas de impresión sin pagar el arranque del driver predeterminado.

Construir un ``QPrinter`` sin indicar impresora inicializa el driver de la predeterminada del
sistema. Con algunos drivers (p. ej. una EPSON de red) eso tarda ~50 s la primera vez en el
proceso. Las pruebas siempre pasan la salida a ``PdfFormat`` justo después, así que el driver no
hace falta: se usa la impresora virtual «Microsoft Print to PDF» (≈0,4 s), y si no está instalada
se vuelve al comportamiento de siempre (la predeterminada).

Al crear esa impresora virtual, su driver lanza y atrapa él mismo excepciones COM
``0x80040155`` (``REGDB_E_IIDNOTREG``); ``faulthandler`` las anota como «Windows fatal
exception» aunque estén manejadas. Ocurre solo la primera vez en el proceso y no es un fallo.
"""
from __future__ import annotations

from typing import Final

from PySide6.QtPrintSupport import QPrinter, QPrinterInfo

VIRTUAL_PDF_PRINTER: Final = "Microsoft Print to PDF"


def fast_printer_info() -> QPrinterInfo:
    """La impresora virtual de PDF si existe; si no, una vacía (= la predeterminada)."""
    if VIRTUAL_PDF_PRINTER in QPrinterInfo.availablePrinterNames():
        return QPrinterInfo.printerInfo(VIRTUAL_PDF_PRINTER)
    return QPrinterInfo()


def pdf_printer() -> QPrinter:
    """``QPrinter`` de alta resolución que escribe PDF, sin depender del driver predeterminado."""
    printer = QPrinter(fast_printer_info(), QPrinter.PrinterMode.HighResolution)
    printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
    return printer
