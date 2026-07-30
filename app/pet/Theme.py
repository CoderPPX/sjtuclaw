"""Central design system for the desktop pet UI.

Translates the project's web ("nocturne") design language into Qt primitives:
a shared colour palette, IBM Plex font stack, a global widget stylesheet, a
GitHub-flavoured Markdown -> HTML converter (matching the web GUI's ``marked``
gfm+breaks behaviour), plus small helpers for soft shadows and spring easing.

Two palettes ship: ``light`` (the default) and ``nocturne`` (dark). The active
palette is selected with :func:`setTheme`, which rebinds the module-level colour
constants. Callers that import the constants by name (e.g.
``from app.pet.Theme import TEXT``) see whichever palette was active at import
time, so :func:`setTheme` must run *before* the pet widgets are imported - the
``app.pet`` entry point does this. Theme changes apply on next launch.

The pet is its own process with its own ``QApplication``, so the global
stylesheet is applied there without touching the web GUI. Everything here is
pure (no widget state) so it can be reused by the chat panel, settings dialog
and window chrome alike.
"""

from __future__ import annotations

from PyQt6.QtCore import QEasingCurve, Qt
from PyQt6.QtGui import QColor, QFont
from PyQt6.QtWidgets import QGraphicsDropShadowEffect

# ── Palettes ─────────────────────────────────────────────────────────────────
# Each palette maps the public colour-constant name -> value. ``setTheme``
# rebinds these as module globals. RGB tuples feed the painted glows / hairlines
# in ChatBubble (Qt needs components, not a css() string, for QColor(r,g,b,a)).

_LIGHT: dict[str, object] = {
    "CANVAS": "#eef1f0",            # app / dialog background
    "CANVAS_ALT": "#fbfcfb",        # chat card fill
    "SHELL": "rgba(22, 32, 29, 0.04)",
    "SURFACE": "#ffffff",
    "SURFACE_RAISED": "#f5f7f6",
    "SURFACE_SOFT": "#e7ebea",
    "TEXT": "#16201d",
    "TEXT_SOFT": "#51615b",
    "TEXT_FAINT": "#8c9893",
    "HAIRLINE": "rgba(22, 32, 29, 0.10)",
    "ACCENT": "#1f9e74",            # deeper mint for contrast on light
    "ACCENT_STRONG": "#178063",
    "ACCENT_SOFT": "rgba(31, 158, 116, 0.12)",
    "ACCENT_INK": "#ffffff",        # text on the accent button
    "DANGER": "#c0442f",
    "DANGER_SOFT": "rgba(192, 68, 47, 0.10)",
    "ASST_BUBBLE": "#ffffff",
    "ASST_BORDER": "rgba(22, 32, 29, 0.08)",
    "USER_BUBBLE": "#e6f4ee",
    "USER_BORDER": "rgba(31, 158, 116, 0.28)",
    "ERROR_BUBBLE": "#fdeae6",
    "ERROR_BORDER": "rgba(192, 68, 47, 0.28)",
    "ACCENT_RGB": (31, 158, 116),
    "GLOW_RGB": (109, 97, 178),     # indigo secondary glow (subtle on light)
    "INK_RGB": (22, 32, 29),        # for hairline paint
}

_NOCTURNE: dict[str, object] = {
    "CANVAS": "#090c0c",
    "CANVAS_ALT": "#0d1110",
    "SHELL": "rgba(255, 255, 255, 0.035)",
    "SURFACE": "#121716",
    "SURFACE_RAISED": "#171d1b",
    "SURFACE_SOFT": "#1d2421",
    "TEXT": "#edf4f0",
    "TEXT_SOFT": "#a8b4ae",
    "TEXT_FAINT": "#6e7c75",
    "HAIRLINE": "rgba(237, 244, 240, 0.095)",
    "ACCENT": "#a4e8cb",
    "ACCENT_STRONG": "#c5f5df",
    "ACCENT_SOFT": "rgba(164, 232, 203, 0.11)",
    "ACCENT_INK": "#10261c",
    "DANGER": "#f09785",
    "DANGER_SOFT": "rgba(240, 151, 133, 0.12)",
    "ASST_BUBBLE": "#141a18",
    "ASST_BORDER": "rgba(237, 244, 240, 0.08)",
    "USER_BUBBLE": "#18241f",
    "USER_BORDER": "rgba(164, 232, 203, 0.30)",
    "ERROR_BUBBLE": "#241715",
    "ERROR_BORDER": "rgba(240, 151, 133, 0.35)",
    "ACCENT_RGB": (164, 232, 203),
    "GLOW_RGB": (109, 97, 178),
    "INK_RGB": (237, 244, 240),
}

