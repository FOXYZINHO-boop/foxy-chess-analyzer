"""Main window: chessboard + eval bar + Game Review & multi-level variation tree panel."""
from __future__ import annotations

import html
import logging
from pathlib import Path
from typing import Dict, List, Optional

import chess
import chess.pgn
from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import (
    QAction, QActionGroup, QColor, QIcon, QKeySequence, QPainter, QPixmap,
    QPolygonF, QShortcut,
)
from PySide6.QtWidgets import (
    QAbstractSpinBox, QApplication, QComboBox, QFileDialog, QFrame, QHBoxLayout,
    QInputDialog, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox,
    QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QSizePolicy,
    QSplitter, QTabWidget, QTextEdit, QToolBar, QToolButton, QVBoxLayout,
    QWidget,
)

from .. import evalutil, pgn_io
from ..analysis_job import GameAnalysis, JobProgress, format_duration
from ..analysis_service import AnalysisService
from ..config import PRESETS, Settings, preset_label
from ..engine import PositionAnalysis, StockfishEngine
from ..game import GameModel
from ..i18n import get_language, is_rtl, list_languages, set_language, t
from ..paths import find_stockfish
from ..review import (
    BAD_CLASSES, GameReview, MoveReview, ReviewCriteria, default_opening_book, review_game,
)
from ..sound import SoundPlayer
from ..storage import Storage
from .about_dialog import AboutDialog
from .app_icon import create_app_icon
from .board import BoardWidget
from .chesscom_dialog import ChessComDialog
from .evalbar import EvalBar
from .guide_dialog import GuideDialog
from .history_dialog import HistoryDialog
from .icons import guide_icon, language_icon, pieces_icon, settings_icon, sound_icon
from .lichess_dialog import LichessDialog
from .mistakes_dialog import MistakesDialog
from .move_tree import MoveTreeWidget
from .piece_selector import PieceSelectorDialog
from .position_editor import PositionEditorDialog
from .review_panel import ReviewPanel
from .settings_dialog import SettingsDialog
from .stats_dialog import StatsDialog

logger = logging.getLogger(__name__)

SAMPLE_OPERA_GAME = (
    '[Event "Opera Game"]\n'
    '[Site "Paris FRA"]\n'
    '[Date "1858.10.21"]\n'
    '[White "Paul Morphy"]\n'
    '[Black "Duke Karl / Count Isouard"]\n'
    '[Result "1-0"]\n\n'
    '1. e4 e5 2. Nf3 d6 3. d4 Bg4 4. dxe5 Bxf3 5. Qxf3 dxe5 6. Bc4 Nf6 '
    '7. Qb3 Qe7 8. Nc3 c6 9. Bg5 b5 10. Nxb5 cxb5 11. Bxb5+ Nbd7 '
    '12. O-O-O Rd8 13. Rxd7 Rxd7 14. Rd1 Qe6 15. Bxd7+ Nxd7 '
    '16. Qb8+ Nxb8 17. Rd8# 1-0\n'
)


def _epd_key(fen: str) -> str:
    """Return the first 4 FEN fields (position + turn + castling + ep) for fast equality checks."""
    parts = fen.split(" ")
    return " ".join(parts[:4]) if len(parts) >= 4 else fen


def _game_has_variations(game: chess.pgn.Game) -> bool:
    """Return True if the PGN game already contains any side-line variations."""
    stack: List[chess.pgn.GameNode] = [game]
    while stack:
        node = stack.pop()
        if len(node.variations) > 1:
            return True
        stack.extend(node.variations)
    return False


_NAV_ICON_CACHE: Dict[tuple, QIcon] = {}


def _nav_icon(kind: str, color: str = "#cbd5e1", size: int = 15) -> QIcon:
    """Crisp HiDPI vector transport icon (no font glyph/bidi issues)."""
    key = (kind, color, size)
    cached = _NAV_ICON_CACHE.get(key)
    if cached is not None:
        return cached
    dpr = 2.0
    pm = QPixmap(int(round(size * dpr)), int(round(size * dpr)))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    c = QColor(color)
    p.setPen(Qt.NoPen)
    p.setBrush(c)
    s = float(size)
    cy = s * 0.50
    half_h = s * 0.31
    bar_w = max(1.8, s * 0.13)
    bar_h = half_h * 2.0
    top_y = cy - half_h

    if kind == "start":
        p.drawRoundedRect(QRectF(s * 0.18, top_y, bar_w, bar_h), 0.7, 0.7)
        tri = QPolygonF([
            QPointF(s * 0.80, top_y),
            QPointF(s * 0.35, cy),
            QPointF(s * 0.80, top_y + bar_h),
        ])
        p.drawPolygon(tri)
    elif kind == "prev":
        tri = QPolygonF([
            QPointF(s * 0.68, top_y),
            QPointF(s * 0.28, cy),
            QPointF(s * 0.68, top_y + bar_h),
        ])
        p.drawPolygon(tri)
    elif kind == "next":
        tri = QPolygonF([
            QPointF(s * 0.32, top_y),
            QPointF(s * 0.72, cy),
            QPointF(s * 0.32, top_y + bar_h),
        ])
        p.drawPolygon(tri)
    elif kind == "end":
        tri = QPolygonF([
            QPointF(s * 0.20, top_y),
            QPointF(s * 0.65, cy),
            QPointF(s * 0.20, top_y + bar_h),
        ])
        p.drawPolygon(tri)
        p.drawRoundedRect(QRectF(s * 0.82 - bar_w, top_y, bar_w, bar_h), 0.7, 0.7)
    p.end()

    icon = QIcon(pm)
    _NAV_ICON_CACHE[key] = icon
    return icon


