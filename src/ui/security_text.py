"""Textos del resultado de proteger un PDF y de quitarle la contraseña."""
from __future__ import annotations

from domain.security import ProtectPdfResult
from ui import strings_es


def protect_summary(result: ProtectPdfResult) -> str:
    """Una línea para el panel de confirmación; menciona lo que quedó restringido."""
    text = strings_es.ProtectDialog
    restrictions: list[str] = []
    if not result.permissions.allow_print:
        restrictions.append(text.RESTRICTION_PRINT)
    if not result.permissions.allow_copy:
        restrictions.append(text.RESTRICTION_COPY)
    if not restrictions:
        return text.SUMMARY
    detail = text.SUMMARY_RESTRICTED.format(restrictions=text.RESTRICTION_JOIN.join(restrictions))
    return f"{text.SUMMARY} {detail}"
