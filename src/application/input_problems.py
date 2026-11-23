"""Error que agrupa los problemas de varios archivos de entrada (por ejemplo, al unir)."""
from __future__ import annotations

from collections.abc import Sequence

from domain.errors import FolioError


class InputProblemsError(FolioError):
    """Uno o más archivos de entrada no son válidos.

    Toma el código y los parámetros del primer problema, así un manejo genérico de
    ``FolioError`` sigue funcionando. ``MessageCatalog`` muestra todos, uno por línea.
    """

    def __init__(self, problems: Sequence[FolioError]) -> None:
        if not problems:
            raise ValueError("problems no puede estar vacío")
        self.problems = tuple(problems)
        super().__init__(self.problems[0].code, self.problems[0].params)