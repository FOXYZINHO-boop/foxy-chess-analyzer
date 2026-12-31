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
ACCENT_SOFT_BG = "rgba(245, 158, 11, 0.14)"
ACCENT_SOFT_BORDER = "rgba(245, 158, 11, 0.45)"
ACCENT_SOFT_TEXT = "#fcd34d"
ACCENT_BTN_BG = "rgba(245, 158, 11, 0.22)"
ACCENT_BTN_TEXT = "#fef3c7"

# --- Progress bar high-contrast chunk (WCAG AA+ with light text at 0%–100%) ---
PROGRESS_CHUNK_START = "#9a4a09"
PROGRESS_CHUNK_END = "#b45309"
PROGRESS_TEXT = "#f8fafc"

# --- Variation tree surface & depth border tokens ---
VAR_BG_1 = "#131924"
VAR_BG_2 = "#10151f"
VAR_BG_3 = "#0d121b"
VAR_BORDER_1 = "#d97706"
VAR_BORDER_2 = "#3b82f6"
VAR_BORDER_3 = "#8b5cf6"

# --- Review panel accuracy & badge counter tokens ---
WHITE_CARD_BG = "#eef2f6"
WHITE_CARD_BORDER = "#cbd5e1"
WHITE_CARD_LABEL = "#1e293b"
WHITE_CARD_TEXT = "#0d1117"
WHITE_CARD_MUTED = "#475569"
PILL_W_ZERO_BG = "#232b3a"
PILL_B_ZERO_FG = "#475569"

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
    padding: 6px 14px;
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
    margin: 0 2px;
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
    height: 16px;
    font-size: 11px;
    color: {PROGRESS_TEXT};
    font-weight: 700;
}}
QProgressBar::chunk {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {PROGRESS_CHUNK_START}, stop:1 {PROGRESS_CHUNK_END});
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

/* ---- Variation Banner ---- */
QFrame#variation_banner {{
    background: {ACCENT_SOFT_BG};
    border: 1px solid {ACCENT_SOFT_BORDER};
    border-radius: {RADIUS_MD};
}}
QFrame#variation_banner QLabel {{
    background: transparent;
    border: none;
    color: {ACCENT_SOFT_TEXT};
    font-size: 12px;
    font-weight: 600;
}}
QPushButton#variation_return_btn {{
    background: {ACCENT_BTN_BG};
    border: 1px solid {ACCENT};
    color: {ACCENT_BTN_TEXT};
    border-radius: {RADIUS_SM};
    padding: 4px 10px;
    font-size: 12px;
    font-weight: 600;
}}
QPushButton#variation_return_btn:hover {{
    background: {ACCENT};
    color: {ACCENT_TEXT};
}}

/* ---- Review Panel Cards, Pills & Key Moments ---- */
QFrame#white_acc_card {{
    background: {WHITE_CARD_BG};
    border: 1px solid {WHITE_CARD_BORDER};
    border-radius: {RADIUS_MD};
}}
QFrame#white_acc_card:hover {{
    border-color: {ACCENT};
}}
QFrame#white_acc_card QLabel {{
    background: transparent;
    border: none;
}}
QLabel#white_acc_lbl {{
    font-weight: 600;
    color: {WHITE_CARD_LABEL};
}}
QLabel#white_acc_val {{
    font-size: 14px;
    font-weight: 800;
    color: {WHITE_CARD_TEXT};
}}
QLabel#white_rating_lbl {{
    font-size: 10.5px;
    font-weight: 600;
    color: {WHITE_CARD_MUTED};
}}
QLabel#white_rating_val {{
    font-size: 11.5px;
    font-weight: 700;
    color: {WHITE_CARD_TEXT};
}}
QLabel#white_rating_val[muted="true"] {{
    font-size: 11px;
    font-weight: 500;
    color: {WHITE_CARD_MUTED};
}}

QFrame#black_acc_card {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: {RADIUS_MD};
}}
QFrame#black_acc_card:hover {{
    border-color: {ACCENT};
}}
QFrame#black_acc_card QLabel {{
    background: transparent;
    border: none;
}}
QLabel#black_acc_lbl {{
    font-weight: 600;
    color: {TEXT_SECONDARY};
}}
QLabel#black_acc_val {{
    font-size: 14px;
    font-weight: 800;
    color: {TEXT};
}}
QLabel#black_rating_lbl {{
    font-size: 10.5px;
    font-weight: 600;
    color: {MUTED};
}}
QLabel#black_rating_val {{
    font-size: 11.5px;
    font-weight: 700;
    color: {TEXT};
}}
QLabel#black_rating_val[muted="true"] {{
    font-size: 11px;
    font-weight: 500;
    color: {MUTED};
}}