class _BoardDockWidget(QWidget):
    """Docks EvalBar to the left edge of the actual 8x8 board area (always LTR)."""

    def __init__(
        self,
        evalbar: EvalBar,
        board: BoardWidget,
        gap: int = 10,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.setLayoutDirection(Qt.LeftToRight)
        self.setMinimumWidth(360)
        self._evalbar = evalbar
        self._board = board
        self._gap = gap
        self._board.setParent(self)
        self._evalbar.setParent(self)
        self._evalbar.raise_()

    def sync_layout(self) -> None:
        w = self.width()
        h = self.height()
        if w <= 0 or h <= 0:
            return
        eval_w = max(self._evalbar.width(), self._evalbar.sizeHint().width(), 1)
        board_x = eval_w + self._gap
        board_w = max(1, w - board_x)
        self._board.setGeometry(board_x, 0, board_w, h)

        if hasattr(self._board, "_geom_with_gutters"):
            ox, oy, sq, left_g, _bottom_g = self._board._geom_with_gutters()
            br = QRectF(ox, oy, sq * 8.0, sq * 8.0)
            left_edge = board_x + br.left() - left_g
        elif hasattr(self._board, "board_rect"):
            br = self._board.board_rect()
            left_edge = board_x + br.left()
        elif hasattr(self._board, "_geom"):
            ox, oy, sq = self._board._geom()
            side = sq * 8.0
            br = QRectF(ox, oy, side, side)
            left_edge = board_x + br.left()
        else:
            br = QRectF(0, 0, board_w, h)
            left_edge = board_x

        top_y = int(round(br.top()))
        bar_h = max(40, int(round(br.height())))
        top_y = max(0, min(top_y, max(0, h - bar_h)))
        bar_x = int(round(left_edge - self._gap - eval_w))
        bar_x = max(0, min(bar_x, max(0, int(round(left_edge)) - eval_w)))
        self._evalbar.setGeometry(bar_x, top_y, eval_w, bar_h)
        self._evalbar.raise_()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.sync_layout()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.sync_layout()


class MainWindow(QMainWindow):
    def __init__(self, settings: Optional[Settings] = None, storage: Optional[Storage] = None):
        super().__init__()
        self.storage = storage or Storage()
        self.settings = settings or Settings.load(self.storage)

        # Initialize active language before building any UI text
        self.settings.language = set_language(self.settings.language)

        self.setWindowTitle(t("app.name"))
        self.setWindowIcon(create_app_icon())
        self.resize(1280, 800)
        self.setMinimumSize(920, 600)

        self.sound = SoundPlayer(
            enabled=self.settings.sound_enabled,
            volume=self.settings.sound_volume,
            sound_pack=self.settings.sound_pack,
            capture_sound=self.settings.capture_sound,
        )
        self.model = GameModel()
        self.game = self.model
        self._token = 0
        self._job_id = 0
        self._has_loaded_game = False
        self.game_analysis: Optional[GameAnalysis] = None
        self.game_review: Optional[GameReview] = None
        self._job_info_kind: str = ""
        self._pos_analyses: dict[int, PositionAnalysis] = {}
        self._retry_ply: Optional[int] = None
        self._review_criteria = ReviewCriteria()
        self._game_source = "pgn"
        self._game_source_id = ""
        self._game_time_class = ""
        self._board_shortcuts: List[QShortcut] = []

        d, th, h = self.settings.effective()
        self._engine_path = find_stockfish(self.settings.stockfish_path)
        self.engine = StockfishEngine(self._engine_path, th, h) if self._engine_path else None
        self.service = AnalysisService(self.engine, self)
        self.service.updated.connect(self._on_analysis)
        self.service.failed.connect(self._on_failed)
        self.service.job_progress.connect(self._on_job_progress)
        self.service.job_position.connect(self._on_job_position)
        self.service.job_finished.connect(self._on_job_finished)
        self.service.job_cancelled.connect(self._on_job_cancelled)
        self.service.job_failed.connect(self._on_job_failed)

        self._build_ui()
        self._build_toolbar()
        self._build_menu()
        self._build_shortcuts()
        self._apply_layout_direction()
        self.retranslate_ui()
        self._fill_moves()
        self._refresh_position()
        if not self.engine:
            self.engine_lines.setText(t("engine.no_engine"))

        app = QApplication.instance()
        if app is not None:
            app.focusChanged.connect(self._on_focus_changed)

    # ---------- focus & shortcut guard ----------
    @staticmethod
    def _is_text_input(widget: Optional[QWidget]) -> bool:
        return isinstance(widget, (QPlainTextEdit, QLineEdit, QTextEdit, QAbstractSpinBox))

    def _on_focus_changed(self, _old: Optional[QWidget], new: Optional[QWidget]) -> None:
        typing = self._is_text_input(new)
        for sc in self._board_shortcuts:
            sc.setEnabled(not typing)
        paste_act = self._menu_actions.get("menu.file.paste_pgn")
        if paste_act is not None:
            paste_act.setShortcut(QKeySequence() if typing else QKeySequence("Ctrl+V"))

    def _run_if_not_typing(self, fn) -> None:
        if self._is_text_input(QApplication.focusWidget()):
            return
        fn()

    # ---------- layout direction & i18n ----------
    def _apply_layout_direction(self) -> None:
        direction = Qt.RightToLeft if is_rtl() else Qt.LeftToRight
        app = QApplication.instance()
        if app is not None:
            app.setLayoutDirection(direction)
        self.setLayoutDirection(direction)
        # Chessboard (a-h, 1-8), eval bar, eval graph, engine PV lines, move tree, and transport stay LTR
        self.left_pane.setLayoutDirection(Qt.LeftToRight)
        self.board.setLayoutDirection(Qt.LeftToRight)
        self.evalbar.setLayoutDirection(Qt.LeftToRight)
        self.review_panel.graph.setLayoutDirection(Qt.LeftToRight)
        self.engine_lines.setLayoutDirection(Qt.LeftToRight)
        self.move_tree.setLayoutDirection(Qt.LeftToRight)
        self.nav_transport.setLayoutDirection(Qt.LeftToRight)
        for b in (self.nav_start_btn, self.nav_prev_btn, self.nav_next_btn, self.nav_end_btn):
            b.setLayoutDirection(Qt.LeftToRight)

    def set_app_language(self, code: str) -> None:
        norm = set_language(code)
        self.settings.language = norm
        self.settings.save(self.storage)
        self._apply_layout_direction()
        self.retranslate_ui()
        if self.game_review is not None and self._pos_analyses:
            self._build_review()
        self._refresh_position(animate=False)

    def set_piece_set(self, set_id: str) -> None:
        self.settings.piece_set = set_id
        self.settings.save(self.storage)
        self.board.set_piece_set(set_id)

    def set_board_theme(self, theme_id: str) -> None:
        self.settings.board_theme = theme_id
        self.settings.save(self.storage)
        self.board.set_board_theme(theme_id)

    def _toggle_sound(self) -> None:
        self.settings.sound_enabled = not self.settings.sound_enabled
        self.sound.set_enabled(self.settings.sound_enabled)
        self.settings.save(self.storage)
        self._update_sound_button()

    def _update_sound_button(self) -> None:
        on = self.settings.sound_enabled
        self.tb_sound_btn.setIcon(sound_icon(on, 16))
        self.tb_sound_btn.setToolTip(t("toolbar.sound_on_tip") if on else t("toolbar.sound_off_tip"))

    def retranslate_ui(self) -> None:
        self.setWindowTitle(t("app.name"))

        # Header card (only overwrite placeholder text if no game loaded)
        if not self._has_loaded_game:
            self.title.setText(t("app.new_game"))
            self.subtitle.setText(t("app.subtitle_empty"))
        else:
            self._update_game_header()

        # Tabs (escape '&' so Qt does not treat it as a mnemonic)
        self.tabs.setTabText(0, t("tabs.review_moves").replace("&", "&&"))
        self.tabs.setTabText(1, t("tabs.paste_pgn").replace("&", "&&"))

        # Engine card
        self._sync_preset_combo()
        self.live_btn.setText(t("engine.live"))
        self.live_btn.setToolTip(t("engine.live_tip"))
        self.cfg_btn.setText(t("engine.config_short"))
        self.cfg_btn.setToolTip(t("engine.config_tip"))
        self.analyze_btn.setText(t("engine.analyze_game"))
        self.cancel_job_btn.setText(t("engine.cancel_analysis"))
        self._update_job_info()
        if not self.engine:
            self.engine_lines.setText(t("engine.no_engine"))
            self.engine_status.setText(t("engine.unavailable"))

        # Move tree headers & variation banner
        self.move_tree.retranslate_ui()
        self.variation_return_btn.setText(t("variation.return_btn"))
        self.variation_return_btn.setToolTip(t("variation.return_tip"))
        self._update_variation_banner()

        # Nav buttons
        self.nav_start_btn.setToolTip(t("board.nav_start_tip"))
        self.nav_prev_btn.setToolTip(t("board.nav_prev_tip"))
        self.nav_next_btn.setToolTip(t("board.nav_next_tip"))
        self.nav_end_btn.setToolTip(t("board.nav_end_tip"))
        self.nav_flip_btn.setText(t("board.flip"))
        self.nav_flip_btn.setToolTip(t("board.flip_tip"))

        # Paste PGN tab
        self.pgn_hdr.setText(t("pgn.header"))
        self.pgn_input.setAccessibleName(t("pgn.input_name"))
        self.pgn_input.setPlaceholderText(t("pgn.placeholder"))
        self.paste_clip_btn.setText(t("pgn.paste_clipboard"))
        self.clear_pgn_btn.setText(t("app.clear"))
        self.load_only_btn.setText(t("pgn.load_only"))
        self.load_analyze_btn.setText(t("pgn.load_analyze"))

        # Toolbar
        self.toolbar.setWindowTitle(t("toolbar.title"))
        for key, act in self._tb_actions.items():
            act.setText(t(f"toolbar.{key}"))
            act.setToolTip(t(f"toolbar.{key}_tip"))
        self.tb_pieces_btn.setText(t("toolbar.pieces"))
        self.tb_pieces_btn.setToolTip(t("toolbar.pieces_tip"))
        cur_lang = get_language()
        self.tb_lang_btn.setText(cur_lang.upper())
        self.tb_lang_btn.setToolTip(t("toolbar.language_tip"))
        for code, act in self._lang_actions.items():
            act.setChecked(code == cur_lang)
        self._update_sound_button()
        self.tb_guide_btn.setToolTip(t("toolbar.guide_tip"))
        self.tb_settings_btn.setToolTip(t("toolbar.settings_tip"))

        # Menu bar
        self.m_file.setTitle(t("menu.file"))
        self.m_view.setTitle(t("menu.view"))
        self.m_analysis.setTitle(t("menu.analysis"))
        self.m_help.setTitle(t("menu.help"))
        for key, act in self._menu_actions.items():
            act.setText(t(key))

        # Child widgets
        self.board.retranslate_ui()
        self.evalbar.retranslate_ui()
        self.review_panel.retranslate_ui()

        self.statusBar().showMessage(t("app.ready"))

    # ---------- UI construction ----------
    def _build_ui(self) -> None:
        root = QWidget()
        self.setCentralWidget(root)
        lay = QHBoxLayout(root)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(10)

        splitter = QSplitter(Qt.Horizontal)
        splitter.setHandleWidth(6)
        splitter.setChildrenCollapsible(False)
        lay.addWidget(splitter)

        self.evalbar = EvalBar()
        self.board = BoardWidget(
            piece_set=self.settings.piece_set,
            board_theme=self.settings.board_theme,
        )
        self.board_widget = self.board
        self.board.moveMade.connect(self._on_user_move)
        left_w = _BoardDockWidget(self.evalbar, self.board, gap=10)
        self.left_pane = left_w
        splitter.addWidget(left_w)

        right_w = QWidget()
        right_w.setMinimumWidth(370)
        side_root = QVBoxLayout(right_w)
        side_root.setContentsMargins(2, 0, 2, 0)
        side_root.setSpacing(6)
        splitter.addWidget(right_w)
        splitter.setStretchFactor(0, 5)
        splitter.setStretchFactor(1, 3)
        splitter.setSizes([790, 450])

        # Game title card
        card = QFrame()
        card.setObjectName("card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(12, 8, 12, 8)
        cl.setSpacing(2)
        self.title = QLabel()
        self.title.setObjectName("title")
        self.title.setWordWrap(True)
        self.subtitle = QLabel()
        self.subtitle.setObjectName("muted")
        self.subtitle.setWordWrap(True)
        cl.addWidget(self.title)
        cl.addWidget(self.subtitle)
        side_root.addWidget(card)

        self.tabs = QTabWidget()
        side_root.addWidget(self.tabs, 1)

        # ---- Tab 1: Review & Moves ----
        tab_rev = QWidget()
        side = QVBoxLayout(tab_rev)
        side.setContentsMargins(0, 4, 0, 0)
        side.setSpacing(6)

        # Vertical splitter prevents right-panel squeeze at 1280x720 and scales cleanly to 1920x1080
        self.right_splitter = QSplitter(Qt.Vertical)
        self.right_splitter.setHandleWidth(5)
        self.right_splitter.setChildrenCollapsible(False)

        # Top pane: scrollable container holding ReviewPanel (above when reviewed) + Engine card
        top_scroll = QScrollArea()
        top_scroll.setWidgetResizable(True)
        top_scroll.setFrameShape(QFrame.NoFrame)
        top_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.top_scroll = top_scroll

        top_box = QWidget()
        top_lay = QVBoxLayout(top_box)
        top_lay.setContentsMargins(0, 0, 2, 2)
        top_lay.setSpacing(6)

        self.review_panel = ReviewPanel()
        self.review_panel.plySelected.connect(self._goto)
        self.review_panel.retryRequested.connect(self._start_retry)
        self.review_panel.retryCancelled.connect(self._exit_retry)
        self.review_panel.revealRequested.connect(self._on_reveal_ply)
        top_lay.addWidget(self.review_panel)

        card2 = QFrame()
        card2.setObjectName("card")
        self.engine_card = card2
        c2 = QVBoxLayout(card2)
        c2.setContentsMargins(9, 8, 9, 8)
        c2.setSpacing(6)

        row = QHBoxLayout()
        row.setSpacing(6)
        self.preset = QComboBox()
        self.preset.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.preset.setMinimumContentsLength(6)
        self.preset.currentIndexChanged.connect(self._on_preset)
        self.live_btn = QPushButton()
        self.live_btn.setCheckable(True)
        self.live_btn.setCursor(Qt.PointingHandCursor)
        self.live_btn.setChecked(self.settings.live_analysis)
        self.live_btn.toggled.connect(self._on_live_toggle)
        self.cfg_btn = QPushButton()
        self.cfg_btn.setCursor(Qt.PointingHandCursor)
        self.cfg_btn.clicked.connect(self.open_settings)
        row.addWidget(self.preset, 1)
        row.addWidget(self.live_btn)
        row.addWidget(self.cfg_btn)
        c2.addLayout(row)

        job_row = QHBoxLayout()
        self.analyze_btn = QPushButton()
        self.analyze_btn.setObjectName("primary")
        self.analyze_btn.setCursor(Qt.PointingHandCursor)
        self.analyze_btn.setEnabled(self.engine is not None)
        self.analyze_btn.clicked.connect(self.toggle_game_analysis)
        job_row.addWidget(self.analyze_btn)
        c2.addLayout(job_row)

        self.job_progress_row = QHBoxLayout()
        self.job_progress_row.setContentsMargins(0, 0, 0, 0)
        self.job_progress_row.setSpacing(8)
        self.job_bar = QProgressBar()
        self.job_bar.setTextVisible(True)
        self.job_bar.setVisible(False)
        self.cancel_job_btn = QPushButton()
        self.cancel_job_btn.setObjectName("cancel_btn")
        self.cancel_job_btn.setCursor(Qt.PointingHandCursor)
        self.cancel_job_btn.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.cancel_job_btn.setVisible(False)
        self.cancel_job_btn.clicked.connect(lambda: self._cancel_active_job(invalidate_signals=False))
        self.job_progress_row.addWidget(self.job_bar, 1)
        self.job_progress_row.addWidget(self.cancel_job_btn)
        c2.addLayout(self.job_progress_row)

        self.job_info = QLabel("")
        self.job_info.setObjectName("muted")
        self.job_info.setWordWrap(True)
        self.job_info.setVisible(False)
        c2.addWidget(self.job_info)

        self.engine_status = QLabel(t("engine.stopped"))
        self.engine_status.setObjectName("muted")
        self.engine_status.setWordWrap(True)
        self.engine_lines = QLabel("")
        self.engine_lines.setLayoutDirection(Qt.LeftToRight)
        self.engine_lines.setWordWrap(True)
        self.engine_lines.setTextFormat(Qt.RichText)
        self.engine_lines.setMinimumHeight(56)
        self.engine_lines.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        c2.addWidget(self.engine_status)
        c2.addWidget(self.engine_lines)
        top_lay.addWidget(card2)
        top_lay.addStretch(1)

        top_scroll.setWidget(top_box)
        top_scroll.setMinimumHeight(140)
        self.right_splitter.addWidget(top_scroll)

        # Bottom pane: Variation Banner + Multi-level Variation Move Tree
        bottom_box = QWidget()
        bot_lay = QVBoxLayout(bottom_box)
        bot_lay.setContentsMargins(0, 2, 0, 0)
        bot_lay.setSpacing(6)

        # Amber-tinted Variation Banner (themed in theme.py)
        self.variation_banner = QFrame()
        self.variation_banner.setObjectName("variation_banner")
        vb_lay = QHBoxLayout(self.variation_banner)
        vb_lay.setContentsMargins(10, 6, 8, 6)
        vb_lay.setSpacing(8)
        self.variation_lbl = QLabel("")
        self.variation_lbl.setWordWrap(True)
        self.variation_return_btn = QPushButton()
        self.variation_return_btn.setObjectName("variation_return_btn")
        self.variation_return_btn.setCursor(Qt.PointingHandCursor)
        self.variation_return_btn.setFocusPolicy(Qt.NoFocus)
        self.variation_return_btn.clicked.connect(self._exit_variation)
        vb_lay.addWidget(self.variation_lbl, 1)
        vb_lay.addWidget(self.variation_return_btn)
        self.variation_banner.setVisible(False)
        bot_lay.addWidget(self.variation_banner)

        self.move_tree = MoveTreeWidget()
        self.table = self.move_tree  # Backwards-compatible alias (exposes rowCount())
        self.move_tree.nodeSelected.connect(self._goto_node)
        self.move_tree.promoteVariationRequested.connect(self._on_promote_variation)
        self.move_tree.deleteVariationRequested.connect(self._on_delete_variation)
        self.move_tree.truncateFromNodeRequested.connect(self._on_truncate_from_node)
        bot_lay.addWidget(self.move_tree, 1)

        self.right_splitter.addWidget(bottom_box)
        self.right_splitter.setStretchFactor(0, 2)
        self.right_splitter.setStretchFactor(1, 3)
        self.right_splitter.setSizes([235, 295])
        side.addWidget(self.right_splitter, 1)

        # Navigation bar: transport controls stay strictly LTR even in Arabic RTL
        nav = QHBoxLayout()
        nav.setSpacing(6)

        self.nav_transport = QWidget()
        self.nav_transport.setLayoutDirection(Qt.LeftToRight)
        tr_lay = QHBoxLayout(self.nav_transport)
        tr_lay.setContentsMargins(0, 0, 0, 0)
        tr_lay.setSpacing(6)

        self.nav_start_btn = QPushButton()
        self.nav_prev_btn = QPushButton()
        self.nav_next_btn = QPushButton()
        self.nav_end_btn = QPushButton()
        for b, icon_kind, fn in (
            (self.nav_start_btn, "start", self._go_start),
            (self.nav_prev_btn, "prev", self._prev_move),
            (self.nav_next_btn, "next", self._next_move),
            (self.nav_end_btn, "end", self._go_end),
        ):
            b.setObjectName("nav_btn")
            b.setLayoutDirection(Qt.LeftToRight)
            b.setIcon(_nav_icon(icon_kind, size=15))
            b.setIconSize(QSize(15, 15))
            b.setMinimumHeight(34)
            b.setCursor(Qt.PointingHandCursor)
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(fn)
            tr_lay.addWidget(b, 1)

        self.nav_flip_btn = QPushButton()
        self.nav_flip_btn.setObjectName("nav_btn")
        self.nav_flip_btn.setMinimumHeight(34)
        self.nav_flip_btn.setCursor(Qt.PointingHandCursor)
        self.nav_flip_btn.setFocusPolicy(Qt.NoFocus)
        self.nav_flip_btn.clicked.connect(self._flip)

        nav.addWidget(self.nav_transport, 4)
        nav.addWidget(self.nav_flip_btn, 1)
        side.addLayout(nav)
        self.tabs.addTab(tab_rev, "")

        # ---- Tab 2: Paste PGN ----
        tab_pgn = QWidget()
        pl = QVBoxLayout(tab_pgn)
        pl.setContentsMargins(0, 6, 0, 0)
        pl.setSpacing(8)

        self.pgn_hdr = QLabel()
        self.pgn_hdr.setObjectName("muted")
        self.pgn_hdr.setWordWrap(True)
        pl.addWidget(self.pgn_hdr)

        self.pgn_input = QPlainTextEdit()
        self.pgn_input.setLayoutDirection(Qt.LeftToRight)
        pl.addWidget(self.pgn_input, 1)

        pgn_tools = QHBoxLayout()
        pgn_tools.setSpacing(6)
        self.paste_clip_btn = QPushButton()
        self.paste_clip_btn.setCursor(Qt.PointingHandCursor)
        self.paste_clip_btn.clicked.connect(self._paste_clipboard_to_input)
        self.clear_pgn_btn = QPushButton()
        self.clear_pgn_btn.setCursor(Qt.PointingHandCursor)
        self.clear_pgn_btn.clicked.connect(self.pgn_input.clear)
        pgn_tools.addWidget(self.paste_clip_btn, 1)
        pgn_tools.addWidget(self.clear_pgn_btn)
        pl.addLayout(pgn_tools)

        pgn_acts = QHBoxLayout()
        pgn_acts.setSpacing(6)
        self.load_only_btn = QPushButton()
        self.load_only_btn.setCursor(Qt.PointingHandCursor)
        self.load_only_btn.clicked.connect(lambda: self.load_pasted_pgn(auto_analyze=False))
        self.load_analyze_btn = QPushButton()
        self.load_analyze_btn.setObjectName("primary")
        self.load_analyze_btn.setCursor(Qt.PointingHandCursor)
        self.load_analyze_btn.clicked.connect(lambda: self.load_pasted_pgn(auto_analyze=True))
        pgn_acts.addWidget(self.load_only_btn)
        pgn_acts.addWidget(self.load_analyze_btn, 1)
        pl.addLayout(pgn_acts)

        self.tabs.addTab(tab_pgn, "")

    def _build_toolbar(self) -> None:
        tb = QToolBar(self)
        tb.setMovable(False)
        tb.setFloatable(False)
        tb.setIconSize(QSize(16, 16))
        self.addToolBar(Qt.TopToolBarArea, tb)
        self.toolbar = tb

        self._tb_actions: Dict[str, QAction] = {}
        for key, fn in (
            ("paste_pgn", self.paste_pgn),
            ("open_pgn", self.open_pgn),
            ("chesscom", self.import_chesscom),
            ("lichess", self.import_lichess),
            ("sample", self.load_sample_game),
            ("history", self.open_history),
            ("mistakes", self.open_mistakes_trainer),
            ("stats", self.open_stats_dashboard),
            ("edit_position", self.edit_position),
            ("export_pgn", self.export_pgn),
        ):
            act = QAction(self)
            act.triggered.connect(fn)
            tb.addAction(act)
            self._tb_actions[key] = act
            if key == "sample":
                tb.addSeparator()

        spacer = QWidget()
        spacer.setStyleSheet("background: transparent;")
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        tb.addWidget(spacer)

        # Quick Piece Set button
        self.tb_pieces_btn = QToolButton(tb)
        self.tb_pieces_btn.setIcon(pieces_icon(size=16))
        self.tb_pieces_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.tb_pieces_btn.setCursor(Qt.PointingHandCursor)
        self.tb_pieces_btn.clicked.connect(self.open_piece_selector)
        tb.addWidget(self.tb_pieces_btn)

        # Quick Language Selector button + dropdown menu
        self.tb_lang_btn = QToolButton(tb)
        self.tb_lang_btn.setIcon(language_icon(size=16))
        self.tb_lang_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.tb_lang_btn.setPopupMode(QToolButton.InstantPopup)
        self.tb_lang_btn.setCursor(Qt.PointingHandCursor)

        self._lang_menu = QMenu(self)
        lang_group = QActionGroup(self)
        lang_group.setExclusive(True)
        self._lang_actions: Dict[str, QAction] = {}
        for entry in list_languages():
            code = str(entry["code"])
            act = QAction(str(entry["name"]), self)
            act.setCheckable(True)
            act.setChecked(code == get_language())
            act.triggered.connect(lambda _=False, c=code: self.set_app_language(c))
            lang_group.addAction(act)
            self._lang_menu.addAction(act)
            self._lang_actions[code] = act
        self.tb_lang_btn.setMenu(self._lang_menu)
        tb.addWidget(self.tb_lang_btn)

        # Quick Mute / Unmute button
        self.tb_sound_btn = QToolButton(tb)
        self.tb_sound_btn.setCursor(Qt.PointingHandCursor)
        self.tb_sound_btn.clicked.connect(self._toggle_sound)
        tb.addWidget(self.tb_sound_btn)

        # Discreet vector Book Icon — Quick Guide
        self.tb_guide_btn = QToolButton(tb)
        self.tb_guide_btn.setIcon(guide_icon(size=16))
        self.tb_guide_btn.setCursor(Qt.PointingHandCursor)
        self.tb_guide_btn.clicked.connect(self.show_guide)
        tb.addWidget(self.tb_guide_btn)

        # Settings icon button
        self.tb_settings_btn = QToolButton(tb)
        self.tb_settings_btn.setIcon(settings_icon(size=16))
        self.tb_settings_btn.setCursor(Qt.PointingHandCursor)
        self.tb_settings_btn.clicked.connect(self.open_settings)
        tb.addWidget(self.tb_settings_btn)

    def _build_menu(self) -> None:
        self._menu_actions: Dict[str, QAction] = {}

        self.m_file = self.menuBar().addMenu("")
        for key, fn, shortcut in (
            ("menu.file.open_pgn", self.open_pgn, "Ctrl+O"),
            ("menu.file.paste_pgn", self.paste_pgn, "Ctrl+V"),
            ("menu.file.import_chesscom", self.import_chesscom, "Ctrl+I"),
            ("menu.file.import_lichess", self.import_lichess, "Ctrl+L"),
            ("menu.file.history", self.open_history, "Ctrl+H"),
            ("menu.file.import_fen", self.import_fen, "Ctrl+F"),
            ("menu.file.edit_position", self.edit_position, "Ctrl+E"),
            ("menu.file.export_pgn", self.export_pgn, "Ctrl+S"),
            ("menu.file.new_game", self.new_game, "Ctrl+N"),
        ):
            a = QAction(self)
            a.setShortcut(QKeySequence(shortcut))
            a.triggered.connect(fn)
            self.m_file.addAction(a)
            self._menu_actions[key] = a
        self.m_file.addSeparator()
        q = QAction(self)
        q.triggered.connect(self.close)
        self.m_file.addAction(q)
        self._menu_actions["menu.file.quit"] = q

        self.m_view = self.menuBar().addMenu("")
        a_flip = QAction(self)
        a_flip.setShortcut("F")
        a_flip.triggered.connect(lambda: self._run_if_not_typing(self._flip))
        self.m_view.addAction(a_flip)
        self._menu_actions["menu.view.flip_board"] = a_flip

        self.m_analysis = self.menuBar().addMenu("")
        a_full = QAction(self)
        a_full.setShortcut("Ctrl+Shift+A")
        a_full.triggered.connect(self.toggle_game_analysis)
        self.m_analysis.addAction(a_full)
        self._menu_actions["menu.analysis.full_game"] = a_full

        a_mistakes = QAction(self)
        a_mistakes.setShortcut("Ctrl+M")
        a_mistakes.triggered.connect(self.open_mistakes_trainer)
        self.m_analysis.addAction(a_mistakes)
        self._menu_actions["menu.analysis.mistakes"] = a_mistakes

        a_stats = QAction(self)
        a_stats.setShortcut("Ctrl+T")
        a_stats.triggered.connect(self.open_stats_dashboard)
        self.m_analysis.addAction(a_stats)
        self._menu_actions["menu.analysis.stats"] = a_stats

        self.m_analysis.addSeparator()
        a_cfg = QAction(self)
        a_cfg.setShortcut("Ctrl+,")
        a_cfg.triggered.connect(self.open_settings)
        self.m_analysis.addAction(a_cfg)
        self._menu_actions["menu.analysis.settings"] = a_cfg

        self.m_help = self.menuBar().addMenu("")
        a_guide = QAction(self)
        a_guide.setShortcut("F1")
        a_guide.triggered.connect(self.show_guide)
        self.m_help.addAction(a_guide)
        self._menu_actions["menu.help.guide"] = a_guide

        a_keys = QAction(self)
        a_keys.triggered.connect(self.show_shortcuts_help)
        self.m_help.addAction(a_keys)
        self._menu_actions["menu.help.shortcuts"] = a_keys

        self.m_help.addSeparator()
        a_about = QAction(self)
        a_about.triggered.connect(self.show_about)
        self.m_help.addAction(a_about)
        self._menu_actions["menu.help.about"] = a_about

    def _build_shortcuts(self) -> None:
        self._board_shortcuts = []
        for key, fn in (
            (Qt.Key_Left, self._prev_move),
            (Qt.Key_Right, self._next_move),
            (Qt.Key_Home, self._go_start),
            (Qt.Key_End, self._go_end),
            (Qt.Key_Up, self._go_start),
            (Qt.Key_Down, self._go_end),
            (Qt.Key_Space, self.live_btn.toggle),
        ):
            sc = QShortcut(QKeySequence(key), self)
            sc.activated.connect(lambda f=fn: self._run_if_not_typing(f))
            self._board_shortcuts.append(sc)

    def show_guide(self) -> None:
        dlg = GuideDialog(self)
        dlg.exec()

    def show_about(self) -> None:
        dlg = AboutDialog(self)
        dlg.exec()

    def open_piece_selector(self) -> None:
        dlg = PieceSelectorDialog(self.settings.piece_set, self.settings.board_theme, self)
        dlg.pieceSetSelected.connect(self.set_piece_set)
        dlg.theme_selected.connect(self.set_board_theme)
        dlg.exec()

    def open_mistakes_trainer(self) -> None:
        dlg = MistakesDialog(
            self.storage,
            piece_set=self.settings.piece_set,
            board_theme=self.settings.board_theme,
            sound_player=self.sound,
            parent=self,
        )
        dlg.exec()

    def open_stats_dashboard(self) -> None:
        dlg = StatsDialog(self.storage, self)
        dlg.exec()

    def show_shortcuts_help(self) -> None:
        QMessageBox.information(self, t("shortcuts.title"), t("shortcuts.body"))

    # ---------- game loading ----------
    def _update_game_header(self) -> None:
        h = self.model.game.headers
        w_name, b_name = h.get("White", "?"), h.get("Black", "?")
        w_elo, b_elo = h.get("WhiteElo", ""), h.get("BlackElo", "")
        w_txt = f"{w_name} ({w_elo})" if w_elo else w_name
        b_txt = f"{b_name} ({b_elo})" if b_elo else b_name
        self.title.setText(f"{w_txt}  {t('app.vs')}  {b_txt}")
        opening = (
            self.game_review.opening
            if (self.game_review is not None and self.game_review.opening)
            else default_opening_book().identify(self.model.boards)
        )
        op_txt = f"{opening.eco} {opening.name}" if opening else h.get("Opening", "")
        bits = [h.get("Result", "*"), h.get("Date", "").replace("?", ""), h.get("Event", ""), op_txt]
        self.subtitle.setText("  ·  ".join(x for x in bits if x))

    def load_game(
        self,
        game: chess.pgn.Game,
        saved_analysis: Optional[GameAnalysis] = None,
        source: str = "pgn",
        source_id: str = "",
        time_class: str = "",
    ) -> None:
        self._cancel_active_job()
        self._token = self.service.cancel() or 0
        self._retry_ply = None
        self._game_source = source
        self._game_source_id = source_id
        self._game_time_class = time_class
        self.game_analysis = None
        self.game_review = None
        self._job_info_kind = ""
        self._pos_analyses.clear()
        self.review_panel.clear_review()
        self.job_bar.setVisible(False)
        self.cancel_job_btn.setEnabled(True)
        self.cancel_job_btn.setVisible(False)
        self.analyze_btn.setVisible(True)
        self.job_info.setVisible(False)

        # Auto-restore previously saved variations when reopening a game without inline variations
        if source != "history" and not _game_has_variations(game) and hasattr(self.storage, "load_saved_game_tree"):
            try:
                restored = self.storage.load_saved_game_tree(game)
                if restored is not None:
                    game = restored
            except Exception:
                logger.warning("Failed to restore saved variation tree", exc_info=True)

        self.model.set_game(game)
        self._has_loaded_game = True
        self._update_game_header()

        h = game.headers
        w_name, b_name = h.get("White", "?"), h.get("Black", "?")
        self.review_panel.set_players(w_name, b_name)
        user_low = (self.settings.chesscom_user or "").strip().lower()
        if user_low:
            if b_name.strip().lower() == user_low and w_name.strip().lower() != user_low:
                self.board.set_flipped(True)
                self.evalbar.set_flipped(True)
            elif w_name.strip().lower() == user_low and b_name.strip().lower() != user_low:
                self.board.set_flipped(False)
                self.evalbar.set_flipped(False)

        loaded = saved_analysis
        if loaded is None and self.model.moves:
            loaded = self.storage.find_saved_analysis(game)
        if loaded is not None and loaded.positions:
            self.game_analysis = loaded
            self._pos_analyses.update(loaded.positions)
            self._build_review()
            self._job_info_kind = "db"
            self._update_job_info()
            self.job_info.setVisible(True)
            self.statusBar().showMessage(t("engine.loaded_db_status"))
        else:
            self.evalbar.reset()
            self._fill_moves()
        self._goto(0, force=True)

    def import_chesscom(self) -> None:
        dlg = ChessComDialog(self.settings.chesscom_user, self.storage, self)
        if not dlg.exec() or dlg.selected_game is None:
            return
        cc = dlg.selected_game
        user = dlg.user_edit.text().strip()
        if user and user != self.settings.chesscom_user:
            self.settings.chesscom_user = user
            self.settings.save(self.storage)
        games = pgn_io.read_games(cc.pgn, limit=1)
        if not games:
            QMessageBox.warning(self, t("toolbar.chesscom"), t("chesscom.parse_pgn_err"))
            return
        want_flip = cc.user_color == "black"
        self.board.set_flipped(want_flip)
        self.evalbar.set_flipped(want_flip)
        self.load_game(games[0], source="chesscom", source_id=cc.url, time_class=cc.time_class)

    def import_lichess(self) -> None:
        dlg = LichessDialog(self.settings.lichess_user, self.storage, self)
        if not dlg.exec() or not dlg.selected_pgn:
            return
        user = dlg.user_edit.text().strip()
        if user and user != self.settings.lichess_user:
            self.settings.lichess_user = user
            self.settings.save(self.storage)
        games = pgn_io.read_games(dlg.selected_pgn, limit=1)
        if not games:
            QMessageBox.warning(self, t("toolbar.lichess"), t("chesscom.parse_pgn_err"))
            return
        if dlg.selected_game is not None:
            want_flip = dlg.selected_game.user_color == "black"
            self.board.set_flipped(want_flip)
            self.evalbar.set_flipped(want_flip)
            self.load_game(
                games[0],
                source="lichess",
                source_id=dlg.selected_game.url,
                time_class=dlg.selected_game.time_class,
            )
        else:
            self.load_game(games[0], source="lichess")

    def open_history(self) -> None:
        dlg = HistoryDialog(self.storage, self)
        if not dlg.exec() or dlg.selected_game_id is None:
            return
        loaded = self.storage.load_game_with_analysis(dlg.selected_game_id)
        if loaded is None:
            QMessageBox.warning(self, t("toolbar.history"), t("history.load_err"))
            return
        game, analysis = loaded
        self.load_game(game, saved_analysis=analysis, source="history")

    def edit_position(self) -> None:
        dlg = PositionEditorDialog(self.model.board, self, piece_set=self.settings.piece_set)
        if not dlg.exec() or not dlg.result_fen:
            return
        try:
            self.load_game(pgn_io.game_from_fen(dlg.result_fen), source="custom")
        except ValueError as e:
            QMessageBox.warning(self, t("editor.invalid_title"), str(e))

    def export_pgn(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self,
            t("pgn.export_title"),
            t("pgn.export_default_name"),
            t("pgn.export_filter"),
        )
        if not path:
            return
        text = pgn_io.export_annotated_pgn(self.model.game, self._pos_analyses, self.game_review)
        try:
            Path(path).write_text(text, encoding="utf-8")
            self.statusBar().showMessage(t("pgn.export_ok_fmt", path=path))
        except OSError as e:
            QMessageBox.warning(self, t("pgn.export_err_title"), str(e))

    def open_pgn(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, t("pgn.open_title"), "", t("pgn.open_filter")
        )
        if not path:
            return
        try:
            games = pgn_io.read_pgn_file(path)
        except OSError as e:
            QMessageBox.warning(self, t("pgn.open_err_title"), str(e))
            return
        self._load_games(games)

    def paste_pgn(self) -> None:
        self.tabs.setCurrentIndex(1)
        clip = QApplication.clipboard().text()
        if not self.pgn_input.toPlainText().strip() and ("[Event" in clip or "1." in clip):
            self.pgn_input.setPlainText(clip)
        self.pgn_input.setFocus()

    def _paste_clipboard_to_input(self) -> None:
        clip = QApplication.clipboard().text()
        if clip:
            self.pgn_input.setPlainText(clip)

    def load_pasted_pgn(self, auto_analyze: bool = False) -> None:
        text = self.pgn_input.toPlainText().strip()
        if not text:
            QMessageBox.information(self, t("toolbar.paste_pgn"), t("pgn.empty_msg"))
            return
        games = pgn_io.read_games(text)
        if not games:
            QMessageBox.information(self, t("toolbar.paste_pgn"), t("pgn.no_valid_pasted"))
            return
        self._load_games(games)
        self.tabs.setCurrentIndex(0)
        if auto_analyze and self.engine is not None and self.game_analysis is None:
            self.toggle_game_analysis()

    def import_fen(self) -> None:
        fen, ok = QInputDialog.getText(self, t("pgn.import_fen_title"), t("pgn.import_fen_prompt"))
        if ok and fen.strip():
            try:
                self.load_game(pgn_io.game_from_fen(fen))
            except ValueError as e:
                QMessageBox.warning(self, t("pgn.invalid_fen_title"), str(e))

    def new_game(self) -> None:
        self.load_game(chess.pgn.Game())
        self._has_loaded_game = False
        self.title.setText(t("app.new_game"))
        self.subtitle.setText(t("app.subtitle_empty"))

    def load_sample_game(self) -> None:
        games = pgn_io.read_games(SAMPLE_OPERA_GAME, limit=1)
        if games:
            self.tabs.setCurrentIndex(0)
            self.load_game(games[0], source="sample")
            self.statusBar().showMessage(t("pgn.sample_loaded"))

    def _load_games(self, games) -> None:
        if not games:
            QMessageBox.information(self, "PGN", t("pgn.no_valid_file"))
            return
        idx = 0
        if len(games) > 1:
            titles = [f"{i + 1}. {pgn_io.game_title(g)}" for i, g in enumerate(games)]
            choice, ok = QInputDialog.getItem(
                self,
                t("pgn.choose_title"),
                t("pgn.choose_prompt_fmt", count=len(games)),
                titles,
                0,
                False,
            )
            if not ok:
                return
            idx = titles.index(choice)
        self.load_game(games[idx])

    # ---------- move tree & navigation ----------
    def _fill_moves(self) -> None:
        self.move_tree.rebuild(self.model, self.game_review)

    def _play_sound_for_current_node(self) -> None:
        b_after = self.model.board
        lm = self.model.last_move
        if lm is None:
            self.sound.play("move")
            return
        if b_after.is_game_over():
            self.sound.play("game_end")
            return
        if b_after.is_check():
            self.sound.play("check")
            return
        if lm.promotion is not None:
            self.sound.play("promote")
            return
        info = self.model.get_node_info(self.model.current_node_id)
        san = info.san if info is not None else ""
        if "O-O" in san:
            self.sound.play("castle")
        elif "x" in san:
            self.sound.play("capture")
        else:
            self.sound.play("move")

    def _goto(self, ply: int, force: bool = False) -> None:
        if self._retry_ply is not None:
            self._retry_ply = None
        prev_ply = self.model.ply
        changed = self.model.go(ply)
        if changed or force:
            if changed and not force:
                if self.model.ply > 0:
                    self.sound.play_move(
                        self.model.boards[self.model.ply - 1],
                        self.model.moves[self.model.ply - 1],
                        self.model.board,
                    )
                elif prev_ply > 0:
                    self.sound.play("move")
            self._refresh_position()

    def _goto_node(self, node_id: int) -> None:
        if self._retry_ply is not None:
            self._retry_ply = None
        if self.model.go_to_node(node_id):
            self._play_sound_for_current_node()
            self._refresh_position()

    def _go_start(self) -> None:
        if self._retry_ply is not None:
            self._retry_ply = None
        if self.model.go_start():
            self.sound.play("move")
            self._refresh_position()

    def _go_end(self) -> None:
        if self._retry_ply is not None:
            self._retry_ply = None
        changed = self.model.go_branch_end() if self.model.in_variation else self.model.go_end()
        if changed:
            self._play_sound_for_current_node()
            self._refresh_position()

    def _prev_move(self) -> None:
        if self._retry_ply is not None:
            self._retry_ply = None
        if self.model.step_back():
            self.sound.play("move")
            self._refresh_position()

    def _next_move(self) -> None:
        if self._retry_ply is not None:
            self._retry_ply = None
        b_before = self.model.board.copy()
        if self.model.step_forward():
            lm = self.model.last_move
            if lm is not None:
                self.sound.play_move(b_before, lm, self.model.board)
            else:
                self.sound.play("move")
            self._refresh_position()

    def _update_variation_banner(self) -> None:
        if not self.model.in_variation:
            self.variation_banner.setVisible(False)
            return
        anchor_board = self.model.boards[self.model.variation_anchor_ply]
        move_num = anchor_board.fullmove_number
        base = t("variation.banner_fmt", move=move_num)
        var_sans = self.model.variation_san()
        if var_sans:
            trail = " ".join(var_sans[-4:])
            self.variation_lbl.setText(f"{base}  \u2066({trail})\u2069")
        else:
            self.variation_lbl.setText(base)
        self.variation_banner.setVisible(True)

    def _exit_variation(self) -> None:
        if not self.model.in_variation:
            return
        self.model.return_to_mainline()
        self._refresh_position()

    def _persist_variations(self) -> None:
        if not self._has_loaded_game:
            return
        try:
            self.storage.save_variations(
                self.model.game,
                source=self._game_source,
                source_id=self._game_source_id,
                time_class=self._game_time_class,
            )
        except Exception as exc:
            logger.warning("Failed to save variations to SQLite: %s", exc, exc_info=True)
            self.statusBar().showMessage(t("variation.save_err_fmt", err=str(exc)))

    def _on_promote_variation(self, node_id: int) -> None:
        if self.model.promote_variation(node_id):
            self._persist_variations()
            self._fill_moves()
            self._refresh_position(animate=False)

    def _on_delete_variation(self, node_id: int) -> None:
        if self.model.delete_variation(node_id):
            self._persist_variations()
            self._fill_moves()
            self._refresh_position(animate=False)

    def _on_truncate_from_node(self, node_id: int) -> None:
        if self.model.delete_from_node(node_id):
            self._persist_variations()
            self._fill_moves()
            self._refresh_position(animate=False)

    def _on_user_move(self, move: chess.Move) -> None:
        if self._retry_ply is not None:
            b_before = self.model.boards[self._retry_ply - 1]
            b_after = b_before.copy()
            b_after.push(move)
            self.sound.play_move(b_before, move, b_after)
            self._handle_retry_move(move)
            return

        b_before = self.model.board.copy()

        # Loaded game: non-destructive multi-level variation exploration (mainline immutable)
        if self._has_loaded_game:
            existed = any(c.move_uci == move.uci() for c in self.model.get_child_choices())
            new_id = self.model.play_move(move)
            if new_id is not None:
                self.sound.play_move(b_before, move, self.model.board)
                if not existed:
                    info = self.model.get_node_info(new_id)
                    if info is None or not info.is_ephemeral:
                        self._persist_variations()
                    self._fill_moves()
                self._refresh_position()
            return

        # Blank New Game scratchpad: extend mainline cleanly on self.model.game
        prev_moves = list(self.model.moves)
        self.model.push_user(move)
        self.sound.play_move(b_before, move, self.model.board)
        if self.model.moves != prev_moves:
            self._cancel_active_job()
            self.game_analysis = None
            self.game_review = None
            self.review_panel.clear_review()
            self._pos_analyses = {k: v for k, v in self._pos_analyses.items() if k < self.model.ply}
        self._fill_moves()
        self._refresh_position()

    def _flip(self) -> None:
        self.board.set_flipped(not self.board.flipped)
        self.evalbar.set_flipped(self.board.flipped)

    def _is_blind_hidden(self) -> bool:
        if self.model.in_variation or self.game_review is None:
            return False
        return self._retry_ply is not None or self.review_panel.is_ply_blind(self.model.ply)

    def _show_blind_hidden_engine_lines(self) -> None:
        self.engine_lines.setText(
            f"<div style='color:#94a3b8; font-style:italic;'>"
            f"{html.escape(t('coach.blind_hidden_engine'))}</div>"
        )

    def _on_reveal_ply(self, ply: int) -> None:
        if self._retry_ply is not None and self._retry_ply == ply:
            self._retry_ply = None
            self.model.go(ply)
        self._refresh_position(animate=False)

    def _refresh_position(self, animate: bool = True) -> None:
        self._update_variation_banner()
        in_var = self.model.in_variation
        b = self.model.board
        self.board.set_position(b, self.model.last_move, animate=animate)
        self.board.set_arrows([])
        self.board.set_badge(None, None)

        cur_id = self.model.current_node_id
        self.move_tree.set_current_node(cur_id if cur_id else None)

        if self.game_review is not None:
            if in_var:
                self._retry_ply = None
                self.review_panel.show_variation_state()
            elif self._retry_ply is not None and self.model.ply == self._retry_ply - 1:
                mr_retry = self.game_review.move_at(self._retry_ply)
                if mr_retry is not None:
                    self.review_panel.show_retry_prompt(mr_retry)
                else:
                    self._retry_ply = None
                    self.review_panel.show_ply(self.model.ply)
            else:
                self._retry_ply = None
                self.review_panel.show_ply(self.model.ply)
                mr = self.game_review.move_at(self.model.ply)
                if mr is not None and self.model.last_move is not None:
                    self.board.set_badge(self.model.last_move.to_square, mr.move_class)
        else:
            self._retry_ply = None
        blind_hidden = self._is_blind_hidden()
        if blind_hidden:
            self._show_blind_hidden_engine_lines()
            if self._retry_ply is None and self.model.last_move is not None:
                self.board.set_arrows(
                    [(self.model.last_move.from_square, self.model.last_move.to_square, "#e6912c")]
                )
        elif not self.engine:
            self.engine_lines.setText(t("engine.no_engine"))
        if b.is_game_over():
            res = b.result()
            if res == "1/2-1/2":
                self.evalbar.set_score(0, None)
            else:
                self.evalbar.set_score(None, 1 if res == "1-0" else -1)
            self.engine_status.setText(
                t("engine.game_over_mate") if b.is_checkmate() else t("engine.game_over_draw")
            )
            self._token = self.service.cancel() or 0
            return
        saved = None if in_var else self._pos_analyses.get(self.model.ply)
        if saved is not None and saved.lines:
            self._display_analysis(saved)
            d, _, _ = self.settings.effective()
            if self.service.is_job_running():
                return
            if saved.target_depth >= d and saved.multipv == self.settings.multipv:
                self._token = self.service.cancel() or 0
                return
        if self.service.is_job_running():
            self.engine_status.setText(t("engine.analyzing_game"))
            return
        if self.engine and self.settings.live_analysis:
            self._request()
        else:
            self._token = self.service.cancel() or 0
            if saved is None or not saved.lines:
                self.evalbar.reset()
                if blind_hidden:
                    self._show_blind_hidden_engine_lines()
                else:
                    self.engine_lines.setText("" if self.engine else t("engine.no_engine"))
            self.engine_status.setText(
                t("engine.live_off") if self.engine else t("engine.unavailable")
            )

    # ---------- analysis ----------
    def _sync_preset_combo(self) -> None:
        self.preset.blockSignals(True)
        self.preset.clear()
        for k, (_lbl, d, _th, _h) in PRESETS.items():
            self.preset.addItem(t("preset.option_fmt", label=preset_label(k), depth=d), k)
        if self.settings.custom:
            self.preset.addItem(
                t("preset.option_fmt", label=t("preset.custom"), depth=self.settings.depth),
                "__custom__",
            )
            self.preset.setCurrentIndex(self.preset.count() - 1)
        else:
            idx = self.preset.findData(self.settings.preset)
            self.preset.setCurrentIndex(max(0, idx))
        self.preset.blockSignals(False)

    def _request(self) -> None:
        d, th, h = self.settings.effective()
        self.engine.set_options(th, h)
        tl = self.settings.time_limit_s or None
        self._token = self.service.request(self.model.board, d, self.settings.multipv, tl)
        if self._token:
            self.engine_status.setText(
                t("engine.analyzing_pos_fmt", depth=d, threads=th, hash_mb=h)
            )

    def _format_engine_lines_html(self, a: PositionAnalysis) -> str:
        board = chess.Board(a.fen)
        rows = []
        for ln in a.lines:
            try:
                san = board.variation_san(list(ln.pv[:8]))
            except ValueError:
                san = " ".join(m.uci() for m in ln.pv[:8])
            if (ln.mate or 0) > 0 or (ln.cp or 0) > 30:
                bg, fg = "#173326", "#86efac"
            elif (ln.mate or 0) < 0 or (ln.cp or 0) < -30:
                bg, fg = "#3a1d22", "#fca5a5"
            else:
                bg, fg = "#263044", "#f1f5f9"
            score_txt = html.escape(evalutil.format_score(ln.cp, ln.mate))
            san_txt = html.escape(san)
            rows.append(
                f"<tr>"
                f"<td style='background-color:{bg}; color:{fg}; padding:1px 6px; "
                f"text-align:center; white-space:nowrap; vertical-align:middle;' width='54'>"
                f"<b style='color:{fg}; font-size:11px;'>{score_txt}</b></td>"
                f"<td style='color:#e2e8f0; padding:1px 0 1px 6px; vertical-align:middle; "
                f"font-size:12px;'>{san_txt}</td>"
                f"</tr>"
            )
        return (
            "<table dir='ltr' border='0' cellspacing='2' cellpadding='0'>"
            + "".join(rows) + "</table>"
        )

    def _display_analysis(self, a: PositionAnalysis) -> None:
        if not a.lines:
            return
        top = a.top
        self.evalbar.set_score(top.cp, top.mate)
        if self._is_blind_hidden():
            self._show_blind_hidden_engine_lines()
            arrows = []
            if (
                self._retry_ply is None
                and not self.model.in_variation
                and self.model.last_move is not None
            ):
                arrows = [(self.model.last_move.from_square, self.model.last_move.to_square, "#e6912c")]
            self.board.set_arrows(arrows)
        else:
            self.engine_lines.setText(self._format_engine_lines_html(a))
            best = top.best
            arrows = [(best.from_square, best.to_square, "#6aa84f")] if best else []
            if not self.model.in_variation and self.game_review is not None:
                mr = self.game_review.move_at(self.model.ply)
                if mr is not None and mr.move_class in BAD_CLASSES and mr.best_move is not None:
                    arrows = [(mr.best_move.from_square, mr.best_move.to_square, "#6aa84f")]
                    if self.model.last_move is not None:
                        arrows.append((self.model.last_move.from_square, self.model.last_move.to_square, "#e6912c"))
            self.board.set_arrows(arrows)
        tag = t("engine.cache_tag") if a.from_cache else ("" if a.finished else "…")
        self.engine_status.setText(
            t(
                "engine.status_fmt",
                engine=a.engine_name or "Stockfish",
                depth=a.depth,
                target=a.target_depth,
                tag=tag,
            )
        )

    def _show_engine_error(self, msg: str) -> None:
        self.engine_status.setText(t("engine.error"))
        self.engine_lines.setText(
            f"<div dir='ltr' style='text-align:left; color:#fca5a5'>{html.escape(msg)}</div>"
        )

    def _on_analysis(self, token: int, a: PositionAnalysis) -> None:
        if token != self._token or not a.lines:
            return
        if _epd_key(a.fen) != _epd_key(self.model.board.fen()):
            return
        if a.finished and not self.model.in_variation:
            self._pos_analyses[self.model.ply] = a
        self._display_analysis(a)

    def _on_failed(self, token: int, msg: str) -> None:
        if token != self._token:
            return
        self._show_engine_error(msg)

    def _on_preset(self) -> None:
        data = self.preset.currentData()
        if data == "__custom__":
            return
        self.settings.preset, self.settings.custom = data, False
        self.settings.save(self.storage)
        self._sync_preset_combo()
        if (
            self.engine
            and self.settings.live_analysis
            and not self.service.is_job_running()
            and not self.model.board.is_game_over()
        ):
            self._request()

    def _on_live_toggle(self, on: bool) -> None:
        self.settings.live_analysis = on
        self.settings.save(self.storage)
        self._refresh_position(animate=False)

    def open_settings(self) -> None:
        prev_lang = self.settings.language
        dlg = SettingsDialog(self.settings, self)
        if not dlg.exec():
            return
        dlg.apply_to(self.settings)
        self.settings.save(self.storage)
        self._apply_settings(lang_changed=(self.settings.language != prev_lang))

    def _apply_settings(self, lang_changed: bool = False) -> None:
        d, th, h = self.settings.effective()
        new_path = find_stockfish(self.settings.stockfish_path)
        if new_path != self._engine_path:
            self._cancel_active_job()
            self._token = self.service.cancel() or 0
            self._engine_path = new_path
            self.engine = StockfishEngine(new_path, th, h) if new_path else None
            self.service.set_engine(self.engine)
            self.analyze_btn.setEnabled(self.engine is not None)
        elif self.engine is not None:
            self.engine.set_options(th, h)

        self.sound.set_enabled(self.settings.sound_enabled)
        self.sound.set_volume(self.settings.sound_volume)
        self.sound.set_sound_pack(self.settings.sound_pack)
        self.sound.set_capture_sound(self.settings.capture_sound)
        self._update_sound_button()
        self.board.set_piece_set(self.settings.piece_set)
        self.board.set_board_theme(self.settings.board_theme)

        if lang_changed:
            self.set_app_language(self.settings.language)
        else:
            self._sync_preset_combo()
            self._refresh_position(animate=False)

    def _update_job_info(self) -> None:
        if self._job_info_kind == "db" and self.game_analysis is not None:
            self.job_info.setText(
                t(
                    "engine.loaded_db_fmt",
                    count=len(self.game_analysis.positions),
                    depth=self.game_analysis.target_depth,
                    engine=self.game_analysis.engine_name or "Stockfish",
                )
            )
        elif self._job_info_kind == "done" and self.game_analysis is not None:
            self.job_info.setText(
                t(
                    "engine.job_done_fmt",
                    count=len(self.game_analysis.positions),
                    elapsed=format_duration(self.game_analysis.elapsed_s),
                    depth=self.game_analysis.target_depth,
                )
            )
        elif self._job_info_kind == "cancelled" and self.game_analysis is not None:
            self.job_info.setText(
                t(
                    "engine.job_cancelled_fmt",
                    done=len(self.game_analysis.positions),
                    total=len(self.model.boards),
                )
            )
        elif self._job_info_kind == "failed":
            self.job_info.setText(t("engine.job_failed"))

    @staticmethod
    def _format_job_bar_text(done: int, total: int, eta: str) -> str:
        pct = int(round((done / total) * 100)) if total > 0 else 0
        if eta and eta != "--:--":
            return f"{pct}% · {done}/{total} · {eta}"
        return f"{pct}% · {done}/{total}"

    # ---------- full game analysis ----------
    def toggle_game_analysis(self) -> None:
        if self.service.is_job_running():
            self._cancel_active_job(invalidate_signals=False)
            return
        if not self.engine:
            QMessageBox.warning(self, t("engine.unavailable"), t("engine.no_engine"))
            return
        d, th, h = self.settings.effective()
        self.engine.set_options(th, h)
        tl = self.settings.time_limit_s or None
        self.game_analysis = None
        self._job_info_kind = ""
        total = len(self.model.boards)
        self.job_bar.setRange(0, total)
        self.job_bar.setValue(0)
        self.job_bar.setFormat(self._format_job_bar_text(0, total, "--:--"))
        self.analyze_btn.setVisible(False)
        self.job_info.setVisible(False)
        self.job_bar.setVisible(True)
        self.cancel_job_btn.setEnabled(True)
        self.cancel_job_btn.setVisible(True)
        self.top_scroll.ensureWidgetVisible(self.job_bar)
        self.statusBar().showMessage(t("engine.job_started_fmt", total=total, depth=d))
        self._job_id = self.service.start_job(self.model.boards, d, self.settings.multipv, tl)

    def _cancel_active_job(self, *, invalidate_signals: bool = True) -> None:
        was_running = self.service.is_job_running()
        new_id = self.service.cancel_job(bump_id=invalidate_signals) or 0
        if invalidate_signals:
            self._job_id = new_id
            self.job_bar.setVisible(False)
            self.cancel_job_btn.setEnabled(True)
            self.cancel_job_btn.setVisible(False)
            self.analyze_btn.setVisible(True)
        if was_running:
            self.cancel_job_btn.setEnabled(False)
            self.statusBar().showMessage(t("engine.job_cancelling"))
            if not invalidate_signals and not self.service.is_job_running():
                # Job was still queued (never entered _run_job), so job_cancelled won't fire
                self.job_bar.setVisible(False)
                self.cancel_job_btn.setEnabled(True)
                self.cancel_job_btn.setVisible(False)
                self.analyze_btn.setVisible(True)
                self._refresh_position(animate=False)

    def _on_job_position(self, job_id: int, ply: int, a: PositionAnalysis) -> None:
        if job_id != self._job_id:
            return
        self._pos_analyses[ply] = a
        if ply == self.model.ply and not self.model.in_variation and a.lines:
            self._display_analysis(a)

    def _on_job_progress(self, job_id: int, p: JobProgress) -> None:
        if job_id != self._job_id:
            return
        self.job_bar.setRange(0, p.total)
        self.job_bar.setValue(p.done)
        eta = format_duration(p.eta_s)
        self.job_bar.setFormat(self._format_job_bar_text(p.done, p.total, eta))
        self.job_info.setVisible(False)

    def _on_job_finished(self, job_id: int, res: GameAnalysis) -> None:
        if job_id != self._job_id:
            return
        self.game_analysis = res
        self._pos_analyses.update(res.positions)
        self.analyze_btn.setText(t("engine.analyze_game"))
        self.analyze_btn.setVisible(True)
        self.cancel_job_btn.setEnabled(True)
        self.cancel_job_btn.setVisible(False)
        self.job_bar.setValue(self.job_bar.maximum())
        self.job_bar.setVisible(False)
        self._job_info_kind = "done"
        self._update_job_info()
        self.job_info.setVisible(True)
        self.statusBar().showMessage(t("engine.job_done_status"))
        self._build_review()
        try:
            self.storage.save_game_analysis(
                self.model.game,
                res,
                self.game_review,
                source=self._game_source,
                source_id=self._game_source_id,
                time_class=self._game_time_class,
            )
        except Exception:
            logger.warning("Failed to save game analysis to SQLite", exc_info=True)
            self.statusBar().showMessage(t("engine.save_db_err"))
        self._refresh_position(animate=False)

    def _build_review(self) -> None:
        if not self.model.moves or not self._pos_analyses:
            return
        h = self.model.game.headers

        def _elo(k: str) -> Optional[int]:
            v = h.get(k, "")
            return int(v) if v.isdigit() else None

        self.game_review = review_game(
            self.model.boards,
            self.model.moves,
            self._pos_analyses,
            self._review_criteria,
            white_elo=_elo("WhiteElo"),
            black_elo=_elo("BlackElo"),
            time_control=h.get("TimeControl", ""),
            event=h.get("Event", ""),
        )
        self.review_panel.set_players(h.get("White", ""), h.get("Black", ""))
        self.review_panel.set_review(self.game_review)
        self._rebalance_review_splitter()
        if self.game_review.opening:
            self._update_game_header()
        self._fill_moves()

    def _rebalance_review_splitter(self) -> None:
        # Rebalance vertical splitter so coach card, review summary, and move tree stay comfortable
        total_h = sum(self.right_splitter.sizes())
        if total_h > 300:
            bottom_min = 165
            desired_top = max(275, int(total_h * 0.60))
            top_h = min(desired_top, total_h - bottom_min)
            self.right_splitter.setSizes([top_h, total_h - top_h])
        elif total_h == 0:
            self.right_splitter.setSizes([285, 210])
        self.top_scroll.verticalScrollBar().setValue(0)

    # ---------- retry mode ----------
    def _start_retry(self, ply: int) -> None:
        if not self.game_review:
            return
        mr = self.game_review.move_at(ply)
        if mr is None or mr.move_class not in BAD_CLASSES:
            return
        self._token = self.service.cancel() or 0
        self._retry_ply = ply
        self.model.go(ply - 1)
        self.board.set_position(self.model.board, self.model.last_move)
        self.board.set_arrows([])
        self.board.set_badge(None, None)
        self._show_blind_hidden_engine_lines()
        self.review_panel.show_retry_prompt(mr)

    def _exit_retry(self) -> None:
        target = self._retry_ply if self._retry_ply is not None else self.model.ply
        self._retry_ply = None
        self.model.go(target)
        self._refresh_position()

    def _handle_retry_move(self, move: chess.Move) -> None:
        ply = self._retry_ply
        if ply is None or self.game_review is None:
            return
        mr: Optional[MoveReview] = self.game_review.move_at(ply)
        if mr is None:
            return
        b_before = self.model.boards[ply - 1]
        tried_san = b_before.san(move)
        an_before = self._pos_analyses.get(ply - 1)
        was_blind = self.review_panel.is_ply_blind(ply)
        side = t("app.white") if mr.mover == chess.WHITE else t("app.black")

        solved = False
        if mr.best_move and move == mr.best_move:
            solved = True
            fb = t("review.retry_best_fmt", tried=tried_san)
            self.board.set_arrows([(move.from_square, move.to_square, "#6aa84f")])
        elif move.uci() == mr.uci:
            fb = t("review.retry_same_fmt", tried=tried_san)
            self.board.set_arrows([(move.from_square, move.to_square, "#e6912c")])
        else:
            matched_line = None
            if an_before:
                for ln in an_before.lines:
                    if ln.best == move:
                        matched_line = ln
                        break
            if matched_line is not None and an_before and an_before.top:
                wp_top = evalutil.bar_fraction(an_before.top.cp, an_before.top.mate)
                wp_try = evalutil.bar_fraction(matched_line.cp, matched_line.mate)
                if mr.mover == chess.BLACK:
                    wp_top, wp_try = 1.0 - wp_top, 1.0 - wp_try
                if (wp_top - wp_try) <= self._review_criteria.good_max_wp_loss:
                    solved = True
                    fb = t(
                        "review.retry_good_fmt",
                        tried=tried_san,
                        played=mr.san,
                        best=mr.best_san,
                    )
                    arrows = [(move.from_square, move.to_square, "#96bc4b")]
                    if mr.best_move is not None and mr.best_move != move:
                        arrows.append((mr.best_move.from_square, mr.best_move.to_square, "#6aa84f"))
                    self.board.set_arrows(arrows)
                else:
                    fb = (
                        f"\u2066{tried_san}\u2069 — {t('review.retry_prompt_fmt', side=side, san=mr.san)}"
                        if was_blind
                        else t("review.retry_weak_fmt", tried=tried_san, best=mr.best_san)
                    )
                    self.board.set_arrows([(move.from_square, move.to_square, "#f7c631")])
            else:
                fb = (
                    f"\u2066{tried_san}\u2069 — {t('review.retry_prompt_fmt', side=side, san=mr.san)}"
                    if was_blind
                    else t("review.retry_miss_fmt", tried=tried_san, best=mr.best_san)
                )
                self.board.set_arrows([])

        if solved:
            self.review_panel.reveal_ply(ply)
            if an_before is not None and an_before.lines:
                self.engine_lines.setText(self._format_engine_lines_html(an_before))
        else:
            self._show_blind_hidden_engine_lines()

        self.review_panel.show_retry_prompt(mr, feedback=fb)

    def _on_job_cancelled(self, job_id: int, res: GameAnalysis) -> None:
        if job_id != self._job_id:
            return
        self.game_analysis = res
        self._pos_analyses.update(res.positions)
        self.analyze_btn.setText(t("engine.analyze_game"))
        self.analyze_btn.setVisible(True)
        self.cancel_job_btn.setEnabled(True)
        self.cancel_job_btn.setVisible(False)
        self.job_bar.setVisible(False)
        self._job_info_kind = "cancelled"
        self._update_job_info()
        self.job_info.setVisible(True)
        self.statusBar().showMessage(t("engine.job_cancelled_status"))
        self._refresh_position(animate=False)

    def _on_job_failed(self, job_id: int, msg: str) -> None:
        if job_id != self._job_id:
            return
        self.analyze_btn.setText(t("engine.analyze_game"))
        self.analyze_btn.setVisible(True)
        self.cancel_job_btn.setEnabled(True)
        self.cancel_job_btn.setVisible(False)
        self.job_bar.setVisible(False)
        self._job_info_kind = "failed"
        self._update_job_info()
        self.job_info.setVisible(True)
        self._show_engine_error(msg)
        self.statusBar().showMessage(t("engine.job_failed_status"))

    def closeEvent(self, e) -> None:
        app = QApplication.instance()
        if app is not None:
            try:
                app.focusChanged.disconnect(self._on_focus_changed)
            except (RuntimeError, TypeError):
                pass
        self.board._anim.stop()
        self.evalbar._anim.stop()
        self.settings.save(self.storage)
        self.service.shutdown()
        super().closeEvent(e)
