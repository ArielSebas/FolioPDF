"""``JsonAppearanceStore``: escritura atómica que conserva el resto del ``config.json``."""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path

import pytest

from domain.config import AppearanceConfig
from infrastructure.config import config_writer
from infrastructure.config.config_loader import MAX_CONFIG_BYTES, load_config
from infrastructure.config.config_writer import JsonAppearanceStore

DARK = AppearanceConfig(theme_mode="dark", accent_mode="preset", accent_preset="teal")
SECRET_EMAIL = "persona.privada@ejemplo.test"


def read(path: Path) -> dict[str, object]:
    data = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def test_creates_a_new_file_and_parent_folder(tmp_path: Path) -> None:
    path = tmp_path / "FolioPDF" / "config.json"
    assert JsonAppearanceStore(path).save_appearance(DARK) is True
    assert read(path) == {"appearance": DARK.model_dump()}
    assert load_config(path).config.appearance == DARK
    assert [p.name for p in path.parent.iterdir()] == ["config.json"]  # sin temporales


def test_preserves_every_other_key_and_replaces_only_appearance(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    original = {
        "developer_email": SECRET_EMAIL,
        "max_pages": 123,
        "tesseract_path": r"C:\Ocr\tesseract.exe",
        "zoom": {"min_centi_percent": 5000},
        "clave_futura": [1, {"a": "ñ"}],
        "appearance": {"theme_mode": "light"},
    }
    path.write_text(json.dumps(original), encoding="utf-8")
    assert JsonAppearanceStore(path).save_appearance(DARK) is True
    saved = read(path)
    assert saved.pop("appearance") == DARK.model_dump()
    original.pop("appearance")
    assert saved == original


def test_reads_existing_file_with_bom(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    path.write_bytes("\ufeff".encode() + json.dumps({"max_pages": 9}).encode())
    assert JsonAppearanceStore(path).save_appearance(DARK) is True
    assert read(path)["max_pages"] == 9


@pytest.mark.parametrize("content", [b"{no es json", b"[1, 2]", b'"texto"', b"\xff\xfe\x00bad", b""])
def test_corrupt_file_is_never_overwritten(
    tmp_path: Path, content: bytes, caplog: pytest.LogCaptureFixture
) -> None:
    path = tmp_path / "config.json"
    path.write_bytes(content)
    with caplog.at_level(logging.WARNING, logger="foliopdf.config"):
        assert JsonAppearanceStore(path).save_appearance(DARK) is False
    assert path.read_bytes() == content
    assert [p.name for p in tmp_path.iterdir()] == ["config.json"]
    assert caplog.records and "teal" not in caplog.text


def test_oversized_file_is_not_touched(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    content = b'{"x": "' + b"a" * MAX_CONFIG_BYTES + b'"}'
    path.write_bytes(content)
    assert JsonAppearanceStore(path).save_appearance(DARK) is False
    assert path.read_bytes() == content


@pytest.mark.parametrize("raw", [r"\\servidor\recurso\config.json", "//servidor/recurso/config.json"])
def test_network_paths_are_rejected(raw: str, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*args: object, **kwargs: object) -> None:
        raise AssertionError("no debe tocar el disco")

    monkeypatch.setattr(os, "open", fail)
    assert JsonAppearanceStore(Path(raw)).save_appearance(DARK) is False


def _symlink(link: Path, target: Path, *, directory: bool) -> None:
    try:
        os.symlink(target, link, target_is_directory=directory)
    except (OSError, NotImplementedError):
        pytest.skip("sin permiso para crear enlaces simbólicos")


def test_symlinked_config_file_is_rejected(tmp_path: Path) -> None:
    target = tmp_path / "real.json"
    target.write_text('{"max_pages": 5}', encoding="utf-8")
    link = tmp_path / "config.json"
    _symlink(link, target, directory=False)
    assert JsonAppearanceStore(link).save_appearance(DARK) is False
    assert target.read_text(encoding="utf-8") == '{"max_pages": 5}'


def test_symlinked_parent_folder_is_rejected(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "FolioPDF"
    _symlink(link, real, directory=True)
    assert JsonAppearanceStore(link / "config.json").save_appearance(DARK) is False
    assert list(real.iterdir()) == []


def test_temp_file_is_exclusive_synced_and_cleaned_up_on_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "config.json"
    path.write_text('{"max_pages": 7}', encoding="utf-8")
    seen: dict[str, object] = {}
    real_open, real_fsync = os.open, os.fsync

    def spy_open(file: object, flags: int, mode: int = 0o777) -> int:
        seen["flags"] = flags
        seen["name"] = Path(str(file)).name
        return real_open(file, flags, mode)  # type: ignore[arg-type]

    def spy_fsync(fd: int) -> None:
        seen["fsync"] = True
        real_fsync(fd)

    def fail_replace(src: object, dst: object) -> None:
        raise PermissionError("bloqueado")

    monkeypatch.setattr(os, "open", spy_open)
    monkeypatch.setattr(os, "fsync", spy_fsync)
    monkeypatch.setattr(os, "replace", fail_replace)
    assert JsonAppearanceStore(path).save_appearance(DARK) is False
    flags = seen["flags"]
    assert isinstance(flags, int) and flags & os.O_EXCL and flags & os.O_CREAT and flags & os.O_WRONLY
    assert seen.get("fsync") is True
    assert str(seen["name"]).endswith(".tmp") and str(seen["name"]) != "config.json"
    assert [p.name for p in tmp_path.iterdir()] == ["config.json"]  # temporal eliminado
    assert path.read_text(encoding="utf-8") == '{"max_pages": 7}'


def test_temp_names_are_unique(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    names: list[str] = []
    real_replace = os.replace

    def spy_replace(src: object, dst: object) -> None:
        names.append(Path(str(src)).name)
        real_replace(src, dst)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "replace", spy_replace)
    store = JsonAppearanceStore(tmp_path / "config.json")
    assert store.save_appearance(DARK) and store.save_appearance(AppearanceConfig())
    assert len(set(names)) == 2


def test_unexpected_errors_never_escape(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError("inesperado")

    monkeypatch.setattr(config_writer, "_write_atomically", boom)
    assert JsonAppearanceStore(tmp_path / "config.json").save_appearance(DARK) is False


def test_logs_do_not_contain_user_values(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    path = tmp_path / "config.json"
    path.write_text("{ " + SECRET_EMAIL, encoding="utf-8")
    with caplog.at_level(logging.DEBUG, logger="foliopdf.config"):
        JsonAppearanceStore(path).save_appearance(DARK)
    assert caplog.records and SECRET_EMAIL not in caplog.text and str(tmp_path) not in caplog.text