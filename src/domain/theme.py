"""Tema visual: tokens semánticos, acentos accesibles y contraste WCAG 2.1. Dominio puro.

Aquí no hay Qt, registro de Windows ni archivos. ``resolve_theme_tokens`` convierte la
preferencia de la persona (``AppearanceConfig``) y lo que informa el sistema
(``SystemAppearance``) en un ``ThemeTokens`` inmutable que la interfaz vuelca en la paleta y en
``folio.qss``. Todos los colores son ``#RRGGBB`` en mayúsculas, salvo las superposiciones, que
son ``rgba(r, g, b, a)`` con ``a`` entero de 0 a 255.
"""

from __future__ import annotations

import colorsys
import re
from dataclasses import dataclass
from functools import cache
from types import MappingProxyType
from typing import TYPE_CHECKING, Final, Literal

if TYPE_CHECKING:  # solo para anotar; importarlo en tiempo de ejecución crearía un ciclo
    from domain.config import AppearanceConfig

ThemeMode = Literal["system", "light", "dark"]
ResolvedTheme = Literal["light", "dark"]
AccentMode = Literal["default", "system", "preset", "custom"]

THEME_MODES: Final[tuple[str, ...]] = ("system", "light", "dark")
ACCENT_MODES: Final[tuple[str, ...]] = ("default", "system", "preset", "custom")

DEFAULT_ACCENT_PRESET: Final = "blue"
DEFAULT_ACCENT_HEX: Final = "#1D4ED8"

# Claves estables (se guardan en config.json). Cada acento alcanza 4.5:1 sobre las superficies
# claras de la aplicación; en tema oscuro se aclaran con ``ensure_accessible_accent``.
ACCENT_PRESETS: Final = MappingProxyType(
    {
        "blue": DEFAULT_ACCENT_HEX,
        "teal": "#115E59",
        "emerald": "#065F46",
        "violet": "#6D28D9",
        "amber": "#92400E",
        "rose": "#BE123C",
        "slate": "#475569",
    }
)

MIN_TEXT_CONTRAST: Final = 4.5
ON_ACCENT_LIGHT: Final = "#FFFFFF"
ON_ACCENT_DARK: Final = "#0F172A"

# Superficies contra las que se comprueba el acento (la más exigente donde se usa como texto).
LIGHT_ACCENT_SURFACE: Final = "#E2E8F0"
DARK_ACCENT_SURFACE: Final = "#1E293B"

_HEX_RE = re.compile(r"#[0-9A-Fa-f]{6}")
_RGBA_RE = re.compile(r"rgba\((\d{1,3}), (\d{1,3}), (\d{1,3}), (\d{1,3})\)")


@dataclass(frozen=True)
class SystemAppearance:
    """Lo que el sistema operativo informa: modo oscuro preferido y color de acento."""

    prefers_dark: bool = False
    accent_hex: str | None = None


# --- Colores y contraste WCAG 2.1 -----------------------------------------------------------


def normalize_hex(value: object) -> str | None:
    """``#RRGGBB`` en mayúsculas, o ``None`` si no es exactamente ese formato."""
    if isinstance(value, str) and _HEX_RE.fullmatch(value):
        return value.upper()
    return None


def is_valid_rgba(value: object) -> bool:
    """``rgba(r, g, b, a)`` con enteros de 0 a 255."""
    match = _RGBA_RE.fullmatch(value) if isinstance(value, str) else None
    return match is not None and all(int(part) <= 255 for part in match.groups())


def _rgb(hex_color: str) -> tuple[int, int, int]:
    normalized = normalize_hex(hex_color)
    if normalized is None:
        raise ValueError("color no válido: se esperaba #RRGGBB")
    return int(normalized[1:3], 16), int(normalized[3:5], 16), int(normalized[5:7], 16)


def _to_hex(r: float, g: float, b: float) -> str:
    def clamp(channel: float) -> int:
        return max(0, min(255, round(channel)))

    return f"#{clamp(r):02X}{clamp(g):02X}{clamp(b):02X}"


def _linear(channel: int) -> float:
    c = channel / 255
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def relative_luminance(hex_color: str) -> float:
    """Luminancia relativa WCAG 2.1 (0 = negro, 1 = blanco)."""
    r, g, b = _rgb(hex_color)
    return 0.2126 * _linear(r) + 0.7152 * _linear(g) + 0.0722 * _linear(b)


def contrast_ratio(hex_a: str, hex_b: str) -> float:
    """Relación de contraste WCAG 2.1, de 1.0 a 21.0."""
    la, lb = relative_luminance(hex_a), relative_luminance(hex_b)
    lighter, darker = max(la, lb), min(la, lb)
    return (lighter + 0.05) / (darker + 0.05)


def pick_on_accent(accent_hex: str) -> str:
    """Texto sobre el acento: blanco o ``#0F172A``, el de mayor contraste."""
    white = contrast_ratio(accent_hex, ON_ACCENT_LIGHT)
    dark = contrast_ratio(accent_hex, ON_ACCENT_DARK)
    return ON_ACCENT_LIGHT if white >= dark else ON_ACCENT_DARK


