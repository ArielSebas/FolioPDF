"""Progreso de operaciones: porcentaje, actualizaciones y monotonía. Módulo puro."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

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
    # Avance dentro de la etapa actual (por ejemplo, páginas ya procesadas). Opcionales: sin ellos
    # la interfaz solo muestra el porcentaje y el nombre de la etapa.
    step_done: int | None = Field(default=None, ge=0)
    step_total: int | None = Field(default=None, ge=1)

    @classmethod
    def of(
        cls,
        done_units: int,
        total_units: int,
        stage: str,
        step_done: int | None = None,
        step_total: int | None = None,
    ) -> ProgressUpdate:
        return cls(
            done_units=done_units,
            total_units=total_units,
            percent=compute_percent(done_units, total_units),
            stage=stage,
            step_done=step_done,
            step_total=step_total,
        )

    @model_validator(mode="after")
    def _percent_is_not_below_the_computed_one(self) -> ProgressUpdate:
        if self.percent < compute_percent(self.done_units, self.total_units):
            raise ValueError("percent no puede ser menor que el porcentaje calculado")
        return self

    @model_validator(mode="after")
    def _step_values_come_together_and_fit(self) -> ProgressUpdate:
        if (self.step_done is None) != (self.step_total is None):
            raise ValueError("step_done y step_total se indican juntos o ninguno")
        if self.step_done is not None and self.step_total is not None:
            if self.step_done > self.step_total:
                raise ValueError("step_done no puede superar step_total")
        return self


class MonotonicProgress:
    """Emite actualizaciones cuyo porcentaje nunca retrocede, aunque cambie la estimación."""

    def __init__(self) -> None:
        self._last_percent = 0

    @property
    def last_percent(self) -> int:
        return self._last_percent

    def report(
        self,
        done_units: int,
        total_units: int,
        stage: str,
        step_done: int | None = None,
        step_total: int | None = None,
    ) -> ProgressUpdate:
        percent = max(self._last_percent, compute_percent(done_units, total_units))
        update = ProgressUpdate(
            done_units=done_units,
            total_units=total_units,
            percent=percent,
            stage=stage,
            step_done=step_done,
            step_total=step_total,
        )
        self._last_percent = percent
        return update


MIN_STEPS_FOR_ESTIMATE = 3


@dataclass(frozen=True)
class TimeEstimate:
    """Tiempos para mostrar. ``remaining_s`` es el de la etapa actual, no el de toda la tarea.

    ``calculating`` es ``True`` solo cuando tiene sentido estimar (la etapa tiene más pasos que
    ``MIN_STEPS_FOR_ESTIMATE``) pero todavía no hay datos suficientes. Si ``remaining_s`` y
    ``calculating`` son falsos, la interfaz muestra solo el tiempo transcurrido.
    """

    elapsed_s: float
    remaining_s: float | None = None
    calculating: bool = False


class EtaEstimator:
    """Tiempo transcurrido y restante de la etapa actual, con reloj inyectado (módulo puro).

    Se estima por etapa porque el costo por paso cambia mucho entre etapas (una página de OCR
    tarda segundos; generar su Word, décimas). La velocidad es la observada dentro de la etapa:
    tiempo desde su primera actualización entre los pasos completados desde entonces. No se
    estima en etapas de un paso (por ejemplo, guardar) ni con pocos pasos.
    """

    def __init__(self, clock: Callable[[], float], min_steps: int = MIN_STEPS_FOR_ESTIMATE) -> None:
        if min_steps < 1:
            raise ValueError("min_steps debe ser >= 1")
        self._clock = clock
        self._min_steps = min_steps
        self._started = clock()
        self._stage: str | None = None
        self._stage_started = self._started
        self._stage_first_done = 0
        self._step_done: int | None = None
        self._step_total: int | None = None

    def update(self, update: ProgressUpdate) -> None:
        now = self._clock()
        if update.stage != self._stage:
            self._stage = update.stage
            self._stage_started = now
            self._stage_first_done = update.step_done or 0
        self._step_done = update.step_done
        self._step_total = update.step_total

    def snapshot(self) -> TimeEstimate:
        now = self._clock()
        elapsed = max(0.0, now - self._started)
        done, total = self._step_done, self._step_total
        if done is None or total is None or total <= self._min_steps:
            return TimeEstimate(elapsed)
        if done >= total:
            return TimeEstimate(elapsed, remaining_s=0.0)
        observed = done - self._stage_first_done
        if done < self._min_steps or observed < 1:
            return TimeEstimate(elapsed, calculating=True)
        per_step = max(0.0, now - self._stage_started) / observed
        return TimeEstimate(elapsed, remaining_s=per_step * (total - done))