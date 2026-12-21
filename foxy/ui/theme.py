"""Premium obsidian-dark theme tokens and QSS stylesheet for Foxy Chess Analyzer."""
from __future__ import annotations

# --- Surface & elevation tokens ---
BG = "#0d1117"            # Base window canvas
SURFACE = "#141923"       # Recessed inputs, eval graph, code/PGN area
PANEL = "#1b2230"         # Elevated cards, toolbars, menus, tables
PANEL_ALT = "#1f2737"     # Subtle alternating table rows
PANEL_HOVER = "#263044"   # Interactive hover fill
PANEL_PRESSED = "#151b26" # Pressed fill

# --- Border tokens ---
BORDER = "#2a3344"        # Primary crisp hairline border
BORDER_HOVER = "#3d4b63"  # Subtle hover border
BORDER_SUBTLE = "#1e2636" # Divider / inactive border

# --- Accent tokens (warm Fox-amber) ---
ACCENT = "#f59e0b"
ACCENT_HOVER = "#fbbf24"
ACCENT_PRESSED = "#d97706"
ACCENT_TEXT = "#0d1117"

# --- Typography hierarchy ---
TEXT = "#f1f5f9"
TEXT_SECONDARY = "#cbd5e1"
MUTED = "#94a3b8"
TEXT_DIM = "#64748b"

# --- Board square colors ---
LIGHT_SQ = "#e8dcc4"
DARK_SQ = "#a47f5d"

# --- Radii tokens ---
RADIUS_SM = "6px"
RADIUS_MD = "8px"
RADIUS_LG = "10px"

