from __future__ import annotations

import io
import json
import re
import tomllib
from collections.abc import Iterator
from pathlib import Path

import pytest

from folio_app import __version__
from folio_app.__main__ import EXIT_CONFIG_ISSUES, EXIT_NO_UI, EXIT_OK, main
from folio_app.bootstrap import AppContainer, build_container, resolve_tesseract_paths
from domain.config import AppConfig
from infrastructure.docx.pdf2docx_adapter import Pdf2DocxAdapter
from infrastructure.feedback.github_issues_adapter import GithubIssuesFeedbackAdapter
from infrastructure.feedback.mailto_adapter import MailtoFeedbackAdapter
from infrastructure.files.atomic_file_store import AtomicFileStore
from infrastructure.images.pillow_adapter import PillowAdapter
from infrastructure.logging_setup import shutdown_logging
from infrastructure.ocr.tesseract_adapter import TesseractOcrAdapter
from infrastructure.pdf.pymupdf_adapter import PyMuPdfAdapter
from tools.check_layers import check_tree

REPO_ROOT = Path(__file__).resolve().parents[3]
EMAIL = "dev@ejemplo.test"


@pytest.fixture
def env(tmp_path: Path) -> Iterator[dict[str, Path]]:
    paths = {
        "app": tmp_path / "Programa FolioPDF ñ",
        "data": tmp_path / "Datos locales ñ",
        "config": tmp_path / "Configuración ñ" / "config.json",
    }
    paths["app"].mkdir()
    paths["config"].parent.mkdir()
    yield paths
    shutdown_logging()


def build(env: dict[str, Path], config_path: Path | None = None) -> AppContainer:
    return build_container(config_path or env["config"], app_dir=env["app"], data_dir=env["data"])


def factory_for(env: dict[str, Path]):  # type: ignore[no-untyped-def]
    return lambda path: build(env, path)


# --- Cableado ------------------------------------------------------------------------------------


def test_each_mandatory_port_has_a_real_adapter(env: dict[str, Path]) -> None:
    container = build(env)
    assert isinstance(container.pdf_engine, PyMuPdfAdapter)
    assert isinstance(container.ocr_engine, TesseractOcrAdapter)
    assert isinstance(container.docx_converter, Pdf2DocxAdapter)
    assert isinstance(container.image_converter, PillowAdapter)
    assert isinstance(container.feedback, GithubIssuesFeedbackAdapter)  # sin correo: GitHub Issues
    assert isinstance(container.files, AtomicFileStore)


def test_feedback_uses_mailto_only_with_a_valid_developer_email(env: dict[str, Path]) -> None:
    env["config"].write_text(json.dumps({"developer_email": EMAIL}), encoding="utf-8")
    assert isinstance(build(env).feedback, MailtoFeedbackAdapter)
    env["config"].write_text(json.dumps({"developer_email": "no-es-correo"}), encoding="utf-8")
    assert isinstance(build(env).feedback, GithubIssuesFeedbackAdapter)


def test_use_cases_share_the_same_adapters_and_config(env: dict[str, Path]) -> None:
    container = build(env)
    assert container.merge._engine is container.pdf_engine  # type: ignore[attr-defined]
    assert container.convert_to_word._converter is container.docx_converter  # type: ignore[attr-defined]
    assert container.convert_to_markdown._converter is container.markdown_converter  # type: ignore[attr-defined]
    assert container.markdown_converter._passwords is container.pdf_engine._passwords  # type: ignore[attr-defined]
    assert container.convert_to_markdown._converter is container.markdown_converter  # type: ignore[attr-defined]
    assert container.markdown_converter._passwords is container.pdf_engine._passwords  # type: ignore[attr-defined]
    assert container.images_to_pdf._converter is container.image_converter  # type: ignore[attr-defined]
    assert container.send_feedback._port is container.feedback  # type: ignore[attr-defined]
    assert container.merge._config is container.config  # type: ignore[attr-defined]
    assert container.compress._engine is container.pdf_engine  # type: ignore[attr-defined]
    assert container.compress._files is container.files  # type: ignore[attr-defined]