def ensure_accessible_accent(
    accent_hex: str, surface_hex: str, min_ratio: float = MIN_TEXT_CONTRAST
) -> tuple[str, bool]:
    """Ajusta suavemente la luminosidad del acento hasta alcanzar ``min_ratio`` sobre la superficie.

    Conserva el matiz y la saturación. Oscurece sobre superficies claras y aclara sobre oscuras.
    Devuelve ``(hex_ajustado, fue_ajustado)``.
    """
    accent = normalize_hex(accent_hex)
    if accent is None:
        raise ValueError("color no válido: se esperaba #RRGGBB")
    if contrast_ratio(accent, surface_hex) >= min_ratio:
        return accent, False
    r, g, b = _rgb(accent)
    hue, lightness, saturation = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
    # 0.179 es la luminancia donde blanco y negro dan el mismo contraste.
    step = -0.01 if relative_luminance(surface_hex) > 0.179 else 0.01
    candidate = accent
    for _ in range(100):
        lightness = min(1.0, max(0.0, lightness + step))
        nr, ng, nb = colorsys.hls_to_rgb(hue, lightness, saturation)
        candidate = _to_hex(nr * 255, ng * 255, nb * 255)
        if contrast_ratio(candidate, surface_hex) >= min_ratio or lightness in (0.0, 1.0):
            break
    return candidate, candidate != accent


def _mix(color: str, other: str, weight: float) -> str:
    """Mezcla ``color`` con ``other``; ``weight`` es la parte de ``other`` (0 a 1)."""
    ar, ag, ab = _rgb(color)
    br, bg, bb = _rgb(other)
    return _to_hex(
        ar + (br - ar) * weight, ag + (bg - ag) * weight, ab + (bb - ab) * weight
    )


def _rgba(hex_color: str, alpha: int) -> str:
    r, g, b = _rgb(hex_color)
    return f"rgba({r}, {g}, {b}, {alpha})"


# --- Tokens ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class ThemeTokens:
    """Colores semánticos de un tema. Cada campo de color alimenta el marcador ``@CAMPO@`` del QSS."""

    # Superficies
    window_bg: str
    surface: str
    surface_alt: str
    surface_hover: str
    ribbon_bg: str
    viewer_bg: str
    viewer_page_bg: str
    # Texto
    text_primary: str
    text_secondary: str
    text_muted: str
    text_hint: str
    text_disabled: str
    # Bordes
    border: str
    border_subtle: str
    border_strong: str
    # Acento
    accent: str
    accent_hover: str
    accent_pressed: str
    accent_soft: str
    accent_soft_pressed: str
    accent_soft_border: str
    accent_border: str
    accent_tint: str
    on_accent: str
    # Estados
    good: str
    good_bg: str
    good_bg_hover: str
    good_border: str
    warn: str
    warn_bg: str
    warn_border: str
    error: str
    error_strong: str
    error_deep: str
    error_bg: str
    error_border: str
    info: str
    info_bg: str
    info_border: str
    # Varios
    link_visited: str
    titlebar_bg: str
    titlebar_text: str
    selection_overlay: str
    drop_overlay: str
    # Metadatos
    resolved_theme: ResolvedTheme
    accent_hex: str
    accent_adjusted: bool


_LIGHT_BASE: Final = MappingProxyType(
    {
        "window_bg": "#F8FAFC",
        "surface": "#FFFFFF",
        "surface_alt": "#F1F5F9",
        "surface_hover": "#E2E8F0",
        "ribbon_bg": "#EEF2F6",
        "viewer_bg": "#E2E8F0",
        "viewer_page_bg": "#FFFFFF",
        "text_primary": "#1E293B",
        "text_secondary": "#334155",
        "text_muted": "#475569",
        "text_hint": "#64748B",
        "text_disabled": "#94A3B8",
        "border": "#CBD5E1",
        "border_subtle": "#E2E8F0",
        "border_strong": "#94A3B8",
        "good": "#166534",
        "good_bg": "#ECFDF3",
        "good_bg_hover": "#D1FADF",
        "good_border": "#86D7A5",
        "warn": "#92400E",
        "warn_bg": "#FFFBEB",
        "warn_border": "#FDE68A",
        "error": "#B42318",
        "error_strong": "#DC2626",
        "error_deep": "#991B1B",
        "error_bg": "#FEF2F2",
        "error_border": "#FECACA",
        "info": "#1E3A8A",
        "info_bg": "#EFF6FF",
        "info_border": "#BFDBFE",
        "link_visited": "#6D28D9",
        "titlebar_bg": "#FFFFFF",
        "titlebar_text": "#1A1A1A",
    }
)

