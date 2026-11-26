from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from domain.config import AppConfig, ZoomConfig
from infrastructure.config.config_loader import (
    MAX_CONFIG_BYTES,
    default_config_path,
    default_data_dir,
    load_config,
)

EMAIL = "dev@ejemplo.test"


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    path = tmp_path / "Configuración ñ"
    path.mkdir()
    return path


def write(path: Path, data: object, *, bom: bool = False) -> Path:
    text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
    path.write_bytes(("\ufeff" if bom else "").encode("utf-8") + text.encode("utf-8"))
    return path


def fields_with_issues(result: object) -> set[str]:
    return {issue.field for issue in result.issues}  # type: ignore[attr-defined]


# --- Rutas por defecto -------------------------------------------------------------------------


def test_default_paths_use_appdata_and_localappdata() -> None:
    env = {"APPDATA": r"C:\Users\ana\AppData\Roaming", "LOCALAPPDATA": r"C:\Users\ana\AppData\Local"}
    assert default_config_path(env) == Path(r"C:\Users\ana\AppData\Roaming\FolioPDF\config.json")
    assert default_data_dir(env) == Path(r"C:\Users\ana\AppData\Local\FolioPDF")


def test_default_paths_without_environment_variables_use_home() -> None:
    assert default_config_path({}).parts[-4:] == ("AppData", "Roaming", "FolioPDF", "config.json")
    assert default_data_dir({}).parts[-3:] == ("AppData", "Local", "FolioPDF")


def test_load_without_path_reads_from_appdata(folder: Path) -> None:
    (folder / "FolioPDF").mkdir()
    write(folder / "FolioPDF" / "config.json", {"max_pages": 10})
    result = load_config(environ={"APPDATA": str(folder)})
    assert result.config.max_pages == 10
    assert result.loaded_files == (folder / "FolioPDF" / "config.json",)


# --- Archivo ausente, ilegible o inválido ------------------------------------------------------


def test_missing_file_gives_defaults_without_issues(folder: Path) -> None:
    result = load_config(folder / "no existe.json")
    assert result.config == AppConfig()
    assert result.issues == () and result.loaded_files == ()


@pytest.mark.parametrize("content", ["{ no es json", "", "[1, 2, 3]", '"texto"', "null"])
def test_invalid_json_gives_defaults_and_file_issue(folder: Path, content: str) -> None:
    result = load_config(write(folder / "config.json", content))
    assert result.config == AppConfig()
    assert len(result.issues) == 1 and result.issues[0].field == ""


def test_file_with_bom_is_accepted(folder: Path) -> None:
    result = load_config(write(folder / "config.json", {"max_pages": 7}, bom=True))
    assert result.config.max_pages == 7 and result.issues == ()


def test_oversized_file_is_ignored(folder: Path) -> None:
    path = folder / "config.json"
    path.write_text('{"max_pages": 5, "x": "' + "a" * MAX_CONFIG_BYTES + '"}', encoding="utf-8")
    result = load_config(path)
    assert result.config == AppConfig()
    assert result.issues[0].reason == "archivo demasiado grande"


def test_unreadable_path_gives_defaults(folder: Path) -> None:
    result = load_config(folder)  # una carpeta no se puede leer como archivo
    assert result.config == AppConfig()
    assert result.issues[0].reason == "no se puede leer"


# --- Valores por campo -------------------------------------------------------------------------


def test_valid_values_are_applied(folder: Path) -> None:
    data = {
        "max_pages": 100,
        "ocr_page_timeout_s": 30.5,
        "tesseract_path": r"C:\Programas\Tesseract ñ\tesseract.exe",
        "page_cache_size": 50,
        "zoom": {"min_centi_percent": 1000, "max_centi_percent": 20000, "step_centi_percent": 500},
    }
    result = load_config(write(folder / "config.json", data))
    assert result.issues == ()
    config = result.config
    assert (config.max_pages, config.ocr_page_timeout_s, config.page_cache_size) == (100, 30.5, 50)
    assert config.tesseract_path.endswith("tesseract.exe")
    assert config.zoom == ZoomConfig(min_centi_percent=1000, max_centi_percent=20000, step_centi_percent=500)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("max_pages", 0),
        ("max_pages", -5),
        ("max_pages", "muchas"),
        ("max_pages", True),
        ("max_merge_files", 51),
        ("max_merge_files", 1),
        ("jpg_quality_default", 101),
        ("max_path_length", 99),
        ("mailto_max_url_length", 10),
        ("ocr_dpi", 150),
        ("ocr_languages", "fra"),
        ("terminate_grace_s", 0),
        ("delete_retries", -1),
        ("tesseract_path", 123),
    ],
)
def test_out_of_range_or_wrong_type_falls_back_only_for_that_field(
    folder: Path, field: str, value: object
) -> None:
    result = load_config(write(folder / "config.json", {field: value, "max_images": 10}))
    assert getattr(result.config, field) == getattr(AppConfig(), field)
    assert result.config.max_images == 10  # el resto de campos válidos se conserva
    assert fields_with_issues(result) == {field}


@pytest.mark.parametrize("value", [4, 201, "20", 7.5, None])
def test_invalid_cache_size_falls_back_to_20_with_issue(folder: Path, value: object) -> None:
    result = load_config(write(folder / "config.json", {"page_cache_size": value}))
    assert result.config.page_cache_size == 20
    assert fields_with_issues(result) == {"page_cache_size"}


def test_cache_size_equal_to_default_is_not_an_issue(folder: Path) -> None:
    result = load_config(write(folder / "config.json", {"page_cache_size": 20}))
    assert result.issues == ()


