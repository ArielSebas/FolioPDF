"""Puerto del conversor PDF a Word."""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Protocol

from application.cancellation import CancellationToken
from application.progress import ProgressCallback


class DocxConverterPort(Protocol):
    def convert(
        self,
        source_pdf: Path,
        dest: Path,
        page_indices: Sequence[int],
        progress: ProgressCallback,
        token: CancellationToken,
    ) -> None: ...