QFrame#category_pill {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 7px;
}}
QFrame#category_pill:hover {{
    background: {PANEL_HOVER};
    border-color: {BORDER_HOVER};
}}
QFrame#category_pill[moveClass="brilhante"]:hover {{ border-color: #1baca6; }}
QFrame#category_pill[moveClass="otimo"]:hover {{ border-color: #4b9cd3; }}
QFrame#category_pill[moveClass="melhor"]:hover {{ border-color: #81b64c; }}
QFrame#category_pill[moveClass="excelente"]:hover {{ border-color: #96bc4b; }}
QFrame#category_pill[moveClass="bom"]:hover {{ border-color: #97af8b; }}
QFrame#category_pill[moveClass="livro"]:hover {{ border-color: #a88865; }}
QFrame#category_pill[moveClass="imprecisao"]:hover {{ border-color: #f7c631; }}
QFrame#category_pill[moveClass="erro"]:hover {{ border-color: #e6912c; }}
QFrame#category_pill[moveClass="perdido"]:hover {{ border-color: #e55c4b; }}
QFrame#category_pill[moveClass="erro_grave"]:hover {{ border-color: #ca3431; }}
QFrame#category_pill QLabel {{
    border: none;
    background: transparent;
}}
QLabel#pill_name {{
    color: {TEXT_SECONDARY};
    font-size: 12px;
    font-weight: 500;
}}
QFrame#category_pill QLabel#pill_w_on {{
    background: {WHITE_CARD_BG};
    color: {WHITE_CARD_TEXT};
    border-radius: 4px;
    font-size: 11px;
    font-weight: 700;
}}
QFrame#category_pill QLabel#pill_w_off {{
    background: {PILL_W_ZERO_BG};
    color: {TEXT_DIM};
    border-radius: 4px;
    font-size: 11px;
}}
QFrame#category_pill QLabel#pill_b_on {{
    background: {BG};
    color: {TEXT};
    border: 1px solid {BORDER_HOVER};
    border-radius: 4px;
    font-size: 11px;
    font-weight: 700;
}}
QFrame#category_pill QLabel#pill_b_off {{
    background: {SURFACE};
    color: {PILL_B_ZERO_FG};
    border: 1px solid {BORDER_SUBTLE};
    border-radius: 4px;
    font-size: 11px;
}}

/* ---- Foxy Coach Speech-Bubble Card ---- */
QFrame#coach_card {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: {RADIUS_MD};
}}
QFrame#coach_card QLabel {{
    background: transparent;
    border: none;
}}
QLabel#coach_avatar {{
    background: transparent;
    border: none;
}}
QFrame#coach_bubble {{
    background: {PANEL};
    border: 1px solid {BORDER};
    border-radius: {RADIUS_MD};
}}
QFrame#coach_bubble[mood="happy"] {{
    background: rgba(27, 172, 166, 0.10);
    border: 1px solid rgba(34, 197, 94, 0.52);
}}
QFrame#coach_bubble[mood="calm"] {{
    background: rgba(245, 158, 11, 0.08);
    border: 1px solid rgba(245, 158, 11, 0.42);
}}
QFrame#coach_bubble[mood="thinking"] {{
    background: rgba(247, 198, 49, 0.09);
    border: 1px solid rgba(247, 198, 49, 0.52);
}}
QFrame#coach_bubble[mood="surprised"] {{
    background: rgba(229, 92, 75, 0.10);
    border: 1px solid rgba(229, 92, 75, 0.58);
}}
QFrame#coach_bubble QLabel {{
    background: transparent;
    border: none;
}}
QLabel#coach_title {{
    color: {TEXT};
    font-size: 12.5px;
    font-weight: 700;
}}
QFrame#coach_bubble QLabel#coach_eval {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 5px;
    padding: 1px 6px;
    color: {TEXT_SECONDARY};
    font-size: 11px;
    font-weight: 600;
}}
QLabel#coach_text {{
    color: {TEXT};
    font-size: 15px;
    font-weight: 400;
}}
QLabel#coach_best {{
    color: {ACCENT_SOFT_TEXT};
    font-size: 11.5px;
    font-weight: 600;
}}
QPushButton#coach_reveal_btn {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    color: {TEXT_SECONDARY};
    border-radius: 5px;
    padding: 2px 9px;
    font-size: 11.5px;
    font-weight: 500;
}}
QPushButton#coach_reveal_btn:hover {{
    background: {PANEL_HOVER};
    border-color: {ACCENT};
    color: {TEXT};
}}
QPushButton#coach_reveal_btn:pressed {{
    background: {PANEL_PRESSED};
    border-color: {ACCENT};
    color: {ACCENT_HOVER};
}}
QPushButton#coach_retry_btn {{
    background: {ACCENT_BTN_BG};
    border: 1px solid {ACCENT};
    color: {ACCENT_BTN_TEXT};
    border-radius: 5px;
    padding: 2px 9px;
    font-size: 11.5px;
    font-weight: 600;
}}
QPushButton#coach_retry_btn:hover {{
    background: {ACCENT};
    color: {ACCENT_TEXT};
}}
QPushButton#coach_retry_btn:pressed {{
    background: {ACCENT_PRESSED};
    border-color: {ACCENT_PRESSED};
    color: {ACCENT_TEXT};
}}