_DARK_BASE: Final = MappingProxyType(
    {
        "window_bg": "#0F172A",
        "surface": "#1E293B",
        "surface_alt": "#182236",
        "surface_hover": "#334155",
        "ribbon_bg": "#111B2E",
        "viewer_bg": "#0B1220",
        "viewer_page_bg": "#1E293B",
        "text_primary": "#E2E8F0",
        "text_secondary": "#CBD5E1",
        "text_muted": "#A8B5C8",
        "text_hint": "#94A3B8",
        "text_disabled": "#64748B",
        "border": "#334155",
        "border_subtle": "#263248",
        "border_strong": "#64748B",
        "good": "#4ADE80",
        "good_bg": "#0F2A1C",
        "good_bg_hover": "#14532D",
        "good_border": "#166534",
        "warn": "#FBBF24",
        "warn_bg": "#2A2110",
        "warn_border": "#854D0E",
        "error": "#F87171",
        "error_strong": "#EF4444",
        "error_deep": "#FCA5A5",
        "error_bg": "#2D1517",
        "error_border": "#7F1D1D",
        "info": "#93C5FD",
        "info_bg": "#12223F",
        "info_border": "#1E3A8A",
        "link_visited": "#A78BFA",
        "titlebar_bg": "#0F172A",
        "titlebar_text": "#E2E8F0",
    }
)

# Familia del acento por defecto en claro: valores de la v0.2.0, para reproducirla sin cambios.
_DEFAULT_LIGHT_ACCENT_FAMILY: Final = MappingProxyType(
    {
        "accent_hover": "#1E40AF",
        "accent_pressed": "#1E3A8A",
        "accent_soft": "#E8EFFC",
        "accent_soft_pressed": "#D3E0FA",
        "accent_soft_border": "#BFD0F5",
        "accent_border": "#93AEF0",
        "accent_tint": "#EFF6FF",
    }
)


def _accent_family(theme: ResolvedTheme, accent: str) -> dict[str, str]:
    if theme == "light":
        if accent == DEFAULT_ACCENT_HEX:
            return dict(_DEFAULT_LIGHT_ACCENT_FAMILY)
        return {
            "accent_hover": _mix(accent, "#000000", 0.15),
            "accent_pressed": _mix(accent, "#000000", 0.30),
            "accent_soft": _mix(accent, "#FFFFFF", 0.91),
            "accent_soft_pressed": _mix(accent, "#FFFFFF", 0.82),
            "accent_soft_border": _mix(accent, "#FFFFFF", 0.75),
            "accent_border": _mix(accent, "#FFFFFF", 0.55),
            "accent_tint": _mix(accent, "#FFFFFF", 0.95),
        }
    base = _DARK_BASE["surface"]
    return {
        "accent_hover": _mix(accent, "#FFFFFF", 0.12),
        "accent_pressed": _mix(accent, "#000000", 0.12),
        "accent_soft": _mix(accent, base, 0.80),
        "accent_soft_pressed": _mix(accent, base, 0.65),
        "accent_soft_border": _mix(accent, base, 0.55),
        "accent_border": _mix(accent, base, 0.35),
        "accent_tint": _mix(accent, base, 0.88),
    }


def _build_tokens(theme: ResolvedTheme, requested_accent: str) -> ThemeTokens:
    base = _LIGHT_BASE if theme == "light" else _DARK_BASE
    surface = LIGHT_ACCENT_SURFACE if theme == "light" else DARK_ACCENT_SURFACE
    accent, adjusted = ensure_accessible_accent(requested_accent, surface)
    overlay_alphas = (40, 22) if theme == "light" else (70, 45)
    return ThemeTokens(
        **base,
        **_accent_family(theme, accent),
        accent=accent,
        on_accent=pick_on_accent(accent),
        selection_overlay=_rgba(accent, overlay_alphas[0]),
        drop_overlay=_rgba(accent, overlay_alphas[1]),
        resolved_theme=theme,
        accent_hex=accent,
        accent_adjusted=adjusted,
    )


@cache
def default_light_tokens() -> ThemeTokens:
    """Paleta clara de la v0.2.0 con el acento azul por defecto."""
    return _build_tokens("light", DEFAULT_ACCENT_HEX)


def _resolve_accent(appearance: AppearanceConfig, system: SystemAppearance | None) -> str:
    mode = appearance.accent_mode
    chosen: str | None = None
    if mode == "system" and system is not None:
        chosen = normalize_hex(system.accent_hex)
    elif mode == "preset":
        chosen = ACCENT_PRESETS.get(appearance.accent_preset)
    elif mode == "custom":
        chosen = normalize_hex(appearance.accent_custom)
    return chosen if chosen is not None else DEFAULT_ACCENT_HEX


def resolve_theme_tokens(
    appearance: AppearanceConfig, system: SystemAppearance | None = None
) -> ThemeTokens:
    """Tema efectivo según la preferencia y el sistema. Nunca falla: lo inválido usa el defecto."""
    if appearance.theme_mode == "dark":
        theme: ResolvedTheme = "dark"
    elif appearance.theme_mode == "light":
        theme = "light"
    else:
        theme = "dark" if system is not None and system.prefers_dark else "light"
    return _build_tokens(theme, _resolve_accent(appearance, system))
