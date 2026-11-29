"""Textos con números del flujo «Comprimir PDF»: tamaños legibles y resumen del ahorro.

Las plantillas viven en ``strings_es.CompressDialog``; aquí solo se dan formato y reglas.
"""
from __future__ import annotations

from typing import Final

from domain.compression import CompressionEstimate, CompressionResult
from ui import strings_es

_KIB: Final = 1024
_MIB: Final = 1024 * 1024
_GIB: Final = 1024 * 1024 * 1024


def _decimal(value: float) -> str:
    return f"{value:.1f}".replace(".", ",")


def format_file_size(size_bytes: int) -> str:
    """Tamaño legible con coma decimal: ``12,4 MB``, ``850 KB``, ``512 bytes``."""
    text = strings_es.CompressDialog
    if size_bytes >= _GIB:
        return text.SIZE_GB.format(value=_decimal(size_bytes / _GIB))
    if size_bytes >= _MIB:
        return text.SIZE_MB.format(value=_decimal(size_bytes / _MIB))
    if size_bytes >= _KIB:
        return text.SIZE_KB.format(value=round(size_bytes / _KIB))
    return text.SIZE_BYTES.format(value=max(0, size_bytes))


def format_file_info(name: str, pages: int, size_bytes: int) -> str:
    """Una línea para el diálogo: nombre (sin ruta), páginas y tamaño."""
    text = strings_es.CompressDialog
    page_text = text.PAGES_ONE if pages == 1 else text.PAGES_MANY.format(count=pages)
    return text.FILE_INFO.format(name=name, pages=page_text, size=format_file_size(size_bytes))


def estimate_text(estimate: CompressionEstimate) -> str:
    """Línea del diálogo: ``Peso estimado: 727 KB (-73 % · ahorro de 1,9 MB)``, o aviso de que
    esa opción no reduciría más el archivo."""
    text = strings_es.CompressDialog
    size = format_file_size(estimate.estimated_bytes)
    if not estimate.reduced:
        return text.ESTIMATE_SAME.format(size=size)
    saved = format_file_size(estimate.saved_bytes)
    if estimate.reduction_percent < 1.0:
        return text.ESTIMATE_TINY.format(size=size, saved=saved)
    percent = _percent_text(estimate.reduction_percent, estimate.estimated_bytes)
    return text.ESTIMATE_REDUCED.format(size=size, percent=percent, saved=saved)


def format_target_size(size_bytes: int) -> str:
    """Como ``format_file_size`` pero sin «,0» sobrante: ``1 MB``, ``875 KB``, ``1,5 MB``."""
    return format_file_size(size_bytes).replace(",0 ", " ")


def estimate_parts(estimate: CompressionEstimate) -> tuple[str, str, bool]:
    """Para la tarjeta: ``(tamaño, detalle, hay_reducción)``. El detalle es, por ejemplo,
    ``-64 % · ahorro de 1,7 MB`` o ``no se reduciría más``."""
    text = strings_es.CompressDialog
    size = format_file_size(estimate.estimated_bytes)
    if not estimate.reduced:
        return size, text.DETAIL_SAME, False
    saved = format_file_size(estimate.saved_bytes)
    if estimate.reduction_percent < 1.0:
        return size, text.DETAIL_TINY.format(saved=saved), True
    percent = _percent_text(estimate.reduction_percent, estimate.estimated_bytes)
    return size, text.DETAIL_REDUCED.format(percent=percent, saved=saved), True


def _percent_text(percent: float, final_bytes: int) -> str:
    rounded = round(percent)
    if final_bytes > 0:
        rounded = min(rounded, 99)  # solo un archivo vacío llegaría al 100 %
    return str(rounded)


def compression_summary(result: CompressionResult) -> str:
    """Resumen para la persona. Con ahorro: ``12,4 MB → 3,1 MB (-75 %)`` y el ahorro en
    tamaño. Sin ahorro: un aviso transparente de que el PDF ya estaba optimizado."""
    text = strings_es.CompressDialog
    original = format_file_size(result.original_bytes)
    if not result.was_reduced:
        return text.SUMMARY_ALREADY_OPTIMIZED.format(size=original)
    final = format_file_size(result.final_bytes)
    if result.reduction_percent < 1.0:
        headline = text.SUMMARY_TINY.format(original=original, final=final)
    else:
        headline = text.SUMMARY_REDUCED.format(
            original=original,
            final=final,
            percent=_percent_text(result.reduction_percent, result.final_bytes),
        )
    saved = text.SUMMARY_SAVED.format(saved=format_file_size(result.bytes_saved))
    return f"{headline}\n{saved}"
