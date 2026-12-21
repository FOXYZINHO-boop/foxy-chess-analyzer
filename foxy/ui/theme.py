"""Tema escuro premium e cores da identidade Foxy."""
ACCENT = "#f28c28"
ACCENT_HOVER = "#ff9f43"
BG = "#14161a"
PANEL = "#1e2026"
SURFACE = "#15171c"
BORDER = "#2d313b"
BORDER_HOVER = "#3e4352"
TEXT = "#e8eaef"
MUTED = "#9298a6"
LIGHT_SQ = "#ecdab9"
DARK_SQ = "#ae8a68"

STYLE = f"""
QMainWindow, QWidget {{ background: {BG}; color: {TEXT}; font-size: 13px; }}
QMenuBar {{ background: {PANEL}; border-bottom: 1px solid {BORDER}; padding: 2px 6px; }}
QMenuBar::item {{ padding: 4px 10px; border-radius: 5px; }}
QMenuBar::item:selected, QMenu::item:selected {{ background: {ACCENT}; color: #111; }}
QMenu {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 6px; padding: 4px; }}
QToolBar {{ background: {PANEL}; border: none; border-bottom: 1px solid {BORDER}; spacing: 6px; padding: 6px 10px; }}
QToolBar QToolButton {{
    background: transparent; border: 1px solid transparent; border-radius: 7px;
    padding: 5px 10px; color: #d4d8e2; font-weight: 500;
}}
QToolBar QToolButton:hover {{ background: #292d36; border-color: {BORDER_HOVER}; color: #ffffff; }}
QToolBar QToolButton:pressed {{ background: {ACCENT}; color: #111; border-color: {ACCENT}; }}

QPushButton, QComboBox, QSpinBox, QDoubleSpinBox, QLineEdit {{
    background: #272a33; border: 1px solid {BORDER}; border-radius: 7px; padding: 6px 11px; color: {TEXT};
}}
QPushButton:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover, QLineEdit:hover {{
    background: #303440; border-color: {ACCENT};
}}
QPushButton:pressed {{ background: #1c1e25; }}
QPushButton:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{
    color: {MUTED}; background: #202228; border-color: #262932;
}}
QPushButton:checked {{ background: {ACCENT}; color: #111; border-color: {ACCENT}; font-weight: 700; }}
QPushButton:checked:hover {{ background: {ACCENT_HOVER}; border-color: {ACCENT_HOVER}; }}

QPushButton#primary {{
    background: {ACCENT}; color: #141518; border: 1px solid {ACCENT}; font-weight: 700;
}}
QPushButton#primary:hover {{ background: {ACCENT_HOVER}; border-color: {ACCENT_HOVER}; }}
QPushButton#primary:pressed {{ background: #d97a1e; }}
QPushButton#primary:disabled {{ background: #3c3024; color: #8c8278; border-color: #3c3024; }}

QPlainTextEdit {{
    background: {SURFACE}; color: {TEXT}; border: 1px solid {BORDER}; border-radius: 8px;
    padding: 8px; font-family: Consolas, "Cascadia Mono", monospace; font-size: 12px;
}}
QPlainTextEdit:hover {{ border-color: {BORDER_HOVER}; }}
QPlainTextEdit:focus {{ border-color: {ACCENT}; }}

QTabWidget::pane {{ border: none; margin-top: 4px; }}
QTabBar::tab {{
    background: transparent; color: {MUTED}; padding: 7px 14px; margin-right: 4px;
    border-bottom: 2px solid transparent; font-weight: 600;
}}
QTabBar::tab:hover {{ color: #ffffff; background: #1e2026; border-top-left-radius: 6px; border-top-right-radius: 6px; }}
QTabBar::tab:selected {{ color: #ffffff; border-bottom: 2px solid {ACCENT}; }}

QProgressBar {{
    background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 6px;
    text-align: center; height: 14px; font-size: 11px; color: #111; font-weight: 700;
}}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 5px; }}

QTableWidget {{
    background: {PANEL}; alternate-background-color: #22252d; gridline-color: transparent;
    border: 1px solid {BORDER}; border-radius: 9px;
    selection-background-color: {ACCENT}; selection-color: #111;
}}
QTableWidget::item {{ padding: 4px 8px; border-radius: 4px; }}
QTableWidget::item:hover {{ background: #2e3340; color: #ffffff; }}
QTableWidget::item:selected {{ background: {ACCENT}; color: #111; font-weight: 700; }}
QHeaderView::section {{
    background: {PANEL}; color: {MUTED}; border: none; border-bottom: 1px solid {BORDER};
    padding: 6px 8px; font-weight: 600; font-size: 12px;
}}

QLabel {{ background: transparent; }}
QLabel#muted {{ color: {MUTED}; }}
QLabel#title {{ font-size: 15px; font-weight: 700; color: #f3f5f8; }}
QFrame#card {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 10px; }}
QFrame#card:hover {{ border-color: {BORDER_HOVER}; }}

QSplitter::handle {{ background: transparent; }}
QSplitter::handle:hover {{ background: {ACCENT}; border-radius: 2px; }}

QToolTip {{
    background: #14161a; color: {TEXT}; border: 1px solid {ACCENT};
    border-radius: 6px; padding: 5px 8px; font-size: 12px;
}}

QStatusBar {{ background: {PANEL}; color: {MUTED}; border-top: 1px solid {BORDER}; }}
QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #3b404d; border-radius: 4px; min-height: 24px; }}
QScrollBar::handle:vertical:hover {{ background: #555c6e; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
"""
