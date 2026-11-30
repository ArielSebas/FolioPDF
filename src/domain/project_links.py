"""Datos públicos del proyecto y validación de los enlaces que la aplicación puede abrir.

Funciones puras, sin abrir nada. Los enlaces son constantes del código (no vienen de
``config.json`` ni de lo que escribe la persona), y además se validan antes de abrirlos.
"""
from __future__ import annotations

from typing import Final
from urllib.parse import urlsplit

APP_NAME: Final = "FolioPDF"
AUTHOR_NAME: Final = "Ariel Sebastian Cuenca Paillacho"
AUTHOR_HANDLE: Final = "@ArielSebas"
COPYRIGHT_YEAR: Final = 2026
COPYRIGHT_LINE: Final = f"Copyright (C) {COPYRIGHT_YEAR} {AUTHOR_NAME}"
LICENSE_NAME: Final = "GNU AGPL-3.0"

ALLOWED_SCHEME: Final = "https"
ALLOWED_HOST: Final = "github.com"
REPOSITORY_URL: Final = "https://github.com/ArielSebas/FolioPDF"
RELEASES_URL: Final = f"{REPOSITORY_URL}/releases"
ISSUES_URL: Final = f"{REPOSITORY_URL}/issues"
ISSUES_NEW_URL: Final = f"{ISSUES_URL}/new/choose"


def is_allowed_github_url(url: str) -> bool:
    """``True`` solo para ``https://github.com/...`` sin usuario, puerto ni caracteres de control.

    El nombre de host se compara exacto: subdominios, sufijos y URL con usuario (la parte antes
    de una arroba) se rechazan.
    """
    if not url or any(ord(char) < 0x21 or ord(char) == 0x7F for char in url):
        return False
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    return (
        parts.scheme == ALLOWED_SCHEME
        and parts.hostname == ALLOWED_HOST
        and parts.username is None
        and parts.password is None
        and port is None
        and parts.netloc == ALLOWED_HOST
    )
