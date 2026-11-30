"""Numeración de páginas y marca de agua con PyMuPDF: texto vectorial, sin rasterizar nada.

Todo se escribe con la fuente estándar integrada Helvetica (``helv``), sin incrustar fuentes
ni usar la red. La geometría (dónde va cada texto) la decide el dominio en coordenadas de la
página *tal como se ve*; aquí solo se traduce a las coordenadas reales de cada página:

- ``derotation_matrix`` lleva un punto visual al sistema sin rotar que usa ``insert_text``.
- ``rotate=page.rotation`` gira el texto igual que la página, para que se lea derecho.
- ``morph`` gira la marca de agua ``angle`` grados alrededor de su centro (con la página ya
  derotada, el sentido antihorario visual coincide con el de ``pymupdf.Matrix``).
"""
from __future__ import annotations

import pymupdf

from application.cancellation import CancellationToken
from application.progress import ProgressCallback
from domain.errors import UnexpectedError
from domain.page_numbers import PageNumberPlan, page_number_origin
from domain.progress import ProgressUpdate
from domain.watermark import WatermarkPlan, layout_watermark

STAGE_NUMBERS = "Numerando páginas"
STAGE_WATERMARK = "Agregando marca de agua"

FONT_NAME = "helv"
_TEXT_CENTER_OFFSET = 0.36
"""Distancia de la línea base al centro vertical de las mayúsculas, en fracción de la letra."""
_REFERENCE_SIZE = 100.0


def _page(document: pymupdf.Document, index: int) -> pymupdf.Page:
    if not 0 <= index < document.page_count:
        raise UnexpectedError
    return document[index]


def stamp_page_numbers(
    document: pymupdf.Document,
    plan: PageNumberPlan,
    progress: ProgressCallback,
    token: CancellationToken,
) -> None:
    """Escribe cada número de ``plan`` en su página (modifica ``document`` en memoria)."""
    options = plan.options
    total = len(plan.stamps)
    for done, stamp in enumerate(plan.stamps, start=1):
        token.raise_if_cancelled()
        page = _page(document, stamp.page_index)
        width = float(pymupdf.get_text_length(stamp.text, fontname=FONT_NAME, fontsize=options.font_size))
        x, y = page_number_origin(
            options.position,
            float(page.rect.width),
            float(page.rect.height),
            float(options.margin_pt),
            float(options.font_size),
            width,
        )
        page.insert_text(
            pymupdf.Point(x, y) * page.derotation_matrix,
            stamp.text,
            fontname=FONT_NAME,
            fontsize=options.font_size,
            color=(0, 0, 0),
            rotate=int(page.rotation),
        )
        progress(ProgressUpdate.of(done, total, STAGE_NUMBERS))


def stamp_watermark(
    document: pymupdf.Document,
    plan: WatermarkPlan,
    progress: ProgressCallback,
    token: CancellationToken,
) -> None:
    """Escribe la marca de agua de ``plan`` en sus páginas (modifica ``document`` en memoria)."""
    options = plan.options
    width_per_pt = float(pymupdf.get_text_length(options.text, fontname=FONT_NAME, fontsize=_REFERENCE_SIZE)) / _REFERENCE_SIZE
    color = tuple(channel / 255 for channel in options.color.rgb)
    opacity = options.opacity / 100
    total = len(plan.pages)
    for done, index in enumerate(plan.pages, start=1):
        token.raise_if_cancelled()
        page = _page(document, index)
        stamps = layout_watermark(
            options, float(page.rect.width), float(page.rect.height), width_per_pt
        )
        derotate = page.derotation_matrix
        rotation = int(page.rotation)
        shape = page.new_shape()
        for stamp in stamps:
            half = width_per_pt * stamp.font_size / 2
            origin = pymupdf.Point(stamp.center_x - half, stamp.center_y + _TEXT_CENTER_OFFSET * stamp.font_size)
            pivot = pymupdf.Point(stamp.center_x, stamp.center_y) * derotate
            shape.insert_text(
                origin * derotate,
                options.text,
                fontname=FONT_NAME,
                fontsize=stamp.font_size,
                color=color,
                fill=color,
                fill_opacity=opacity,
                stroke_opacity=opacity,
                rotate=rotation,
                morph=(pivot, pymupdf.Matrix(stamp.angle)) if stamp.angle else None,
            )
        shape.commit()
        progress(ProgressUpdate.of(done, total, STAGE_WATERMARK))