_PALETTES: dict[str, dict[str, object]] = {"light": _LIGHT, "nocturne": _NOCTURNE}
_active_theme: str = "light"


def _applyPalette(name: str) -> None:
    for key, value in _PALETTES[name].items():
        globals()[key] = value


_applyPalette(_active_theme)


def setTheme(name: str) -> str:
    """Switch the active palette (rebinds the colour constants).

    Unknown names fall back to ``light``. Returns the resolved theme name.
    Must run before pet widgets are imported so their ``from Theme import ...``
    bindings pick up the chosen palette; theme changes apply on next launch.
    """
    global _active_theme
    _active_theme = name if name in _PALETTES else "light"
    _applyPalette(_active_theme)
    return _active_theme


def availableThemes() -> list[str]:
    return list(_PALETTES)


def currentTheme() -> str:
    return _active_theme


# ── Typography ───────────────────────────────────────────────────────────────
# IBM Plex is installed system-wide on this host and matches the web GUI's
# brand font; it is intentionally not one of the skill's banned faces.
FONT_SANS = "IBM Plex Sans"
FONT_MONO = "IBM Plex Mono"
FONT_SERIF = "IBM Plex Serif"
FONT_CJK = "Noto Sans CJK SC"  # Qt auto-substitutes CJK glyphs missing from Plex


def appFont() -> QFont:
    """Application-wide base font (Plex Sans with a CJK fallback family)."""
    f = QFont(FONT_SANS)
    f.setFamilies([FONT_SANS, FONT_CJK, "Noto Sans", "DejaVu Sans"])
    f.setPointSize(10)
    f.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    return f


def displayFont(pointSize: int = 15, weight: QFont.Weight = QFont.Weight.DemiBold) -> QFont:
    f = QFont(FONT_SERIF)
    f.setFamilies([FONT_SERIF, FONT_SANS, FONT_CJK])
    f.setPointSize(pointSize)
    f.setWeight(weight)
    return f


# ── Motion (spring physics, never linear / plain ease-in-out) ─────────────────
EASE_OUT = QEasingCurve.Type.OutCubic              # ~ cubic-bezier(0.32, 0.72, 0, 1)
EASE_OUT_EXPO = QEasingCurve.Type.OutExpo          # decisive settle
EASE_INOUT_QUINT = QEasingCurve.Type.InOutQuint    # heavy, cinematic


def softShadow(blur: int = 40, y: int = 14, alpha: int = 115, color: str = "#000000") -> QGraphicsDropShadowEffect:
    """A diffused ambient drop shadow for floating cards/islands."""
    eff = QGraphicsDropShadowEffect()
    c = QColor(color)
    c.setAlpha(alpha)
    eff.setBlurRadius(blur)
    eff.setOffset(0, y)
    eff.setColor(c)
    return eff


def innerShadow(blur: int = 18, y: int = 2, alpha: int = 90) -> QGraphicsDropShadowEffect:
    """Tighter, lighter shadow used for nested bezel cores."""
    return softShadow(blur=blur, y=y, alpha=alpha)


# ── Markdown ─────────────────────────────────────────────────────────────────
def markdownToHtml(md: str) -> str:
    """Render GFM markdown to HTML.

    Mirrors the web GUI (``marked`` with ``gfm: true, breaks: true``): fenced
    code, tables, sane lists, and hard-wrapped newlines. Falls back to Qt's
    built-in CommonMark renderer if the ``markdown`` package is ever missing.
    """
    if not md:
        return ""
    try:
        import markdown as _md  # type: ignore

        engine = _md.Markdown(
            extensions=["fenced_code", "tables", "sane_lists", "nl2br"],
            output_format="html5",
        )
        return engine.convert(md)
    except Exception:
        # Last-resort: escape and wrap in a paragraph so nothing renders raw.
        import html as _html

        return f"<p>{_html.escape(md).replace(chr(10), '<br/>')}</p>"


