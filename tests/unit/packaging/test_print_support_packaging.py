"""QtPrintSupport (Ctrl+P) no debe quedar fuera de ningún paquete."""
from __future__ import annotations

import ast
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
SPEC = REPO / "packaging" / "pyinstaller" / "folio.spec"
NUITKA = REPO / "scripts" / "build_nuitka.ps1"
MODULE = "PySide6.QtPrintSupport"


def _string_list(name: str) -> list[str]:
    tree = ast.parse(SPEC.read_text(encoding="utf-8"))
    values: list[str] = []
    for node in ast.walk(tree):
        targets = []
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AugAssign):
            targets = [node.target]
        if any(isinstance(t, ast.Name) and t.id == name for t in targets):
            value = getattr(node, "value", None)
            if isinstance(value, ast.List):
                values += [e.value for e in value.elts if isinstance(e, ast.Constant)]
    return [v for v in values if isinstance(v, str)]


def test_pyinstaller_spec_does_not_exclude_qtprintsupport() -> None:
    assert not any(item.startswith(MODULE) for item in _string_list("excludes"))


def test_pyinstaller_spec_declares_qtprintsupport_as_hidden_import() -> None:
    assert MODULE in _string_list("hiddenimports")


def test_nuitka_script_does_not_exclude_qtprintsupport() -> None:
    assert "QtPrintSupport" not in NUITKA.read_text(encoding="utf-8-sig")
