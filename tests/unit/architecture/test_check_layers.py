from __future__ import annotations

from pathlib import Path

import pytest

from tools.check_layers import check_tree, main


def _write(root: Path, files: dict[str, str]) -> Path:
    for rel, content in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return root


def test_valid_tree_has_no_violations(tmp_path: Path) -> None:
    root = _write(
        tmp_path,
        {
            "domain/a.py": "import re\nfrom pydantic import BaseModel\n",
            "application/b.py": "import os\nfrom domain.a import x\n",
            "ui/c.py": "from PySide6 import QtWidgets\nfrom application.b import y\n",
            "infrastructure/d.py": "import fitz\nfrom application.b import y\n",
            "folio_app/bootstrap.py": "from infrastructure.d import z\n",
        },
    )
    assert check_tree(root) == []


@pytest.mark.parametrize(
    "layer_file,statement,imported",
    [
        ("domain/a.py", "import application.x", "application.x"),
        ("domain/a.py", "from infrastructure import x", "infrastructure"),
        ("domain/a.py", "from ui import x", "ui"),
        ("domain/a.py", "import PySide6", "PySide6"),
        ("domain/a.py", "import fitz", "fitz"),
        ("domain/a.py", "from PIL import Image", "PIL"),
        ("domain/a.py", "import pdf2docx", "pdf2docx"),
        ("application/a.py", "import pydantic", "pydantic"),
        ("application/a.py", "from ui import x", "ui"),
        ("application/a.py", "from infrastructure import x", "infrastructure"),
        ("ui/a.py", "from infrastructure.d import z", "infrastructure.d"),
        ("folio_app/other.py", "from infrastructure.d import z", "infrastructure.d"),
    ],
)
def test_forbidden_imports_are_reported(
    tmp_path: Path, layer_file: str, statement: str, imported: str
) -> None:
    root = _write(tmp_path, {layer_file: statement + "\n"})
    violations = check_tree(root)
    assert len(violations) == 1
    assert violations[0].imported == imported
    assert violations[0].module == layer_file.removesuffix(".py").replace("/", ".")


def test_main_reports_module_and_imported_and_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _write(tmp_path, {"domain/bad.py": "import fitz\n"})
    assert main(["check_layers", str(root)]) == 1
    out = capsys.readouterr().out
    assert "domain.bad" in out
    assert "fitz" in out


def test_main_succeeds_on_valid_tree(tmp_path: Path) -> None:
    root = _write(tmp_path, {"domain/ok.py": "import re\n"})
    assert main(["check_layers", str(root)]) == 0
