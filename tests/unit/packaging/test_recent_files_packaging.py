from __future__ import annotations

from pathlib import Path

from folio_app.bootstrap import build_container

REPO = Path(__file__).resolve().parents[3]


def test_installer_removes_recent_history_on_uninstall() -> None:
    iss = (REPO / "packaging" / "installer" / "folio.iss").read_text(encoding="utf-8")
    assert 'Name: "{localappdata}\\{#AppName}\\recent_files.json*"' in iss


def test_container_stores_history_in_the_local_data_dir(tmp_path: Path) -> None:
    from infrastructure.logging_setup import shutdown_logging

    data = tmp_path / "datos"
    container = build_container(
        tmp_path / "config.json", app_dir=tmp_path, data_dir=data, setup_logging=False
    )
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    container.recent_files.record_opened(pdf)
    assert (data / "recent_files.json").is_file()
    assert container.recent_files.list_recent() == (pdf,)
    shutdown_logging()