STYLE = f"""
QMainWindow, QDialog, QWidget {{
    background: {BG};
    color: {TEXT};
    font-family: "Segoe UI", "Inter", "Noto Sans", sans-serif;
    font-size: 13px;
}}

/* ---- Menu bar & Menus ---- */
QMenuBar {{
    background: {SURFACE};
    border-bottom: 1px solid {BORDER_SUBTLE};
    padding: 3px 8px;
    spacing: 2px;
}}
QMenuBar::item {{
    background: transparent;
    color: {TEXT_SECONDARY};
    padding: 4px 10px;
    border-radius: {RADIUS_SM};
}}
QMenuBar::item:selected {{
    background: {PANEL_HOVER};
    color: {TEXT};
}}
QMenuBar::item:pressed {{
    background: {ACCENT};
    color: {ACCENT_TEXT};
}}

QMenu {{
    background: {PANEL};
    border: 1px solid {BORDER};
    border-radius: {RADIUS_MD};
    padding: 5px;
}}
QMenu::item {{
    padding: 6px 18px 6px 12px;
    border-radius: {RADIUS_SM};
    color: {TEXT};
}}
QMenu::item:selected {{
    background: {ACCENT};
    color: {ACCENT_TEXT};
}}
QMenu::separator {{
    height: 1px;
    background: {BORDER};
    margin: 4px 8px;
}}

/* ---- Top Toolbar ---- */
QToolBar {{
    background: {SURFACE};
    border: none;
    border-bottom: 1px solid {BORDER};
    spacing: 3px;
    padding: 5px 10px;
}}
QToolBar::separator {{
    width: 1px;
    background: {BORDER};
    margin: 4px 6px;
}}
QToolBar QToolButton {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: {RADIUS_SM};
    padding: 4px 8px;
    color: {TEXT_SECONDARY};
    font-weight: 500;
}}
QToolBar QToolButton:hover {{
    background: {PANEL};
    border-color: {BORDER_HOVER};
    color: {TEXT};
}}
QToolBar QToolButton:pressed {{
    background: {PANEL_PRESSED};
    border-color: {ACCENT};
    color: {ACCENT_HOVER};
}}
QToolBar QToolButton:checked {{
    background: {PANEL_HOVER};
    border-color: {ACCENT};
    color: {ACCENT_HOVER};
}}
QToolBar QToolButton::menu-indicator {{
    image: none;
    width: 0px;
}}

/* ---- Buttons & Inputs ---- */
QPushButton, QComboBox, QSpinBox, QDoubleSpinBox, QLineEdit {{
    background: {PANEL};
    border: 1px solid {BORDER};
    border-radius: {RADIUS_MD};
    padding: 6px 11px;
    color: {TEXT};
}}
QPushButton:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover, QLineEdit:hover {{
    background: {PANEL_HOVER};
    border-color: {BORDER_HOVER};
}}
QPushButton:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QLineEdit:focus {{
    border-color: {ACCENT};
}}
QPushButton:pressed {{
    background: {PANEL_PRESSED};
    border-color: {ACCENT};
}}
QPushButton:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QLineEdit:disabled {{
    color: {TEXT_DIM};
    background: {SURFACE};
    border-color: {BORDER_SUBTLE};
}}
QPushButton:checked {{
    background: {ACCENT};
    color: {ACCENT_TEXT};
    border-color: {ACCENT};
    font-weight: 700;
}}
QPushButton:checked:hover {{
    background: {ACCENT_HOVER};
    border-color: {ACCENT_HOVER};
}}

QPushButton#primary {{
    background: {ACCENT};
    color: {ACCENT_TEXT};
    border: 1px solid {ACCENT};
    font-weight: 700;
    padding: 7px 14px;
}}
QPushButton#primary:hover {{
    background: {ACCENT_HOVER};
    border-color: {ACCENT_HOVER};
}}
QPushButton#primary:pressed {{
    background: {ACCENT_PRESSED};
    border-color: {ACCENT_PRESSED};
}}
QPushButton#primary:disabled {{
    background: #332917;
    color: #8b7650;
    border-color: #3d311b;
}}

QPushButton#nav_btn {{
    background: {PANEL};
    border: 1px solid {BORDER};
    border-radius: {RADIUS_MD};
    padding: 6px 10px;
    font-weight: 600;
    color: {TEXT_SECONDARY};
}}
QPushButton#nav_btn:hover {{
    background: {PANEL_HOVER};
    border-color: {ACCENT};
    color: {TEXT};
}}
QPushButton#nav_btn:pressed {{
    background: {ACCENT};
    color: {ACCENT_TEXT};
}}

QComboBox::drop-down {{
    border: none;
    width: 22px;
}}
QComboBox QAbstractItemView {{
    background: {PANEL};
    color: {TEXT};
    border: 1px solid {BORDER};
    border-radius: {RADIUS_SM};
    selection-background-color: {ACCENT};
    selection-color: {ACCENT_TEXT};
    outline: none;
    padding: 3px;
}}

/* ---- CheckBox & Slider ---- */
QCheckBox {{
    spacing: 8px;
    color: {TEXT_SECONDARY};
    background: transparent;
}}
QCheckBox:hover {{
    color: {TEXT};
}}
QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid {BORDER_HOVER};
    background: {SURFACE};
}}
QCheckBox::indicator:hover {{
    border-color: {ACCENT};
}}
QCheckBox::indicator:checked {{
    background: {ACCENT};
    border-color: {ACCENT};
}}

QSlider::groove:horizontal {{
    height: 6px;
    background: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 3px;
}}
QSlider::sub-page:horizontal {{
    background: {ACCENT};
    border-radius: 3px;
}}
QSlider::handle:horizontal {{
    background: {TEXT};
    border: 2px solid {ACCENT};
    width: 14px;
    height: 14px;
    margin: -5px 0;
    border-radius: 8px;
}}
QSlider::handle:horizontal:hover {{
    background: {ACCENT_HOVER};
    border-color: {ACCENT_HOVER};
}}
QSlider::handle:horizontal:disabled {{
    background: {TEXT_DIM};
    border-color: {BORDER};
}}

/* ---- Text Area ---- */
QPlainTextEdit {{
    background: {SURFACE};
    color: {TEXT};
    border: 1px solid {BORDER};
    border-radius: {RADIUS_MD};
    padding: 10px;
    font-family: "Cascadia Mono", Consolas, "JetBrains Mono", monospace;
    font-size: 12px;
    selection-background-color: {ACCENT};
    selection-color: {ACCENT_TEXT};
}}
QPlainTextEdit:hover {{ border-color: {BORDER_HOVER}; }}
QPlainTextEdit:focus {{ border-color: {ACCENT}; }}

/* ---- Tabs ---- */
QTabWidget::pane {{
    border: none;
    margin-top: 4px;
}}
QTabBar::tab {{
    background: transparent;
    color: {MUTED};
    padding: 7px 14px;
    margin-right: 4px;
    border-bottom: 2px solid transparent;
    font-weight: 600;
}}
QTabBar::tab:hover {{
    color: {TEXT};
    background: {SURFACE};
    border-top-left-radius: {RADIUS_SM};
    border-top-right-radius: {RADIUS_SM};
}}
QTabBar::tab:selected {{
    color: {TEXT};
    border-bottom: 2px solid {ACCENT};
}}

/* ---- Progress Bar ---- */
QProgressBar {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: {RADIUS_SM};
    text-align: center;
    height: 14px;
    font-size: 11px;
    color: {ACCENT_TEXT};
    font-weight: 700;
}}
QProgressBar::chunk {{
    background: {ACCENT};
    border-radius: 5px;
}}

/* ---- Tables ---- */
QTableWidget {{
    background: {PANEL};
    alternate-background-color: {PANEL_ALT};
    gridline-color: transparent;
    border: 1px solid {BORDER};
    border-radius: {RADIUS_LG};
    selection-background-color: {ACCENT};
    selection-color: {ACCENT_TEXT};
    outline: none;
}}
QTableWidget::item {{
    padding: 4px 8px;
    border-radius: 4px;
}}
QTableWidget::item:hover {{
    background: {PANEL_HOVER};
    color: {TEXT};
}}
QTableWidget::item:selected {{
    background: {ACCENT};
    color: {ACCENT_TEXT};
    font-weight: 700;
}}
QHeaderView::section {{
    background: {SURFACE};
    color: {MUTED};
    border: none;
    border-bottom: 1px solid {BORDER};
    padding: 6px 8px;
    font-weight: 600;
    font-size: 12px;
}}

/* ---- Labels & Cards ---- */
QLabel {{ background: transparent; }}
QLabel#muted {{ color: {MUTED}; font-size: 12px; }}
QLabel#dim {{ color: {TEXT_DIM}; font-size: 11px; }}
QLabel#title {{ font-size: 15px; font-weight: 700; color: {TEXT}; }}
QLabel#section {{
    font-size: 11px;
    font-weight: 700;
    color: {ACCENT_HOVER};
    letter-spacing: 0.6px;
    padding-top: 4px;
}}

QFrame#card {{
    background: {PANEL};
    border: 1px solid {BORDER};
    border-radius: {RADIUS_LG};
}}
QFrame#card:hover {{
    border-color: {BORDER_HOVER};
}}
QFrame#card_subtle {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: {RADIUS_MD};
}}

QScrollArea {{
    background: transparent;
    border: none;
}}

/* ---- Splitter, Tooltip, StatusBar, Scrollbars ---- */
QSplitter::handle {{
    background: transparent;
}}
QSplitter::handle:hover {{
    background: {ACCENT};
    border-radius: 2px;
}}

QToolTip {{
    background: {SURFACE};
    color: {TEXT};
    border: 1px solid {ACCENT};
    border-radius: {RADIUS_SM};
    padding: 5px 9px;
    font-size: 12px;
}}

QStatusBar {{
    background: {SURFACE};
    color: {MUTED};
    border-top: 1px solid {BORDER};
    font-size: 12px;
}}

QScrollBar:vertical {{
    background: transparent;
    width: 8px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: #334155;
    border-radius: 4px;
    min-height: 24px;
}}
QScrollBar::handle:vertical:hover {{
    background: #475569;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 8px;
    margin: 2px;
}}
QScrollBar::handle:horizontal {{
    background: #334155;
    border-radius: 4px;
    min-width: 24px;
}}
QScrollBar::handle:horizontal:hover {{
    background: #475569;
}}
QScrollBar::add-line, QScrollBar::sub-line {{
    width: 0;
    height: 0;
}}
"""
