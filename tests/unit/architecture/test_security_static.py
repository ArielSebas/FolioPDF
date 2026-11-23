"""Pruebas estáticas de seguridad y privacidad sobre ``src/`` (27.4).

- Ningún secreto incrustado: contraseñas SMTP, URLs de webhooks, claves o tokens.
- Ninguna importación de módulos de red, salvo la lista explícita ``NETWORK_ALLOWLIST``
  (vacía: FolioPDF es 100 % local y el correo se abre con ``mailto:`` vía el sistema).
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[3] / "src"

SECRET_PATTERNS: dict[str, re.Pattern[str]] = {
    "asignación de contraseña, clave o token": re.compile(
        r"(?i)\b\w*(password|passwd|pwd|secret|api[_-]?key|access[_-]?key|token|smtp[_-]?pass)\w*"
        r"\s*[:=]\s*(str\s*=\s*)?[rbuf]?['\"](?!(?-i:[A-Z0-9_]+)['\"])[^'\"\s]{4,}['\"]"  # no códigos de enum
    ),
    "URL de webhook": re.compile(
        r"(?i)(discord(app)?\.com/api/webhooks|hooks\.slack\.com|webhook\.office\.com|/webhooks?/\w)"
    ),
    "servidor SMTP": re.compile(r"(?i)\bsmtp\.[a-z0-9-]+\.[a-z]{2,}"),
    "clave de AWS": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "token de GitHub": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b"),
    "token de Slack": re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    "clave privada": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "JWT": re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
    "URL con credenciales": re.compile(r"(?i)\b[a-z][a-z0-9+.-]*://[^/\s:@'\"]+:[^/\s@'\"]+@"),
}

NETWORK_MODULES = frozenset(
    {
        "socket",
        "ssl",
        "smtplib",
        "ftplib",
        "poplib",
        "imaplib",
        "telnetlib",
        "xmlrpc",
        "http",
        "urllib.request",
        "requests",
        "httpx",
        "aiohttp",
        "urllib3",
        "websocket",
        "websockets",
        "asyncio",
    }
)

# Módulo -> justificación. Añadir una entrada exige explicar por qué es necesaria la red.
NETWORK_ALLOWLIST: dict[str, str] = {}


def source_files() -> list[Path]:
    return sorted(SRC.rglob("*.py"))


def imported_modules(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.append(node.module)
            found.extend(f"{node.module}.{alias.name}" for alias in node.names)
    return found


def is_network(module: str) -> bool:
    return any(module == name or module.startswith(name + ".") for name in NETWORK_MODULES)


def test_source_tree_is_not_empty() -> None:
    assert len(source_files()) > 20


def test_no_hardcoded_secrets_in_src() -> None:
    hits = [
        f"{path.relative_to(SRC)}:{number}: {label}"
        for path in source_files()
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1)
        for label, pattern in SECRET_PATTERNS.items()
        if pattern.search(line)
    ]
    assert hits == []


def test_no_network_imports_in_src() -> None:
    hits = [
        f"{path.relative_to(SRC)}: {module}"
        for path in source_files()
        for module in imported_modules(path)
        if is_network(module) and module not in NETWORK_ALLOWLIST
    ]
    assert hits == []


def test_allowlist_entries_are_justified() -> None:
    assert all(reason.strip() for reason in NETWORK_ALLOWLIST.values())


def test_no_shell_true_in_src() -> None:
    """Ninguna llamada pasa ``shell=True`` (se analiza el AST: la documentación no cuenta)."""
    hits: list[str] = []
    for path in source_files():
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                for keyword in node.keywords:
                    if keyword.arg == "shell" and not (
                        isinstance(keyword.value, ast.Constant) and keyword.value.value is False
                    ):
                        hits.append(f"{path.relative_to(SRC)}:{node.lineno}")
    assert hits == []


@pytest.mark.parametrize(
    "line",
    [
        'SMTP_PASSWORD = "hunter2!"',
        "api_key: str = 'abcd1234efgh'",
        'url = "https://discord.com/api/webhooks/123/abc"',
        'host = "smtp.gmail.com"',
        'key = "AKIAABCDEFGHIJKLMNOP"',
        'u = "ftp://usuario:clave@servidor/x"',
    ],
)
def test_secret_patterns_detect_typical_leaks(line: str) -> None:
    assert any(pattern.search(line) for pattern in SECRET_PATTERNS.values())


@pytest.mark.parametrize(
    "line",
    [
        "needs_password: bool",
        "raise PasswordProtectedError(path.name)",
        'TOKEN_DOC = "Token de cancelación"',
        'PASSWORD_PROTECTED = "PASSWORD_PROTECTED"',
        "token.raise_if_cancelled()",
        'url = f"mailto:{to}?subject={subject}"',
    ],
)
def test_secret_patterns_ignore_ordinary_code(line: str) -> None:
    assert not any(pattern.search(line) for pattern in SECRET_PATTERNS.values())


@pytest.mark.parametrize(
    ("module", "expected"),
    [
        ("socket", True),
        ("urllib.request", True),
        ("http.client", True),
        ("requests", True),
        ("urllib.parse", False),
        ("urllib", False),
        ("subprocess", False),
        ("socketserver", False),
    ],
)
def test_network_module_detection(module: str, expected: bool) -> None:
    assert is_network(module) is expected
