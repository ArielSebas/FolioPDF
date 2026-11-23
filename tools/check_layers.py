"""Verifica las dependencias entre capas de ``src/`` analizando los imports con ``ast``.

Uso: ``python tools/check_layers.py [ruta_src]``. Termina con código 1 si hay infracciones.
"""

from __future__ import annotations

import ast
import sys
from dataclasses import dataclass
from pathlib import Path

LAYERS = frozenset({"domain", "application", "infrastructure", "ui", "folio_app"})
IO_LIBRARIES = frozenset({"PySide6", "shiboken6", "fitz", "pymupdf", "PIL", "pdf2docx"})
BOOTSTRAP_MODULE = "folio_app.bootstrap"
STDLIB = frozenset(sys.stdlib_module_names)


@dataclass(frozen=True)
class Violation:
    module: str
    imported: str
    reason: str

    def __str__(self) -> str:
        return f"{self.module} importa {self.imported}: {self.reason}"


def _module_name(path: Path, src_root: Path) -> str:
    parts = list(path.relative_to(src_root).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _imported_modules(tree: ast.AST) -> list[str]:
    """Devuelve los módulos importados de forma absoluta (los relativos se ignoran)."""
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.append(node.module)
    return found


def _check_import(module: str, layer: str, imported: str) -> str | None:
    top = imported.split(".")[0]
    if top == "infrastructure" and layer != "infrastructure" and module != BOOTSTRAP_MODULE:
        return "solo folio_app/bootstrap.py puede importar infrastructure"
    if layer == "domain":
        if top in LAYERS and top != "domain":
            return f"domain no puede importar la capa {top}"
        if top in IO_LIBRARIES:
            return f"domain no puede importar la biblioteca de E/S {top}"
    elif layer == "application":
        if top not in STDLIB and top not in {"domain", "application"}:
            return "application solo importa domain y la biblioteca estándar"
    elif layer == "ui" and top == "infrastructure":
        return "ui no puede importar infrastructure"
    return None


def check_tree(src_root: Path) -> list[Violation]:
    violations: list[Violation] = []
    for path in sorted(src_root.rglob("*.py")):
        module = _module_name(path, src_root)
        layer = module.split(".")[0]
        if layer not in LAYERS:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for imported in _imported_modules(tree):
            reason = _check_import(module, layer, imported)
            if reason is not None:
                violations.append(Violation(module, imported, reason))
    return violations


def main(argv: list[str]) -> int:
    src_root = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parent.parent / "src"
    violations = check_tree(src_root)
    for violation in violations:
        print(f"VIOLACIÓN: {violation}")
    if violations:
        return 1
    print("Capas OK: sin dependencias prohibidas.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
