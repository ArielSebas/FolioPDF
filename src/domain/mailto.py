"""Construcción y lectura de URL ``mailto:``. Funciones puras, sin abrir nada.

La URL contiene únicamente los campos ``subject`` y ``body``. Todo texto variable pasa por
``urllib.parse.quote(safe="")``, así que ``& ? = # %`` y los saltos de línea quedan como
texto literal y no pueden añadir campos.
"""

from __future__ import annotations

import unicodedata
from urllib.parse import quote, unquote

from domain.feedback import FeedbackCategory

SUBJECT_MAX_CHARS = 150
_APP_NAME = "FolioPDF"


def _quote(text: str) -> str:
    # errors="replace" evita un fallo con sustitutos Unicode sueltos que no son UTF-8.
    return quote(text, safe="", encoding="utf-8", errors="replace")


def _single_line(text: str) -> str:
    """Sustituye cada carácter de control (Cc, incluido el salto de línea) por un espacio."""
    return "".join(" " if unicodedata.category(char) == "Cc" else char for char in text)


def build_feedback_subject(category: FeedbackCategory, version: str) -> str:
    """Asunto ``[<categoría>] FolioPDF <versión>`` en una sola línea."""
    return f"[{category.value}] {_APP_NAME} {_single_line(version).strip()}"


def build_mailto_url(
    to: str, subject: str, body: str, subject_max_chars: int = SUBJECT_MAX_CHARS
) -> str:
    """Devuelve ``mailto:<to>?subject=<...>&body=<...>``.

    El asunto se reduce a una línea (los caracteres de control pasan a espacios, para que
    ningún cliente interprete un salto como un encabezado nuevo) y se recorta a
    ``subject_max_chars`` caracteres antes de codificar. En el cuerpo, todo salto de línea se
    codifica como ``%0D%0A``. Los textos se codifican en UTF-8.
    """
    clean_subject = _single_line(subject)[:subject_max_chars]
    normalized_body = body.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r\n")
    return (
        f"mailto:{quote(to, safe='@', encoding='utf-8', errors='replace')}"
        f"?subject={_quote(clean_subject)}&body={_quote(normalized_body)}"
    )


def decode_mailto_body(url: str) -> str:
    """Devuelve el cuerpo de una URL generada por ``build_mailto_url`` con ``\\n`` como salto."""
    _, _, query = url.partition("?")
    for field in query.split("&"):
        name, _, value = field.partition("=")
        if name == "body":
            return unquote(value, encoding="utf-8").replace("\r\n", "\n")
    raise ValueError("La URL mailto no contiene el campo body")


def is_url_too_long(url: str, max_length: int) -> bool:
    """Verdadero si la URL codificada supera el límite configurado de caracteres."""
    return len(url) > max_length
