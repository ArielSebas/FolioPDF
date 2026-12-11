"""Resultado de «Insertar páginas»: dónde, qué y los temporales de las capturas pegadas."""
from __future__ import annotations

from dataclasses import dataclass

from application.ports.file_store import PendingTemp
from application.use_cases.insert_pages import InsertSource
from domain.insert_pages import InsertPlacement


@dataclass(frozen=True)
class InsertPagesChoice:
    placement: InsertPlacement
    reference_page: int | None
    """Página base 1 de «antes de» / «después de»; ``None`` en «Al principio» y «Al final»."""
    items: tuple[InsertSource, ...]
    scratch_temps: tuple[PendingTemp, ...] = ()
    """Temporales de las capturas pegadas que siguen en la lista. Quien recibe la elección los
    cierra (``__exit__``) al terminar la operación; el diálogo ya cerró los demás."""
