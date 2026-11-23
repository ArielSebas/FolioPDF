"""Progreso de operaciones: porcentaje, actualizaciones y monotonía. Módulo puro."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator

MAX_STAGE_CHARS = 80


def compute_percent(done_units: int, total_units: int) -> int:
    """``floor(done * 100 / total)`` entre 0 y 100.

    ``total_units`` debe ser >= 1 y ``done_units`` >= 0; si ``done_units`` supera el total
    (por ejemplo, si la estimación cambió) el resultado se limita a 100.
    """
    if total_units < 1:
        raise ValueError(f"total_units debe ser >= 1: {total_units}")
    if done_units < 0:
        raise ValueError(f"done_units no puede ser negativo: {done_units}")
    return min(100, done_units * 100 // total_units)


class ProgressUpdate(BaseModel):
    """Avance de una operación. ``percent`` coincide con ``compute_percent`` salvo que lo
    fije ``MonotonicProgress`` para que no retroceda."""

    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    done_units: int = Field(ge=0)
    total_units: int = Field(ge=1)
    percent: int = Field(ge=0, le=100)
    stage: str = Field(min_length=1, max_length=MAX_STAGE_CHARS)

    @classmethod
    def of(cls, done_units: int, total_units: int, stage: str) -> ProgressUpdate:
        return cls(
            done_units=done_units,
            total_units=total_units,
            percent=compute_percent(done_units, total_units),
            stage=stage,
        )

    @model_validator(mode="after")
    def _percent_is_not_below_the_computed_one(self) -> ProgressUpdate:
        if self.percent < compute_percent(self.done_units, self.total_units):
            raise ValueError("percent no puede ser menor que el porcentaje calculado")
        return self


class MonotonicProgress:
    """Emite actualizaciones cuyo porcentaje nunca retrocede, aunque cambie la estimación."""

    def __init__(self) -> None:
        self._last_percent = 0

    @property
    def last_percent(self) -> int:
        return self._last_percent

    def report(self, done_units: int, total_units: int, stage: str) -> ProgressUpdate:
        percent = max(self._last_percent, compute_percent(done_units, total_units))
        update = ProgressUpdate(
            done_units=done_units, total_units=total_units, percent=percent, stage=stage
        )
        self._last_percent = percent
        return update