def documentStyleSheet() -> str:
    """CSS for ``QTextDocument.setDefaultStyleSheet`` inside message bubbles.

    Qt's rich-text CSS is a small subset (no border-radius, limited box model),
    so this styles block/inline elements only -- the rounded bubble itself is a
    real widget painted by the message card.
    """
    return f"""
        body {{ color: {TEXT}; font-family: '{FONT_SANS}', '{FONT_CJK}'; font-size: 14px; line-height: 160%; }}
        p {{ margin: 0 0 8px 0; }}
        h1 {{ color: {ACCENT_STRONG}; font-size: 19px; font-weight: 600; margin: 14px 0 8px 0; letter-spacing: .2px; }}
        h2 {{ color: {ACCENT_STRONG}; font-size: 16px; font-weight: 600; margin: 12px 0 6px 0; }}
        h3 {{ color: {TEXT}; font-size: 15px; font-weight: 600; margin: 10px 0 5px 0; }}
        strong {{ color: {ACCENT_STRONG}; font-weight: 600; }}
        em {{ color: {TEXT_SOFT}; }}
        a {{ color: {ACCENT}; text-decoration: none; }}
        code {{
            font-family: '{FONT_MONO}'; font-size: 13px;
            color: {ACCENT_STRONG}; background-color: {SURFACE_SOFT};
            padding: 1px 5px; border-radius: 4px;
        }}
        pre {{
            font-family: '{FONT_MONO}'; font-size: 12.5px;
            color: {TEXT}; background-color: {SURFACE_SOFT};
            border-left: 3px solid {ACCENT};
            margin: 8px 0; padding: 10px 12px;
            white-space: pre-wrap;
        }}
        pre code {{ color: {TEXT}; background: transparent; padding: 0; }}
        blockquote {{
            color: {TEXT_SOFT}; border-left: 3px solid {HAIRLINE};
            margin: 8px 0; padding: 2px 0 2px 12px;
        }}
        ul, ol {{ margin: 4px 0 8px 0; padding-left: 20px; }}
        li {{ margin: 2px 0; }}
        hr {{ border: none; border-top: 1px solid {HAIRLINE}; margin: 12px 0; }}
        table {{ border-collapse: collapse; margin: 8px 0; }}
        th, td {{ border: 1px solid {HAIRLINE}; padding: 4px 8px; }}
        th {{ color: {ACCENT_STRONG}; background-color: {SURFACE_SOFT}; }}
        img {{ max-width: 100%; }}
    """