def test_invalid_zoom_falls_back_with_issue(folder: Path) -> None:
    zoom = {"min_centi_percent": 5000, "max_centi_percent": 1000}
    result = load_config(write(folder / "config.json", {"zoom": zoom}))
    assert result.config.zoom == ZoomConfig()
    assert fields_with_issues(result) == {"zoom"}


def test_unknown_fields_are_ignored_with_issue(folder: Path) -> None:
    result = load_config(write(folder / "config.json", {"webhook_url": "https://x", "max_pages": 9}))
    assert result.config.max_pages == 9
    assert not hasattr(result.config, "webhook_url")
    assert fields_with_issues(result) == {"webhook_url"}


# --- Correo del desarrollador ------------------------------------------------------------------


def test_developer_email_present_is_read_from_config(folder: Path) -> None:
    result = load_config(write(folder / "config.json", {"developer_email": f"  {EMAIL} "}))
    assert result.config.developer_email == EMAIL
    assert result.issues == ()


def test_developer_email_absent_is_empty(folder: Path) -> None:
    result = load_config(write(folder / "config.json", {"max_pages": 3}))
    assert result.config.developer_email == ""


@pytest.mark.parametrize("value", ["sin-arroba", "a@b", 42])
def test_invalid_developer_email_disables_mail_with_issue(folder: Path, value: object) -> None:
    result = load_config(write(folder / "config.json", {"developer_email": value}))
    assert result.config.developer_email == ""
    assert fields_with_issues(result) == {"developer_email"}


def test_empty_developer_email_is_not_an_issue(folder: Path) -> None:
    result = load_config(write(folder / "config.json", {"developer_email": ""}))
    assert result.issues == ()


def test_no_email_is_hardcoded_in_source() -> None:
    import re

    src = Path(__file__).resolve().parents[3] / "src"
    pattern = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
    offenders = [
        str(path.relative_to(src))
        for path in src.rglob("*.py")
        if pattern.search(path.read_text(encoding="utf-8").replace("local@dominio.tld", ""))
    ]
    assert offenders == []


# --- Capas ---------------------------------------------------------------------------------------


def test_user_file_overrides_packaged_defaults(folder: Path) -> None:
    defaults = write(folder / "folio.defaults.json", {"max_pages": 50, "max_images": 20})
    user = write(folder / "config.json", {"max_pages": 5})
    result = load_config(user, defaults_path=defaults)
    assert (result.config.max_pages, result.config.max_images) == (5, 20)
    assert result.loaded_files == (defaults, user)


def test_invalid_user_value_keeps_packaged_default(folder: Path) -> None:
    defaults = write(folder / "folio.defaults.json", {"max_pages": 50})
    user = write(folder / "config.json", {"max_pages": -1})
    assert load_config(user, defaults_path=defaults).config.max_pages == 50


# --- Registro ------------------------------------------------------------------------------------


def test_issues_are_logged_by_field_name_without_values(
    folder: Path, caplog: pytest.LogCaptureFixture
) -> None:
    secret_path = r"C:\Users\Ana Secreta\documento privado.pdf"
    data = {"developer_email": "persona-privada", "max_pages": secret_path, "notas": "texto privado"}
    with caplog.at_level(logging.WARNING, logger="foliopdf.config"):
        load_config(write(folder / "config.json", data))
    assert "max_pages" in caplog.text and "developer_email" in caplog.text
    for secret in ("Ana Secreta", "persona-privada", "texto privado"):
        assert secret not in caplog.text


# --- Cotas y rutas de Tesseract ---------------------------------------------------------------


@pytest.mark.parametrize(
    "field", ["max_pages", "max_file_size_bytes", "max_image_side_px", "max_image_bytes", "max_render_pixels"]
)
def test_absurd_limits_fall_back_to_defaults_with_an_issue(folder: Path, field: str) -> None:
    result = load_config(write(folder / "config.json", {field: 10**15}))
    assert getattr(result.config, field) == getattr(AppConfig(), field)
    assert fields_with_issues(result) == {field}


def test_valid_limits_inside_the_ceiling_are_kept(folder: Path) -> None:
    result = load_config(write(folder / "config.json", {"max_pages": 5000, "max_image_pixels": 50_000_000}))
    assert (result.config.max_pages, result.config.max_image_pixels) == (5000, 50_000_000)
    assert result.issues == ()


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("tesseract_path", r"C:\Windows\System32\cmd.exe"),
        ("tesseract_path", r"\\servidor\recurso\tesseract.exe"),
        ("tessdata_dir", r"\\servidor\recurso\tessdata"),
    ],
)
def test_foreign_executables_and_network_paths_fall_back_with_a_clear_reason(
    folder: Path, field: str, value: str
) -> None:
    result = load_config(write(folder / "config.json", {field: value, "max_pages": 123}))
    assert getattr(result.config, field) == ""  # cae al OCR incluido con la aplicación
    assert result.config.max_pages == 123  # el resto del archivo se conserva
    [issue] = result.issues
    assert issue.field == field and "de este equipo" in issue.reason
    assert value not in issue.reason  # nunca se anota el valor (podría ser una ruta personal)


def test_a_local_tesseract_in_the_config_is_still_honoured(folder: Path) -> None:
    exe = folder / "mi tesseract" / "tesseract.exe"
    result = load_config(write(folder / "config.json", {"tesseract_path": str(exe)}))
    assert result.config.tesseract_path == str(exe) and result.issues == ()


@pytest.mark.parametrize(
    "raw",
    [b"{ no es json", b"[1, 2]", bytes(range(256)) * 8, b"", b" " * (MAX_CONFIG_BYTES + 1)],
)
def test_malformed_files_still_load_the_defaults(folder: Path, raw: bytes) -> None:
    path = folder / "config.json"
    path.write_bytes(raw)
    result = load_config(path)
    assert result.config == AppConfig() and len(result.issues) == 1