QFrame#retry_banner {{
    background: {SURFACE};
    border: 1px solid {ACCENT};
    border-radius: 7px;
}}
QFrame#retry_banner QLabel {{
    border: none;
    background: transparent;
}}

QPushButton#key_moment_btn {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: {RADIUS_SM};
    padding: 3px 7px;
    font-size: 11px;
    color: {TEXT};
}}
QPushButton#key_moment_btn:hover {{
    background: {PANEL_HOVER};
    border-color: {ACCENT};
}}

/* ---- Multi-Level Variation Move Tree ---- */
QFrame#move_tree_frame {{
    background: {PANEL};
    border: 1px solid {BORDER};
    border-radius: {RADIUS_LG};
}}
QFrame#move_tree_header {{
    background: {SURFACE};
    border: none;
    border-bottom: 1px solid {BORDER};
    border-top-left-radius: 9px;
    border-top-right-radius: 9px;
}}
QLabel#move_tree_hdr_lbl {{
    color: {MUTED};
    font-weight: 600;
    font-size: 12px;
    background: transparent;
    border: none;
}}
QWidget#move_tree_body {{
    background: {PANEL};
}}
QFrame#mainline_row {{
    background: {PANEL};
    border: none;
}}
QFrame#mainline_row[alt="true"] {{
    background: {PANEL_ALT};
}}
QLabel#move_num_lbl {{
    color: {MUTED};
    font-size: 12px;
    font-weight: 600;
    background: transparent;
}}
QLabel#move_ellipsis_lbl {{
    color: {TEXT_DIM};
    font-size: 12px;
    padding: 2px 6px;
    background: transparent;
}}
QPushButton#main_move_btn {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 5px;
    padding: 3px 6px;
    color: {TEXT};
    font-size: 13px;
    font-weight: 600;
    text-align: left;
}}
QPushButton#main_move_btn:hover {{
    background: {PANEL_HOVER};
    border-color: {BORDER_HOVER};
}}
QPushButton#main_move_btn[active="true"] {{
    background: {ACCENT};
    color: {ACCENT_TEXT};
    border-color: {ACCENT};
    font-weight: 700;
}}
QPushButton#main_move_btn[active="true"]:hover {{
    background: {ACCENT_HOVER};
    border-color: {ACCENT_HOVER};
}}
QLabel#main_move_text {{
    background: transparent;
    color: {TEXT};
    font-size: 13px;
    font-weight: 600;
}}
QLabel#main_move_text[active="true"] {{
    color: {ACCENT_TEXT};
    font-weight: 700;
}}

QFrame#var_block {{
    background: {VAR_BG_1};
    border: none;
    border-left: 2px solid {VAR_BORDER_1};
    border-radius: 4px;
}}
QFrame#var_block[depth="2"] {{
    background: {VAR_BG_2};
    border-left: 2px solid {VAR_BORDER_2};
}}
QFrame#var_block[depth="3"] {{
    background: {VAR_BG_3};
    border-left: 2px solid {VAR_BORDER_3};
}}
QPushButton#var_move_btn {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 4px;
    padding: 1px 5px;
    color: {TEXT_SECONDARY};
    font-size: 12px;
    font-weight: 500;
}}
QPushButton#var_move_btn[depth="2"], QPushButton#var_move_btn[depth="3"] {{
    color: {MUTED};
    font-size: 11.5px;
}}
QPushButton#var_move_btn:hover {{
    background: {PANEL_HOVER};
    border-color: {BORDER_HOVER};
    color: {TEXT};
}}
QPushButton#var_move_btn[active="true"] {{
    background: {ACCENT};
    color: {ACCENT_TEXT};
    border-color: {ACCENT};
    font-weight: 700;
}}
QPushButton#var_move_btn[active="true"]:hover {{
    background: {ACCENT_HOVER};
    border-color: {ACCENT_HOVER};
}}
QLabel#var_delim {{
    color: {TEXT_DIM};
    font-size: 12px;
    font-weight: 600;
    background: transparent;
}}
QLabel#var_movenum {{
    color: {TEXT_DIM};
    font-size: 11px;
    font-weight: 600;
    background: transparent;
}}
QLabel#var_empty_hint {{
    color: {TEXT_DIM};
    font-size: 12px;
    padding: 16px 12px;
    background: transparent;
}}

/* ---- About Dialog ---- */
QLabel#about_version_badge {{
    background: {ACCENT_SOFT_BG};
    color: {ACCENT_HOVER};
    border: 1px solid {ACCENT_SOFT_BORDER};
    border-radius: {RADIUS_SM};
    padding: 2px 8px;
    font-size: 11.5px;
    font-weight: 700;
}}
QPlainTextEdit#license_viewer {{
    background: {SURFACE};
    color: {TEXT_SECONDARY};
    border: 1px solid {BORDER};
    border-radius: {RADIUS_MD};
    padding: 8px;
    font-family: "Cascadia Mono", Consolas, "JetBrains Mono", monospace;
    font-size: 11px;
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
