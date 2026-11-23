"""Puerto del motor OCR."""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from application.cancellation import CancellationToken
from domain.ocr_geometry import BoundingBox


class OcrUnavailableReason(StrEnum):
    NOT_INSTALLED = "NOT_INSTALLED"
    LANGUAGE_MISSING = "LANGUAGE_MISSING"
    CHECK_TIMEOUT = "CHECK_TIMEOUT"
    CHECK_FAILED = "CHECK_FAILED"


@dataclass(frozen=True)
class OcrWord:
    text: str
    box_px: BoundingBox


@dataclass(frozen=True)
class OcrPageResult:
    page_index: int
    dpi: int
    words: tuple[OcrWord, ...]


@dataclass(frozen=True)
class OcrAvailability:
    available: bool
    reason: OcrUnavailableReason | None = None


class OcrEnginePort(Protocol):
    def check_availability(self, timeout_s: float) -> OcrAvailability: ...

    def recognize_page(
        self,
        png: bytes,
        page_index: int,
        dpi: int,
        languages: str,
        timeout_s: float,
        token: CancellationToken,
    ) -> OcrPageResult: ...