"""Visual theme, colors, typography, and stylesheets for AURA AI."""

from __future__ import annotations


class Theme:
    # Premium black / silver foundation. Accent colours are intentionally
    # restrained so status remains readable without a neon-heavy appearance.
    BG_DARK = "#050505"
    BG_WINDOW = "#090909"
    BG_PANEL = "#111111"
    BG_PANEL_ALT = "#171717"
    BG_CARD = "#1b1b1b"
    BG_CARD_HOVER = "#242424"
    BG_INSET = "#0c0c0c"

    GLASS_BG = "rgba(24, 24, 24, 0.88)"
    GLASS_BORDER = "rgba(255, 255, 255, 0.12)"
    GLASS_BORDER_ACTIVE = "rgba(220, 220, 220, 0.42)"

    SILVER = "#d7d7d7"
    SILVER_BRIGHT = "#f4f4f4"
    SILVER_MUTED = "#8e8e8e"
    NEON_CYAN = "#d9e2e8"
    ELECTRIC_BLUE = "#b8c4cc"
    ACCENT_BLUE = "#7e8b95"
    CYBER_VIOLET = "#a8adb2"
    NEON_MAGENTA = "#c4c4c4"
    VIBRANT_PURPLE = "#9da3a8"
    
    # Status Colors
    SUCCESS_GREEN = "#10b981"
    SUCCESS_TEXT = "#34d399"
    WARNING_AMBER = "#f59e0b"
    DANGER_RED = "#ef4444"
    STOP_RED = "#dc2626"
    
    # Typography Colors
    TEXT_PRIMARY = "#f8fafc"
    TEXT_SECONDARY = "#94a3b8"
    TEXT_MUTED = "#64748b"
    TEXT_DARK = "#334155"
    
    # Bubble Colors
    USER_BUBBLE = "#303030"
    USER_BUBBLE_BORDER = "rgba(220, 220, 220, 0.24)"
    ASSISTANT_BUBBLE = "#161616"
    ASSISTANT_BUBBLE_BORDER = "rgba(255, 255, 255, 0.12)"
    
    # Fonts
    FONT_FAMILY = "Segoe UI Variable Display, Segoe UI, -apple-system, sans-serif"
    FONT_MONO = "Consolas, 'Cascadia Code', monospace"


def get_application_stylesheet() -> str:
    """Return the global QSS stylesheet for AURA AI."""
    return f"""
    QWidget {{
        font-family: {Theme.FONT_FAMILY};
        color: {Theme.TEXT_PRIMARY};
        font-size: 13px;
    }}
    
    QMainWindow {{
        background-color: {Theme.BG_WINDOW};
        border: 1px solid rgba(255, 255, 255, 0.12);
    }}
    
    QScrollArea {{
        border: none;
        background-color: transparent;
    }}
    
    QScrollBar:vertical {{
        background: transparent;
        width: 6px;
        margin: 0px;
    }}
    
    QScrollBar::handle:vertical {{
        background: rgba(255, 255, 255, 0.15);
        border-radius: 3px;
        min-height: 24px;
    }}
    
    QScrollBar::handle:vertical:hover {{
        background: rgba(56, 189, 248, 0.4);
    }}
    
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
        height: 0px;
    }}
    
    QLineEdit {{
        background-color: rgba(255, 255, 255, 0.06);
        border: 1px solid {Theme.GLASS_BORDER};
        border-radius: 12px;
        padding: 10px 16px;
        color: {Theme.TEXT_PRIMARY};
        font-size: 13px;
        selection-background-color: {Theme.ACCENT_BLUE};
    }}
    
    QLineEdit:focus {{
        border: 1px solid {Theme.SILVER};
        background-color: rgba(255, 255, 255, 0.09);
    }}
    
    QPushButton {{
        border: none;
        border-radius: 10px;
        padding: 8px 16px;
        font-weight: 500;
        background-color: {Theme.BG_CARD};
        color: {Theme.TEXT_PRIMARY};
    }}
    
    QPushButton:hover {{
        background-color: rgba(255, 255, 255, 0.12);
    }}
    
    QPushButton:pressed {{
        background-color: {Theme.BG_PANEL};
    }}
    
    QToolTip {{
        background-color: {Theme.BG_CARD};
        border: 1px solid {Theme.GLASS_BORDER_ACTIVE};
        color: {Theme.TEXT_PRIMARY};
        padding: 6px 10px;
        border-radius: 6px;
        font-size: 12px;
    }}
    """
