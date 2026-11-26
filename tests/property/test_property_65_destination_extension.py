"""Property 65: lo que FolioPDF guarda siempre termina en la extensión que genera.

Un nombre escrito sin extensión o con una ejecutable (``.bat``, ``.exe``...) nunca produce un
archivo con esa extensión: se añade ``.pdf`` o ``.docx`` al final.
"""
from __future__ import annotations

import ntpath

from hypothesis import given
from hypothesis import strategies as st

from domain.paths import ensure_extension

EXTENSIONS = st.sampled_from([".pdf", ".docx"])
# Nombres de archivo como los devuelve el diálogo de guardado: sin separadores de carpeta y con
# algo más que puntos (Windows no admite un nombre formado solo por puntos).
NAMES = st.text(
    alphabet=st.characters(blacklist_characters='<>:"|?*/\\\x00', blacklist_categories=("Cs", "Cc")),
    min_size=1,
    max_size=60,
).filter(lambda name: name.strip(". ") != "")
EXECUTABLE = st.sampled_from([".bat", ".cmd", ".exe", ".lnk", ".ps1", ".vbs", ".js", ".scr", ".com"])


@given(name=NAMES, extension=EXTENSIONS)
def test_property_65_result_always_ends_with_the_extension(name: str, extension: str) -> None:
    assert ntpath.splitext(ensure_extension(name, extension))[1].lower() == extension


@given(name=NAMES, extension=EXTENSIONS)
def test_property_65_is_idempotent(name: str, extension: str) -> None:
    once = ensure_extension(name, extension)
    assert ensure_extension(once, extension) == once


@given(name=NAMES, extension=EXTENSIONS)
def test_property_65_only_appends_never_alters_what_was_typed(name: str, extension: str) -> None:
    result = ensure_extension(name, extension)
    assert result == name or result == name + extension


@given(stem=NAMES, executable=EXECUTABLE, extension=EXTENSIONS)
def test_property_65_executable_extensions_never_stay_last(stem: str, executable: str, extension: str) -> None:
    result = ensure_extension(stem + executable, extension)
    assert ntpath.splitext(result)[1].lower() == extension