def test_data_dir_holds_journal_temps_and_logs(env: dict[str, Path]) -> None:
    container = build(env)
    assert container.data_dir == env["data"]
    assert container.log_path == env["data"] / "logs" / "foliopdf.log"
    with container.files.make_ocr_temp(".png") as temp:
        assert temp.path.parent == env["data"] / "tmp"
    assert (env["data"] / "temp_journal.json").exists()


def test_config_file_and_packaged_defaults_are_applied(env: dict[str, Path]) -> None:
    (env["app"] / "config").mkdir()
    (env["app"] / "config" / "folio.defaults.json").write_text(
        json.dumps({"max_pages": 50, "max_images": 20}), encoding="utf-8"
    )
    env["config"].write_text(json.dumps({"max_pages": 7, "developer_email": EMAIL}), encoding="utf-8")
    container = build(env)
    assert (container.config.max_pages, container.config.max_images) == (7, 20)
    assert container.config.developer_email == EMAIL
    assert len(container.loaded_config_files) == 2


def test_relative_tesseract_paths_resolve_against_app_dir(env: dict[str, Path]) -> None:
    config = AppConfig(tesseract_path=r"third_party\tess\tesseract.exe", tessdata_dir=r"third_party\tess\tessdata")
    resolved = resolve_tesseract_paths(config, env["app"])
    assert Path(resolved.tesseract_path) == env["app"] / "third_party" / "tess" / "tesseract.exe"
    assert Path(resolved.tessdata_dir) == env["app"] / "third_party" / "tess" / "tessdata"


def test_absolute_tesseract_path_is_kept(env: dict[str, Path], tmp_path: Path) -> None:
    exe = tmp_path / "otro" / "tesseract.exe"
    resolved = resolve_tesseract_paths(AppConfig(tesseract_path=str(exe)), env["app"])
    assert Path(resolved.tesseract_path) == exe and resolved.tessdata_dir == ""


def test_bundled_tesseract_is_used_when_not_configured(env: dict[str, Path]) -> None:
    assert resolve_tesseract_paths(AppConfig(), env["app"]).tesseract_path == ""
    bundled = env["app"] / "third_party" / "tesseract" / "tesseract.exe"
    bundled.parent.mkdir(parents=True)
    bundled.write_bytes(b"MZ")
    assert Path(resolve_tesseract_paths(AppConfig(), env["app"]).tesseract_path) == bundled


# --- Línea de órdenes ------------------------------------------------------------------------------


def run(argv: list[str], env: dict[str, Path]) -> tuple[int, str]:
    out = io.StringIO()
    code = main(argv, out=out, factory=factory_for(env))
    return code, out.getvalue()


def test_version_matches_pyproject(env: dict[str, Path]) -> None:
    project = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    code, text = run(["--version"], env)
    assert code == EXIT_OK
    assert text.strip() == f"FolioPDF {__version__}" == f"FolioPDF {project['version']}"


def test_version_does_not_build_the_container(env: dict[str, Path]) -> None:
    def failing(path: Path | None) -> AppContainer:
        raise AssertionError("no debe construirse")

    out = io.StringIO()
    assert main(["--version"], out=out, factory=failing) == EXIT_OK


def test_check_without_config_file(env: dict[str, Path]) -> None:
    code, text = run(["--check"], env)
    assert code == EXIT_OK
    assert "no hay archivo; se usan los valores por defecto" in text
    assert "Envío de sugerencias por correo: no configurado" in text
    assert "OCR: no disponible: Tesseract no está instalado" in text


def test_check_with_valid_config_does_not_print_the_email(env: dict[str, Path]) -> None:
    env["config"].write_text(json.dumps({"developer_email": EMAIL}), encoding="utf-8")
    code, text = run(["--check", "--config", str(env["config"])], env)
    assert code == EXIT_OK
    assert f"leída: {env['config']}" in text
    assert "Envío de sugerencias por correo: configurado" in text
    assert EMAIL not in text


