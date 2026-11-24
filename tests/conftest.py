"""Configuración global de pytest y Hypothesis."""

from __future__ import annotations

import os

from hypothesis import HealthCheck, Verbosity, settings
from hypothesis.database import DirectoryBasedExampleDatabase

# Las pruebas de interfaz nunca abren ventanas reales: Qt usa la plataforma sin pantalla.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# Sin pantalla, Qt no encuentra las fuentes del sistema y usa una de reserva con otras medidas:
# se apuntan las de Windows para que las pruebas de anchos midan como la aplicación real.
_WINDOWS_FONTS = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
if os.path.isdir(_WINDOWS_FONTS):
    os.environ.setdefault("QT_QPA_FONTDIR", _WINDOWS_FONTS)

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
