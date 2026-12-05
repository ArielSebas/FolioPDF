"""Carga de la configuración desde JSON con caída a los valores por defecto del dominio.

Capas, de menor a mayor prioridad: valores por defecto de ``AppConfig``, un archivo de valores
por defecto empaquetado (opcional) y el archivo del usuario o instalador, por defecto
``%APPDATA%\\FolioPDF\\config.json``.

Cada campo se valida por separado: un campo ausente, desconocido o inválido no invalida el
resto, recae en su valor por defecto y queda anotado en ``ConfigLoadResult.issues`` y en el
registro local. Las anotaciones nombran el campo, nunca el valor (podría ser un correo o una
ruta personal). El correo del desarrollador solo llega por aquí: no existe en el código.
"""
from __future__ import annotations

import json
import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from domain.config import AppearanceConfig, AppConfig

LOGGER = logging.getLogger("foliopdf.config")

APP_DIR_NAME = "FolioPDF"
CONFIG_FILE_NAME = "config.json"
MAX_CONFIG_BYTES = 1_000_000


@dataclass(frozen=True)
class ConfigIssue:
    """Problema de un archivo o de un campo. ``field`` vacío = problema del archivo entero."""

    source: str
    field: str
    reason: str


@dataclass(frozen=True)
class ConfigLoadResult:
    config: AppConfig
    issues: tuple[ConfigIssue, ...]
    loaded_files: tuple[Path, ...]


def default_config_path(environ: Mapping[str, str] | None = None) -> Path:
    """``%APPDATA%\\FolioPDF\\config.json`` (o ``~\\AppData\\Roaming`` si falta la variable)."""
    env = os.environ if environ is None else environ
    base = env.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(base) / APP_DIR_NAME / CONFIG_FILE_NAME


def default_data_dir(environ: Mapping[str, str] | None = None) -> Path:
    """``%LOCALAPPDATA%\\FolioPDF``: temporales, journal y registro."""
    env = os.environ if environ is None else environ
    base = env.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / APP_DIR_NAME


def load_config(
    path: Path | None = None,
    *,
    defaults_path: Path | None = None,
    environ: Mapping[str, str] | None = None,
) -> ConfigLoadResult:
    """Nunca lanza: ante cualquier problema devuelve la mejor configuración posible."""
    user_path = path if path is not None else default_config_path(environ)
    issues: list[ConfigIssue] = []
    loaded: list[Path] = []
    accepted: dict[str, Any] = {}
    for source in (defaults_path, user_path):
        if source is None:
            continue
        data = _read_json_object(source, issues)
        if data is None:
            continue
        loaded.append(source)
        for field, value in data.items():
            if _field_is_valid(field, value, source, issues):
                accepted[field] = value
    config = _build(accepted, issues)
    for issue in issues:
        LOGGER.warning(
            "Configuración: %s%s (%s)",
            Path(issue.source).name,
            f", campo '{issue.field}'" if issue.field else "",
            issue.reason,
        )
    return ConfigLoadResult(config, tuple(issues), tuple(loaded))


def _read_json_object(source: Path, issues: list[ConfigIssue]) -> dict[str, Any] | None:
    name = str(source)
    try:
        if not source.exists():
            return None  # ausente: no es un problema, se usan los valores por defecto
        if source.stat().st_size > MAX_CONFIG_BYTES:
            issues.append(ConfigIssue(name, "", "archivo demasiado grande"))
            return None
        text = source.read_text(encoding="utf-8-sig")  # tolera el BOM del Bloc de notas
    except (OSError, UnicodeDecodeError):
        issues.append(ConfigIssue(name, "", "no se puede leer"))
        return None
    try:
        data = json.loads(text)
    except ValueError:
        issues.append(ConfigIssue(name, "", "JSON no válido"))
        return None
    if not isinstance(data, dict):
        issues.append(ConfigIssue(name, "", "el contenido no es un objeto JSON"))
        return None
    return data


def _field_is_valid(field: object, value: object, source: Path, issues: list[ConfigIssue]) -> bool:
    name = str(source)
    if not isinstance(field, str) or field not in AppConfig.model_fields:
        issues.append(ConfigIssue(name, str(field)[:64], "campo desconocido"))
        return False
    if isinstance(value, bool) and not isinstance(_DEFAULTS[field], bool):
        issues.append(ConfigIssue(name, field, "valor no válido"))
        return False
    try:
        candidate = AppConfig.model_validate({field: value})
    except ValidationError:
        issues.append(ConfigIssue(name, field, _INVALID_REASONS.get(field, "valor no válido")))
        return False
    if field == "appearance":
        if _appearance_was_sanitized(value, candidate.model_dump()[field]):
            issues.append(ConfigIssue(name, field, "valor no válido; se usa el valor por defecto"))
    elif field in _SILENT_FALLBACK_FIELDS:
        # Estos validadores no fallan: sustituyen el valor inválido por el de por defecto.
        result = candidate.model_dump()[field]
        if result == _DEFAULTS[field] and not _same_as_default(field, value):
            reason = (
                "correo no válido; envío por correo desactivado"
                if field == "developer_email"
                else "valor no válido; se usa el valor por defecto"
            )
            issues.append(ConfigIssue(name, field, reason))
    return True


_INVALID_REASONS = {
    "tesseract_path": "debe ser la ruta de un tesseract.exe de este equipo (no de red); se usa el OCR incluido",
    "tessdata_dir": "debe ser una carpeta de este equipo (no de red); se usa la incluida",
}
"""Motivo claro (sin el valor) para los campos cuyo valor no válido tiene una causa conocida."""
_SILENT_FALLBACK_FIELDS = frozenset({"page_cache_size", "zoom", "developer_email", "appearance"})
_DEFAULTS: dict[str, Any] = AppConfig().model_dump()


def _same_as_default(field: str, value: object) -> bool:
    """Verdadero si la persona escribió justo el valor por defecto (o un correo vacío)."""
    default = _DEFAULTS[field]
    if isinstance(default, dict) and isinstance(value, dict):
        return all(value.get(key, item) == item for key, item in default.items())
    return bool(value == default)


def _appearance_was_sanitized(value: object, result: dict[str, Any]) -> bool:
    """Verdadero si algún subcampo conocido de `appearance` se sustituyó por su valor por defecto."""
    if not isinstance(value, dict):
        return True
    for key in AppearanceConfig.model_fields:
        if key not in value:
            continue
        raw = value[key]
        if raw != result[key] and not (key == "accent_custom" and isinstance(raw, str) and raw.upper() == result[key]):
            return True
    return False


def _build(accepted: dict[str, Any], issues: list[ConfigIssue]) -> AppConfig:
    try:
        return AppConfig.model_validate(accepted)
    except ValidationError:
        # Solo ocurriría con una combinación inválida de campos válidos por separado.
        issues.append(ConfigIssue("", "", "combinación no válida; se usan los valores por defecto"))
        return AppConfig()