def test_check_reports_config_issues_and_fails(env: dict[str, Path]) -> None:
    env["config"].write_text(json.dumps({"max_pages": -1, "desconocido": 1}), encoding="utf-8")
    code, text = run(["--check", "--config", str(env["config"])], env)
    assert code == EXIT_CONFIG_ISSUES
    assert "campo «max_pages»" in text and "campo «desconocido»" in text


def test_check_with_invalid_json(env: dict[str, Path]) -> None:
    env["config"].write_text("{ roto", encoding="utf-8")
    code, text = run(["--check", "--config", str(env["config"])], env)
    assert code == EXIT_CONFIG_ISSUES
    assert "JSON no válido" in text


def test_check_with_ocr_available(env: dict[str, Path]) -> None:
    exe = env["app"] / "third_party" / "tesseract" / "tesseract.exe"
    (exe.parent / "tessdata").mkdir(parents=True)
    exe.write_bytes(b"MZ")
    for lang in ("spa", "eng"):
        (exe.parent / "tessdata" / f"{lang}.traineddata").write_bytes(b"d")
    env["config"].write_text(json.dumps({"tesseract_path": str(exe)}), encoding="utf-8")
    container = build(env)

    class Available:
        def check_availability(self, timeout_s: float) -> object:
            from application.ports.ocr_engine import OcrAvailability

            return OcrAvailability(available=True)

    patched = AppContainer(**{**container.__dict__, "ocr_engine": Available()})  # type: ignore[arg-type]
    out = io.StringIO()
    assert main(["--check"], out=out, factory=lambda path: patched) == EXIT_OK
    assert "OCR: disponible" in out.getvalue()


