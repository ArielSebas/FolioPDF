"""Configuración global de pytest y Hypothesis."""

from __future__ import annotations

from hypothesis import HealthCheck, Verbosity, settings
from hypothesis.database import DirectoryBasedExampleDatabase

MIN_EXAMPLES = 100

settings.register_profile(
    "folio",
    max_examples=MIN_EXAMPLES,
    database=DirectoryBasedExampleDatabase(".hypothesis/examples"),
    print_blob=True,
    verbosity=Verbosity.normal,
    suppress_health_check=[HealthCheck.too_slow],
)
settings.load_profile("folio")