# ── Global widget stylesheet ─────────────────────────────────────────────────
def globalQss() -> str:
    """Application-wide QSS: buttons, inputs, tabs, scrollbars, menus, etc.

    Uses the active palette tokens and custom cubic-bezier-like transitions
    (Qt QSS only animates on state change, but the curves are expressed via the
    ``AnimationDuration``/colors so the haptic feel carries through).
    """
    return f"""
        QWidget {{
            color: {TEXT}; background: transparent;
            font-family: '{FONT_SANS}', '{FONT_CJK}';
        }}
        QDialog, QMainWindow {{ background: {CANVAS}; }}
        QDialog {{ border-radius: 18px; }}
        QToolTip {{
            background: {SURFACE_RAISED}; color: {TEXT};
            border: 1px solid {HAIRLINE}; border-radius: 8px; padding: 6px 10px;
        }}

        /* ── Buttons: pill primaries with nested-icon readiness ── */
        QPushButton {{
            color: {TEXT_SOFT}; background: {SURFACE_RAISED};
            border: 1px solid {HAIRLINE}; border-radius: 12px;
            padding: 8px 16px; font-size: 13px;
        }}
        QPushButton:hover {{ color: {TEXT}; background: {SURFACE_SOFT}; border-color: rgba(164,232,203,0.18); }}
        QPushButton:pressed {{ background: {SURFACE}; padding-top: 9px; padding-bottom: 7px; }}
        QPushButton:disabled {{ color: {TEXT_FAINT}; background: {SURFACE}; }}

        QPushButton#primaryBtn {{
            color: {ACCENT_INK}; background: {ACCENT};
            border: none; border-radius: 14px; padding: 9px 18px;
            font-weight: 600; font-size: 13px;
        }}
        QPushButton#primaryBtn:hover {{ background: {ACCENT_STRONG}; }}
        QPushButton#primaryBtn:pressed {{ background: #8fd6b3; padding-top: 10px; padding-bottom: 8px; }}
        QPushButton#primaryBtn:disabled {{ color: {TEXT_FAINT}; background: {SURFACE_SOFT}; }}

        QPushButton#ghostBtn {{
            color: {TEXT_SOFT}; background: transparent; border: 1px solid {HAIRLINE};
            border-radius: 14px; padding: 8px 16px;
        }}
        QPushButton#ghostBtn:hover {{ color: {TEXT}; background: {SURFACE}; }}

        QPushButton#iconBtn {{
            color: {TEXT_SOFT}; background: transparent; border: none;
            border-radius: 14px; padding: 6px;
        }}
        QPushButton#iconBtn:hover {{ color: {TEXT}; background: {SURFACE_SOFT}; }}

        /* ── Inputs ── */
        QPlainTextEdit, QTextEdit, QLineEdit, QSpinBox, QComboBox {{
            background: {SURFACE}; color: {TEXT};
            border: 1px solid {HAIRLINE}; border-radius: 12px; padding: 8px 10px;
            selection-background-color: rgba(164,232,203,0.22); selection-color: {TEXT};
        }}
        QPlainTextEdit:focus, QTextEdit:focus, QLineEdit:focus, QComboBox:focus {{
            border-color: rgba(164,232,203,0.40);
        }}
        QComboBox::drop-down {{ border: none; width: 22px; }}
        QComboBox::down-arrow {{ image: none; width: 0; height: 0; }}
        QComboBox QAbstractItemView {{
            background: {SURFACE_RAISED}; border: 1px solid {HAIRLINE}; border-radius: 10px;
            padding: 4px; selection-background-color: {ACCENT_SOFT}; outline: none;
        }}

        /* ── Checkboxes / sliders / spinbox ── */
        QCheckBox {{ color: {TEXT_SOFT}; spacing: 8px; padding: 2px 0; }}
        QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 5px; border: 1px solid {HAIRLINE}; background: {SURFACE}; }}
        QCheckBox::indicator:hover {{ border-color: rgba(164,232,203,0.40); }}
        QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}
        QSlider::groove:horizontal {{ height: 4px; border-radius: 2px; background: {SURFACE_SOFT}; }}
        QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}
        QSlider::handle:horizontal {{ width: 16px; height: 16px; margin: -6px 0; border-radius: 8px; background: {ACCENT_STRONG}; border: 2px solid {ACCENT_INK}; }}
        QSlider::handle:horizontal:hover {{ background: {ACCENT}; }}

        /* ── Tabs (settings) ── */
        QTabWidget::pane {{ border: 1px solid {HAIRLINE}; border-radius: 16px; top: -1px; background: {SURFACE}; }}
        QTabBar::tab {{
            color: {TEXT_FAINT}; background: transparent;
            border: 1px solid transparent; border-radius: 11px;
            padding: 7px 16px; margin: 0 2px;
        }}
        QTabBar::tab:hover {{ color: {TEXT_SOFT}; }}
        QTabBar::tab:selected {{ color: {ACCENT_STRONG}; background: {SURFACE_RAISED}; border-color: {HAIRLINE}; }}
        QTabBar::tab:selected:!first {{ border-left-color: {HAIRLINE}; }}

        /* ── Scrollbars: thin, ghostly ── */
        QScrollBar:vertical {{ background: transparent; width: 8px; margin: 4px 2px; }}
        QScrollBar::handle:vertical {{ background: rgba(237,244,240,0.12); border-radius: 4px; min-height: 28px; }}
        QScrollBar::handle:vertical:hover {{ background: rgba(237,244,240,0.22); }}
        QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
        QScrollBar:horizontal {{ height: 0; }}

        /* ── Menus (pet right-click / tray) ── */
        QMenu {{ background: {SURFACE_RAISED}; border: 1px solid {HAIRLINE}; border-radius: 12px; padding: 6px; }}
        QMenu::item {{ color: {TEXT_SOFT}; padding: 6px 22px 6px 14px; border-radius: 8px; margin: 1px 4px; }}
        QMenu::item:selected {{ background: {ACCENT_SOFT}; color: {ACCENT_STRONG}; }}
        QMenu::separator {{ height: 1px; background: {HAIRLINE}; margin: 5px 10px; }}

        QLabel#eyebrow {{ color: {TEXT_FAINT}; font-size: 10px; letter-spacing: 2px; }}
        QLabel#sectionTitle {{ color: {TEXT}; font-size: 13px; font-weight: 600; }}
        QLabel#hint {{ color: {TEXT_FAINT}; font-size: 11px; }}
        QFrame#cardShell {{ background: {SHELL}; border: 1px solid {HAIRLINE}; border-radius: 20px; }}
        QFrame#cardCore {{ background: {SURFACE}; border-radius: 16px; }}
        QFrame#headerPill {{ background: {SURFACE_RAISED}; border: 1px solid {HAIRLINE}; border-radius: 16px; }}
        QFrame#composer {{ background: {SURFACE}; border: 1px solid {HAIRLINE}; border-radius: 16px; }}
        QLabel#statusPill {{ color: {TEXT_FAINT}; background: {SURFACE}; border: 1px solid {HAIRLINE}; border-radius: 10px; padding: 3px 10px; font-size: 11px; }}
        QLabel#statusPill[state="busy"] {{ color: {ACCENT_STRONG}; background: rgba(164,232,203,0.12); border: 1px solid rgba(164,232,203,0.25); }}
        QSizeGrip {{ background: transparent; }}
    """