def test_start_without_ui_runs_cleanup_and_exits_with_clear_message(
    env: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    import folio_app.__main__ as entry

    monkeypatch.setattr(entry, "_missing", lambda module: True)  # simula un build sin interfaz
    tmp = env["data"] / "tmp"
    tmp.mkdir(parents=True)
    orphan = tmp / "ocr-huerfano.pdf"
    orphan.write_bytes(b"x")
    user_file = tmp / "mio.txt"
    user_file.write_bytes(b"mio")
    code, text = run([], env)
    assert code == EXIT_NO_UI
    assert "la interfaz gráfica todavía no está disponible" in text
    assert not orphan.exists() and user_file.exists()


def test_pdf_paths_from_file_association_are_accepted(
    env: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    import folio_app.__main__ as entry

    monkeypatch.setattr(entry, "_missing", lambda module: True)  # simula un build sin interfaz
    pdf = env["app"] / "doble clic ñ.pdf"
    code, text = run([str(pdf)], env)
    assert code == EXIT_NO_UI and "interfaz gráfica" in text


def test_pdf_paths_are_forwarded_to_the_ui(env: dict[str, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    import types

    import folio_app.__main__ as entry

    received: list[object] = []
    fake_ui = types.SimpleNamespace(run=lambda container, paths: received.append(paths) or 0)
    monkeypatch.setattr(entry, "_missing", lambda module: False)
    monkeypatch.setattr(entry.importlib, "import_module", lambda name: fake_ui)
    pdf = env["app"] / "a.pdf"
    code, _ = run([str(pdf)], env)
    assert code == 0 and received == [[pdf]]


# --- Carpeta de recursos en ejecutables empaquetados ---------------------------------------------


def test_application_dir_in_development_is_repo_root() -> None:
    from folio_app.bootstrap import application_dir

    assert application_dir() == REPO_ROOT


def test_application_dir_with_pyinstaller_uses_meipass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from folio_app import bootstrap

    internal = tmp_path / "FolioPDF" / "_internal"
    monkeypatch.setattr(bootstrap.sys, "frozen", True, raising=False)
    monkeypatch.setattr(bootstrap.sys, "_MEIPASS", str(internal), raising=False)
    assert bootstrap.application_dir() == internal.resolve()


def test_application_dir_with_nuitka_uses_executable_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from folio_app import bootstrap

    exe = tmp_path / "FolioPDF" / "FolioPDF.exe"
    monkeypatch.setitem(bootstrap.__dict__, "__compiled__", object())
    monkeypatch.setattr(bootstrap.sys, "executable", str(exe))
    assert bootstrap.application_dir() == exe.parent.resolve()


# --- Capas ---------------------------------------------------------------------------------------


def test_real_source_tree_respects_layers() -> None:
    assert check_tree(REPO_ROOT / "src") == []


def write_tree(root: Path, files: dict[str, str]) -> Path:
    for relative, content in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return root


def test_check_layers_accepts_bootstrap_and_rejects_other_modules(tmp_path: Path) -> None:
    root = write_tree(
        tmp_path / "src",
        {
            "folio_app/bootstrap.py": "from infrastructure.pdf.pymupdf_adapter import PyMuPdfAdapter\n",
            "folio_app/__main__.py": "from infrastructure.system.clock import SystemClock\n",
            "ui/app.py": "import infrastructure.files.atomic_file_store\n",
            "application/x.py": "from infrastructure.docx import pdf2docx_adapter\n",
        },
    )
    offenders = {(v.module, v.imported) for v in check_tree(root)}
    assert offenders == {
        ("folio_app.__main__", "infrastructure.system.clock"),
        ("ui.app", "infrastructure.files.atomic_file_store"),
        ("application.x", "infrastructure.docx"),
    }


def test_main_module_does_not_import_infrastructure() -> None:
    source = (REPO_ROOT / "src" / "folio_app" / "__main__.py").read_text(encoding="utf-8")
    assert not re.search(r"^\s*(from|import)\s+infrastructure", source, re.MULTILINE)


# --- Candado de instancia y límites de seguridad ---------------------------------------------------


def test_container_wires_the_instance_lock_and_the_pixel_caps(env: dict[str, Path]) -> None:
    from infrastructure.system.instance_lock import FileInstanceLock

    env["config"].write_text(json.dumps({"max_render_pixels": 20_000_000, "max_image_pixels": 30_000_000}), encoding="utf-8")
    container = build(env)
    assert isinstance(container.instance_lock, FileInstanceLock)
    assert container.cleanup_orphans._instances is container.instance_lock  # type: ignore[attr-defined]
    assert container.pdf_engine._max_render_pixels == 20_000_000  # type: ignore[attr-defined]
    assert container.image_converter._max_pixels == 30_000_000  # type: ignore[attr-defined]


def test_foreign_tesseract_in_config_falls_back_to_the_bundled_one(env: dict[str, Path]) -> None:
    env["config"].write_text(
        json.dumps({"tesseract_path": r"C:\Windows\System32\cmd.exe", "max_pages": 9}), encoding="utf-8"
    )
    container = build(env)
    assert container.config.max_pages == 9  # el resto del archivo se respeta
    assert container.config.tesseract_path == ""  # no hay Tesseract empaquetado en el entorno de prueba
    assert [issue.field for issue in container.config_issues] == ["tesseract_path"]


def test_running_the_app_registers_and_releases_the_instance(
    env: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    import types

    import folio_app.__main__ as entry
    from infrastructure.system.instance_lock import FileInstanceLock

    seen: dict[str, bool] = {}

    def fake_run(container: AppContainer, paths: list[Path]) -> int:
        other = FileInstanceLock(env["data"])  # otra copia de la aplicación, mientras esta corre
        seen["alone_while_running"] = other.is_only_instance()
        other.release()
        return 0

    monkeypatch.setattr(entry, "_missing", lambda module: False)
    monkeypatch.setattr(entry.importlib, "import_module", lambda name: types.SimpleNamespace(run=fake_run))
    code, _ = run([], env)
    assert code == 0 and seen["alone_while_running"] is False
    after = FileInstanceLock(env["data"])
    assert after.is_only_instance()  # al salir se liberó el registro
    after.release()