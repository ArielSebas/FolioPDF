"""Resúmenes de «Numerar páginas» y «Marca de agua» para el panel de confirmación."""
from __future__ import annotations

from domain.page_numbers import PageNumberResult
from domain.watermark import WatermarkResult
from ui import strings_es


def _pages(count: int) -> str:
    return "1 página" if count == 1 else f"{count} páginas"


def page_numbers_summary(result: PageNumberResult) -> str:
    return strings_es.PageNumbersDialog.SUMMARY.format(pages=_pages(result.pages_numbered))


def watermark_summary(result: WatermarkResult) -> str:
    return strings_es.WatermarkDialog.SUMMARY.format(pages=_pages(result.pages_marked))
