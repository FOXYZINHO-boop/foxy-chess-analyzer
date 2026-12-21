"""Janela principal: tabuleiro + barra de avaliação + painel de análise e lances."""
from __future__ import annotations
from pathlib import Path
from typing import Optional
import chess, chess.pgn
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QComboBox, QFileDialog, QFrame, QHBoxLayout, QInputDialog,
                               QLabel, QMainWindow, QMessageBox, QPlainTextEdit, QDialog, QDialogButtonBox, QProgressBar,
                               QPushButton, QSizePolicy, QSplitter, QTabWidget, QTableWidget, QTableWidgetItem, QToolBar,
                               QVBoxLayout, QWidget, QHeaderView)
from .. import evalutil, pgn_io
from ..analysis_job import GameAnalysis, JobProgress, format_duration
from ..analysis_service import AnalysisService
from ..config import PRESETS, Settings
from ..engine import PositionAnalysis, StockfishEngine
from ..game import GameModel
from ..paths import find_stockfish
from ..review import BAD_CLASSES, GameReview, MoveReview, ReviewCriteria, default_opening_book, review_game
from ..sound import SoundPlayer
from ..storage import Storage
from .app_icon import create_app_icon
from .badges import badge_icon
from .board import BoardWidget
from .chesscom_dialog import ChessComDialog
from .evalbar import EvalBar
from .history_dialog import HistoryDialog
from .position_editor import PositionEditorDialog
from .review_panel import ReviewPanel
from .settings_dialog import SettingsDialog

NO_ENGINE_MSG = ("Stockfish não encontrado.\nExecute:  python scripts/fetch_stockfish.py\n"
                 "ou selecione o executável em Configurações (Ctrl+,).")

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


class MainWindow(QMainWindow):
    def __init__(self, settings: Optional[Settings] = None, storage: Optional[Storage] = None):
        super().__init__()
        self.setWindowTitle("Foxy Chess Analyzer")
        self.setWindowIcon(create_app_icon())
        self.resize(1200, 780)
        self.setMinimumSize(820, 560)
        self.storage = storage or Storage()
        self.settings = settings or Settings.load(self.storage)
        self.sound = SoundPlayer(enabled=self.settings.sound_enabled)
        self.model = GameModel()
        self._token = 0
        self._job_id = 0
        self.game_analysis: Optional[GameAnalysis] = None
        self.game_review: Optional[GameReview] = None
        self._pos_analyses: dict[int, PositionAnalysis] = {}
        self._retry_ply: Optional[int] = None
        self._review_criteria = ReviewCriteria()
        self._game_source = "pgn"
        self._game_source_id = ""
        self._game_time_class = ""
        d, t, h = self.settings.effective()
        self._engine_path = find_stockfish(self.settings.stockfish_path)
        self.engine = StockfishEngine(self._engine_path, t, h) if self._engine_path else None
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
        self._refresh_position()
        if not self.engine:
            self.engine_lines.setText(NO_ENGINE_MSG)

    # ---------- construção ----------
    def _build_ui(self) -> None:
        root = QWidget(); self.setCentralWidget(root)
        lay = QHBoxLayout(root); lay.setContentsMargins(10, 10, 10, 10); lay.setSpacing(8)

        splitter = QSplitter(Qt.Horizontal)
        splitter.setHandleWidth(6)
        lay.addWidget(splitter)

        left_w = QWidget()
        left_lay = QHBoxLayout(left_w)
        left_lay.setContentsMargins(0, 0, 0, 0)
        left_lay.setSpacing(8)
        self.evalbar = EvalBar()
        self.evalbar.setAccessibleName("Barra de avaliação")
        self.board = BoardWidget()
        self.board.moveMade.connect(self._on_user_move)
        left_lay.addWidget(self.evalbar)
        left_lay.addWidget(self.board, 1)
        splitter.addWidget(left_w)

        right_w = QWidget()
        right_w.setMinimumWidth(360)
        side_root = QVBoxLayout(right_w)
        side_root.setContentsMargins(4, 0, 0, 0)
        side_root.setSpacing(8)
        splitter.addWidget(right_w)
        splitter.setStretchFactor(0, 5)
        splitter.setStretchFactor(1, 3)
        splitter.setSizes([740, 440])

        card = QFrame(); card.setObjectName("card"); cl = QVBoxLayout(card)
        cl.setContentsMargins(12, 10, 12, 10); cl.setSpacing(3)
        self.title = QLabel("Nova partida"); self.title.setObjectName("title"); self.title.setWordWrap(True)
        self.subtitle = QLabel("Cole um PGN ou importe do Chess.com para revisar"); self.subtitle.setObjectName("muted"); self.subtitle.setWordWrap(True)
        cl.addWidget(self.title); cl.addWidget(self.subtitle)
        side_root.addWidget(card)

        self.tabs = QTabWidget()
        side_root.addWidget(self.tabs, 1)

        # ---- Aba 1: Revisão & Lances ----
        tab_rev = QWidget()
        side = QVBoxLayout(tab_rev)
        side.setContentsMargins(0, 4, 0, 0)
        side.setSpacing(8)

        card2 = QFrame(); card2.setObjectName("card"); c2 = QVBoxLayout(card2)
        c2.setContentsMargins(10, 10, 10, 10); c2.setSpacing(6)
        row = QHBoxLayout(); row.setSpacing(6)
        self.preset = QComboBox()
        self._sync_preset_combo()
        self.preset.currentIndexChanged.connect(self._on_preset)
        self.live_btn = QPushButton("Ao vivo"); self.live_btn.setCheckable(True)
        self.live_btn.setCursor(Qt.PointingHandCursor)
        self.live_btn.setToolTip("Ativar ou pausar análise ao vivo (Espaço)")
        self.live_btn.setChecked(self.settings.live_analysis)
        self.live_btn.toggled.connect(self._on_live_toggle)
        self.cfg_btn = QPushButton("Config…")
        self.cfg_btn.setCursor(Qt.PointingHandCursor)
        self.cfg_btn.setToolTip("Configurações do motor (Ctrl+,)")
        self.cfg_btn.clicked.connect(self.open_settings)
        row.addWidget(self.preset, 1); row.addWidget(self.live_btn); row.addWidget(self.cfg_btn)
        c2.addLayout(row)

        job_row = QHBoxLayout()
        self.analyze_btn = QPushButton("Analisar partida")
        self.analyze_btn.setObjectName("primary")
        self.analyze_btn.setCursor(Qt.PointingHandCursor)
        self.analyze_btn.setEnabled(self.engine is not None)
        self.analyze_btn.clicked.connect(self.toggle_game_analysis)
        job_row.addWidget(self.analyze_btn)
        c2.addLayout(job_row)

        self.job_bar = QProgressBar()
        self.job_bar.setVisible(False)
        self.job_info = QLabel(""); self.job_info.setObjectName("muted")
        self.job_info.setVisible(False)
        c2.addWidget(self.job_bar)
        c2.addWidget(self.job_info)

        self.engine_status = QLabel("Motor parado"); self.engine_status.setObjectName("muted")
        self.engine_lines = QLabel(""); self.engine_lines.setWordWrap(True)
        self.engine_lines.setTextFormat(Qt.RichText); self.engine_lines.setMinimumHeight(82)
        self.engine_lines.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        c2.addWidget(self.engine_status); c2.addWidget(self.engine_lines)
        side.addWidget(card2)

        self.review_panel = ReviewPanel()
        self.review_panel.plySelected.connect(self._goto)
        self.review_panel.retryRequested.connect(self._start_retry)
        self.review_panel.retryCancelled.connect(self._exit_retry)
        side.addWidget(self.review_panel)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["#", "Brancas", "Pretas"])
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(28)
        self.table.setAlternatingRowColors(True)
        self.table.setCursor(Qt.PointingHandCursor)
        self.table.setMouseTracking(True)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setFocusPolicy(Qt.NoFocus)
        self.table.setShowGrid(False)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.Stretch); hh.setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.cellClicked.connect(self._on_cell)
        side.addWidget(self.table, 1)

        nav = QHBoxLayout(); nav.setSpacing(6)
        for text, tip, fn in (
            ("|<", "Início (Home)", lambda: self._goto(0)),
            ("‹", "Lance anterior (←)", lambda: self._goto(self.model.ply - 1)),
            ("›", "Próximo lance (→)", lambda: self._goto(self.model.ply + 1)),
            (">|", "Fim (End)", lambda: self._goto(10**6)),
            ("Inverter", "Inverter tabuleiro (F)", self._flip),
        ):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.setCursor(Qt.PointingHandCursor)
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(fn)
            nav.addWidget(b)
        side.addLayout(nav)
        self.tabs.addTab(tab_rev, "Revisão e Lances")

        # ---- Aba 2: Colar PGN direto ----
        tab_pgn = QWidget()
        pl = QVBoxLayout(tab_pgn)
        pl.setContentsMargins(0, 6, 0, 0)
        pl.setSpacing(8)

        pgn_hdr = QLabel("Cole abaixo o PGN completo da sua partida (Chess.com, Lichess ou arquivo):")
        pgn_hdr.setObjectName("muted")
        pgn_hdr.setWordWrap(True)
        pl.addWidget(pgn_hdr)

        self.pgn_input = QPlainTextEdit()
        self.pgn_input.setAccessibleName("Campo para colar PGN")
        self.pgn_input.setPlaceholderText(
            '[Event "Live Chess"]\n[White "JogadorA"]\n[Black "JogadorB"]\n[Result "1-0"]\n\n1. e4 e5 2. Nf3 Nc6 ...'
        )
        pl.addWidget(self.pgn_input, 1)

        pgn_tools = QHBoxLayout(); pgn_tools.setSpacing(6)
        paste_clip_btn = QPushButton("Colar da área de transferência")
        paste_clip_btn.clicked.connect(self._paste_clipboard_to_input)
        clear_pgn_btn = QPushButton("Limpar")
        clear_pgn_btn.clicked.connect(self.pgn_input.clear)
        pgn_tools.addWidget(paste_clip_btn, 1)
        pgn_tools.addWidget(clear_pgn_btn)
        pl.addLayout(pgn_tools)

        pgn_acts = QHBoxLayout(); pgn_acts.setSpacing(6)
        load_only_btn = QPushButton("Carregar partida")
        load_only_btn.clicked.connect(lambda: self.load_pasted_pgn(auto_analyze=False))
        load_analyze_btn = QPushButton("Carregar e analisar")
        load_analyze_btn.setObjectName("primary")
        load_analyze_btn.clicked.connect(lambda: self.load_pasted_pgn(auto_analyze=True))
        pgn_acts.addWidget(load_only_btn)
        pgn_acts.addWidget(load_analyze_btn, 1)
        pl.addLayout(pgn_acts)

        self.tabs.addTab(tab_pgn, "Colar PGN")
        self.statusBar().showMessage("Pronto")

    def _build_toolbar(self) -> None:
        tb = QToolBar("Ações rápidas", self)
        tb.setMovable(False)
        tb.setFloatable(False)
        self.addToolBar(Qt.TopToolBarArea, tb)
        for text, tip, fn in (
            ("Colar PGN", "Abrir área para colar PGN (Ctrl+V)", self.paste_pgn),
            ("Abrir PGN", "Abrir arquivo .pgn (Ctrl+O)", self.open_pgn),
            ("Chess.com", "Importar partidas públicas do Chess.com (Ctrl+I)", self.import_chesscom),
            ("Exemplo", "Carregar partida clássica de exemplo (Opera Game, 1858)", self.load_sample_game),
            ("Histórico", "Abrir revisões salvas no banco local (Ctrl+H)", self.open_history),
            ("Editar posição", "Montar posição personalizada / FEN (Ctrl+E)", self.edit_position),
            ("Exportar PGN", "Exportar PGN anotado com avaliações (Ctrl+S)", self.export_pgn),
        ):
            act = QAction(text, self)
            act.setToolTip(tip)
            act.triggered.connect(fn)
            tb.addAction(act)
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        tb.addWidget(spacer)
        cfg_act = QAction("Configurações", self)
        cfg_act.setToolTip("Configurações do motor (Ctrl+,)")
        cfg_act.triggered.connect(self.open_settings)
        tb.addAction(cfg_act)

    def _build_menu(self) -> None:
        m = self.menuBar().addMenu("&Arquivo")
        for text, fn, key in (
            ("Abrir PGN…", self.open_pgn, "Ctrl+O"),
            ("Colar PGN…", self.paste_pgn, "Ctrl+V"),
            ("Importar do Chess.com…", self.import_chesscom, "Ctrl+I"),
            ("Histórico de revisões…", self.open_history, "Ctrl+H"),
            ("Importar FEN…", self.import_fen, "Ctrl+F"),
            ("Criar posição personalizada…", self.edit_position, "Ctrl+E"),
            ("Exportar PGN anotado…", self.export_pgn, "Ctrl+S"),
            ("Nova posição inicial", self.new_game, "Ctrl+N"),
        ):
            a = QAction(text, self); a.setShortcut(QKeySequence(key)); a.triggered.connect(fn); m.addAction(a)
        m.addSeparator()
        q = QAction("Sair", self); q.triggered.connect(self.close); m.addAction(q)
        v = self.menuBar().addMenu("&Visualizar")
        a = QAction("Inverter tabuleiro", self); a.setShortcut("F"); a.triggered.connect(self._flip); v.addAction(a)
        an = self.menuBar().addMenu("&Análise")
        a_full = QAction("Analisar partida inteira", self); a_full.setShortcut("Ctrl+Shift+A")
        a_full.triggered.connect(self.toggle_game_analysis); an.addAction(a_full)
        an.addSeparator()
        a_cfg = QAction("Configurações…", self); a_cfg.setShortcut("Ctrl+,")
        a_cfg.triggered.connect(self.open_settings); an.addAction(a_cfg)
        hlp = self.menuBar().addMenu("A&juda")
        a_keys = QAction("Atalhos e dicas…", self); a_keys.setShortcut("F1")
        a_keys.triggered.connect(self.show_shortcuts_help); hlp.addAction(a_keys)

    def _build_shortcuts(self) -> None:
        for key, fn in ((Qt.Key_Left, lambda: self._goto(self.model.ply - 1)),
                        (Qt.Key_Right, lambda: self._goto(self.model.ply + 1)),
                        (Qt.Key_Home, lambda: self._goto(0)), (Qt.Key_End, lambda: self._goto(10**6)),
                        (Qt.Key_Up, lambda: self._goto(0)), (Qt.Key_Down, lambda: self._goto(10**6)),
                        (Qt.Key_Space, lambda: self.live_btn.toggle())):
            QShortcut(QKeySequence(key), self, activated=fn)

    def show_shortcuts_help(self) -> None:
        QMessageBox.information(
            self,
            "Atalhos e dicas — Foxy Chess Analyzer",
            "<b>Navegação</b><br>"
            "← / → : lance anterior / próximo<br>"
            "Home / End (ou ↑ / ↓) : início / fim da partida<br>"
            "F : inverter tabuleiro<br>"
            "Espaço : ligar/desligar análise ao vivo<br><br>"
            "<b>Estudo no tabuleiro</b><br>"
            "Clique-clique ou arrastar-e-soltar : explorar variante<br>"
            "Botão direito + arrastar : desenhar seta (em L para cavalos)<br>"
            "Botão direito na mesma casa : destacar casa (Ctrl azul, Shift verde, Alt vermelho)<br>"
            "Clique esquerdo : limpa setas manuais<br><br>"
            "<b>Ações rápidas</b><br>"
            "Ctrl+O Abrir PGN · Ctrl+V Colar PGN · Ctrl+I Chess.com · Ctrl+H Histórico<br>"
            "Ctrl+F Importar FEN · Ctrl+E Editar posição · Ctrl+S Exportar PGN anotado<br>"
            "Ctrl+Shift+A Analisar partida inteira · Ctrl+, Configurações",
        )

    # ---------- carregamento ----------
    def load_game(
        self,
        game: chess.pgn.Game,
        saved_analysis: Optional[GameAnalysis] = None,
        source: str = "pgn",
        source_id: str = "",
        time_class: str = "",
    ) -> None:
        self._cancel_active_job()
        self._retry_ply = None
        self._game_source = source
        self._game_source_id = source_id
        self._game_time_class = time_class
        self.game_analysis = None
        self.game_review = None
        self._pos_analyses.clear()
        self.review_panel.clear_review()
        self.job_bar.setVisible(False)
        self.job_info.setVisible(False)
        self.model.set_game(game)
        h = game.headers
        w_name, b_name = h.get("White", "?"), h.get("Black", "?")
        w_elo, b_elo = h.get("WhiteElo", ""), h.get("BlackElo", "")
        w_txt = f"{w_name} ({w_elo})" if w_elo else w_name
        b_txt = f"{b_name} ({b_elo})" if b_elo else b_name
        self.title.setText(f"{w_txt}  vs  {b_txt}")
        opening = default_opening_book().identify(self.model.boards)
        op_txt = f"{opening.eco} {opening.name}" if opening else h.get("Opening", "")
        bits = [h.get("Result", "*"), h.get("Date", "").replace("?", ""), h.get("Event", ""), op_txt]
        self.subtitle.setText("  ·  ".join(x for x in bits if x))

        # Gira automaticamente para a cor do usuário configurado nas preferências
        user_low = (self.settings.chesscom_user or "").strip().lower()
        if user_low:
            if b_name.strip().lower() == user_low and w_name.strip().lower() != user_low:
                self.board.set_flipped(True)
                self.evalbar.set_flipped(True)
            elif w_name.strip().lower() == user_low and b_name.strip().lower() != user_low:
                self.board.set_flipped(False)
                self.evalbar.set_flipped(False)

        # Recarrega análise já salva no banco sem rodar Stockfish novamente
        loaded = saved_analysis
        if loaded is None and self.model.moves:
            loaded = self.storage.find_saved_analysis(game)
        if loaded is not None and loaded.positions:
            self.game_analysis = loaded
            self._pos_analyses.update(loaded.positions)
            self._build_review()
            self.job_info.setText(
                f"Carregada do banco ({len(loaded.positions)} posições · prof. {loaded.target_depth} · {loaded.engine_name or 'Stockfish'})"
            )
            self.job_info.setVisible(True)
            self.statusBar().showMessage("Revisão carregada do banco local (sem reexecutar Stockfish)")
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
            QMessageBox.warning(self, "Chess.com", "Não foi possível ler o PGN desta partida.")
            return
        want_flip = cc.user_color == "black"
        self.board.set_flipped(want_flip)
        self.evalbar.set_flipped(want_flip)
        self.load_game(games[0], source="chesscom", source_id=cc.url, time_class=cc.time_class)

    def open_history(self) -> None:
        dlg = HistoryDialog(self.storage, self)
        if not dlg.exec() or dlg.selected_game_id is None:
            return
        loaded = self.storage.load_game_with_analysis(dlg.selected_game_id)
        if loaded is None:
            QMessageBox.warning(self, "Histórico", "Não foi possível carregar esta partida.")
            return
        game, analysis = loaded
        self.load_game(game, saved_analysis=analysis, source="history")

    def edit_position(self) -> None:
        dlg = PositionEditorDialog(self.model.board, self)
        if not dlg.exec() or not dlg.result_fen:
            return
        try:
            self.load_game(pgn_io.game_from_fen(dlg.result_fen), source="custom")
        except ValueError as e:
            QMessageBox.warning(self, "Posição inválida", str(e))

    def export_pgn(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Exportar PGN anotado", "partida_revisada.pgn", "PGN (*.pgn)")
        if not path:
            return
        text = pgn_io.export_annotated_pgn(self.model.game, self._pos_analyses, self.game_review)
        try:
            Path(path).write_text(text, encoding="utf-8")
            self.statusBar().showMessage(f"PGN anotado exportado em {path}")
        except OSError as e:
            QMessageBox.warning(self, "Erro ao exportar", str(e))

    def open_pgn(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Abrir PGN", "", "PGN (*.pgn);;Todos (*)")
        if path:
            self._load_games(pgn_io.read_pgn_file(path))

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
            QMessageBox.information(self, "Colar PGN", "Cole o texto PGN no campo acima primeiro.")
            return
        games = pgn_io.read_games(text)
        if not games:
            QMessageBox.information(self, "Colar PGN", "Nenhuma partida válida encontrada no PGN colado.")
            return
        self._load_games(games)
        self.tabs.setCurrentIndex(0)
        if auto_analyze and self.engine is not None and self.game_analysis is None:
            self.toggle_game_analysis()

    def import_fen(self) -> None:
        fen, ok = QInputDialog.getText(self, "Importar FEN", "Posição (FEN):")
        if ok and fen.strip():
            try:
                self.load_game(pgn_io.game_from_fen(fen))
            except ValueError as e:
                QMessageBox.warning(self, "FEN inválido", str(e))

    def new_game(self) -> None:
        self.load_game(chess.pgn.Game())

    def load_sample_game(self) -> None:
        games = pgn_io.read_games(SAMPLE_OPERA_GAME, limit=1)
        if games:
            self.tabs.setCurrentIndex(0)
            self.load_game(games[0], source="sample")
            self.statusBar().showMessage("Partida de exemplo carregada (Opera Game, 1858) — clique em 'Analisar partida'!")

    def _load_games(self, games) -> None:
        if not games:
            QMessageBox.information(self, "PGN", "Nenhuma partida válida encontrada.")
            return
        idx = 0
        if len(games) > 1:
            titles = [f"{i + 1}. {pgn_io.game_title(g)}" for i, g in enumerate(games)]
            choice, ok = QInputDialog.getItem(self, "Escolher partida", f"{len(games)} partidas:", titles, 0, False)
            if not ok:
                return
            idx = titles.index(choice)
        self.load_game(games[idx])

    # ---------- navegação ----------
    def _fill_moves(self) -> None:
        n = len(self.model.sans)
        first_white = self.model.start_board.turn == chess.WHITE
        offset = 0 if first_white else 1
        rows = (n + offset + 1) // 2
        self.table.setRowCount(rows)
        self._cell_ply: dict[tuple[int, int], int] = {}
        for r in range(rows):
            self.table.setItem(r, 0, QTableWidgetItem(str(self.model.start_board.fullmove_number + r)))
        for i, san in enumerate(self.model.sans):
            pos = i + offset
            r, c = pos // 2, 1 + pos % 2
            item = QTableWidgetItem(san)
            if self.game_review is not None:
                mr = self.game_review.move_at(i + 1)
                if mr is not None:
                    from ..review.criteria import CLASS_META
                    item.setIcon(badge_icon(mr.move_class, 16))
                    lbl = CLASS_META[mr.move_class][0]
                    item.setToolTip(f"{san} — {lbl}\n{mr.explanation}")
            self.table.setItem(r, c, item)
            self._cell_ply[(r, c)] = i + 1
        self._ply_cell = {v: k for k, v in self._cell_ply.items()}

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

    def _on_cell(self, r: int, c: int) -> None:
        if (r, c) in self._cell_ply:
            self._goto(self._cell_ply[(r, c)])

    def _on_user_move(self, move: chess.Move) -> None:
        if self._retry_ply is not None:
            self.sound.play_move(self.model.boards[self._retry_ply - 1], move)
            self._handle_retry_move(move)
            return
        b_before = self.model.board.copy()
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

    def _refresh_position(self) -> None:
        b = self.model.board
        self.board.set_position(b, self.model.last_move)
        self.board.set_arrows([])
        self.board.set_badge(None, None)
        self.table.clearSelection()
        if self.model.ply in getattr(self, "_ply_cell", {}):
            r, c = self._ply_cell[self.model.ply]
            self.table.setCurrentCell(r, c); self.table.scrollToItem(self.table.item(r, c))
        if self.game_review is not None:
            self.review_panel.show_ply(self.model.ply)
            mr = self.game_review.move_at(self.model.ply)
            if mr is not None and self.model.last_move is not None:
                self.board.set_badge(self.model.last_move.to_square, mr.move_class)
        if not self.engine:
            self.engine_lines.setText(NO_ENGINE_MSG)
        if b.is_game_over():
            res = b.result()
            if res == "1/2-1/2":
                self.evalbar.set_score(0, None)
            else:
                self.evalbar.set_score(None, 1 if res == "1-0" else -1)
            self.engine_status.setText("Fim de jogo: " + ("xeque-mate" if b.is_checkmate() else "empate"))
            self.service.cancel()
            return
        saved = self._pos_analyses.get(self.model.ply)
        if saved is not None and saved.lines:
            self._display_analysis(saved)
            d, _, _ = self.settings.effective()
            if self.service.is_job_running():
                return
            if saved.target_depth >= d and saved.multipv == self.settings.multipv:
                self.service.cancel()
                return
        if self.service.is_job_running():
            self.engine_status.setText("Analisando partida…")
            return
        if self.engine and self.settings.live_analysis:
            self._request()
        else:
            self.service.cancel()
            if saved is None or not saved.lines:
                self.evalbar.reset()
                self.engine_lines.setText("" if self.engine else NO_ENGINE_MSG)
            self.engine_status.setText("Análise ao vivo desligada" if self.engine else "Motor indisponível")

    # ---------- análise ----------
    def _sync_preset_combo(self) -> None:
        self.preset.blockSignals(True)
        self.preset.clear()
        for k, (label, d, t, h) in PRESETS.items():
            self.preset.addItem(f"{label} (prof. {d})", k)
        if self.settings.custom:
            self.preset.addItem(f"Personalizado (prof. {self.settings.depth})", "__custom__")
            self.preset.setCurrentIndex(self.preset.count() - 1)
        else:
            idx = self.preset.findData(self.settings.preset)
            self.preset.setCurrentIndex(max(0, idx))
        self.preset.blockSignals(False)

    def _request(self) -> None:
        d, t, h = self.settings.effective()
        self.engine.set_options(t, h)
        tl = self.settings.time_limit_s or None
        self._token = self.service.request(self.model.board, d, self.settings.multipv, tl)
        if self._token:
            self.engine_status.setText(f"Analisando… (alvo: prof. {d}, {t} threads, {h} MB)")

    def _display_analysis(self, a: PositionAnalysis) -> None:
        if not a.lines:
            return
        top = a.top
        self.evalbar.set_score(top.cp, top.mate)
        board = chess.Board(a.fen)
        rows = []
        for ln in a.lines:
            try:
                san = board.variation_san(list(ln.pv[:8]))
            except ValueError:
                san = " ".join(m.uci() for m in ln.pv[:8])
            col = "#9ad17a" if (ln.mate or 0) > 0 or (ln.cp or 0) > 30 else ("#e77" if (ln.mate or 0) < 0 or (ln.cp or 0) < -30 else "#ccc")
            rows.append(f"<b style='color:{col}'>{evalutil.format_score(ln.cp, ln.mate)}</b> &nbsp;{san}")
        self.engine_lines.setText("<br>".join(rows))
        best = top.best
        arrows = [(best.from_square, best.to_square, "#6aa84f")] if best else []
        if self.game_review is not None:
            mr = self.game_review.move_at(self.model.ply)
            if mr is not None and mr.move_class in BAD_CLASSES and mr.best_move is not None:
                # Mostra seta do melhor lance na posição anterior comparado ao lance jogado
                arrows = [(mr.best_move.from_square, mr.best_move.to_square, "#6aa84f")]
                if self.model.last_move is not None:
                    arrows.append((self.model.last_move.from_square, self.model.last_move.to_square, "#e6912c"))
        self.board.set_arrows(arrows)
        tag = " (cache)" if a.from_cache else ("" if a.finished else "…")
        self.engine_status.setText(f"{a.engine_name or 'Stockfish'} · prof. {a.depth}/{a.target_depth}{tag}")

    def _on_analysis(self, token: int, a: PositionAnalysis) -> None:
        if token != self._token or not a.lines:
            return
        if a.finished:
            self._pos_analyses[self.model.ply] = a
        self._display_analysis(a)

    def _on_failed(self, token: int, msg: str) -> None:
        self.engine_status.setText("Erro do motor")
        self.engine_lines.setText(f"<span style='color:#e77'>{msg}</span>")

    def _on_preset(self) -> None:
        data = self.preset.currentData()
        if data == "__custom__":
            return
        self.settings.preset, self.settings.custom = data, False
        self.settings.save(self.storage)
        self._sync_preset_combo()
        if self.engine and self.settings.live_analysis and not self.service.is_job_running() and not self.model.board.is_game_over():
            self._request()

    def _on_live_toggle(self, on: bool) -> None:
        self.settings.live_analysis = on
        self.settings.save(self.storage)
        self._refresh_position()

    def open_settings(self) -> None:
        dlg = SettingsDialog(self.settings, self)
        if not dlg.exec():
            return
        dlg.apply_to(self.settings)
        self.settings.save(self.storage)
        self._apply_settings()

    def _apply_settings(self) -> None:
        d, t, h = self.settings.effective()
        new_path = find_stockfish(self.settings.stockfish_path)
        if new_path != self._engine_path:
            self._cancel_active_job()
            self._engine_path = new_path
            self.engine = StockfishEngine(new_path, t, h) if new_path else None
            self.service.set_engine(self.engine)
            self.analyze_btn.setEnabled(self.engine is not None)
        elif self.engine is not None:
            self.engine.set_options(t, h)
        self.sound.enabled = self.settings.sound_enabled
        self._sync_preset_combo()
        self._refresh_position()

    # ---------- análise da partida inteira ----------
    def toggle_game_analysis(self) -> None:
        if self.service.is_job_running():
            self._cancel_active_job()
            return
        if not self.engine:
            QMessageBox.warning(self, "Motor indisponível", NO_ENGINE_MSG)
            return
        d, t, h = self.settings.effective()
        self.engine.set_options(t, h)
        tl = self.settings.time_limit_s or None
        self.game_analysis = None
        total = len(self.model.boards)
        self.job_bar.setRange(0, total)
        self.job_bar.setValue(0)
        self.job_bar.setVisible(True)
        self.job_info.setText(f"0/{total} · decorrido 00:00 · restante --:--")
        self.job_info.setVisible(True)
        self.analyze_btn.setText("Cancelar análise")
        self.statusBar().showMessage(f"Analisando partida ({total} posições, prof. {d})…")
        self._job_id = self.service.start_job(self.model.boards, d, self.settings.multipv, tl)

    def _cancel_active_job(self) -> None:
        if self.service.is_job_running():
            self.service.cancel_job()
            self.analyze_btn.setText("Analisar partida")
            self.statusBar().showMessage("Cancelando análise…")

    def _on_job_position(self, job_id: int, ply: int, a: PositionAnalysis) -> None:
        if job_id != self._job_id:
            return
        self._pos_analyses[ply] = a
        if ply == self.model.ply and a.lines:
            self._display_analysis(a)

    def _on_job_progress(self, job_id: int, p: JobProgress) -> None:
        if job_id != self._job_id:
            return
        self.job_bar.setRange(0, p.total)
        self.job_bar.setValue(p.done)
        elapsed = format_duration(p.elapsed_s)
        eta = format_duration(p.eta_s)
        self.job_info.setText(f"{p.done}/{p.total} · decorrido {elapsed} · restante {eta}")

    def _on_job_finished(self, job_id: int, res: GameAnalysis) -> None:
        if job_id != self._job_id:
            return
        self.game_analysis = res
        self._pos_analyses.update(res.positions)
        self.analyze_btn.setText("Analisar partida")
        self.job_bar.setValue(self.job_bar.maximum())
        self.job_bar.setVisible(False)
        self.job_info.setText(
            f"Concluída: {len(res.positions)} posições em {format_duration(res.elapsed_s)} (prof. {res.target_depth})"
        )
        self.statusBar().showMessage("Análise da partida concluída — Game Review pronto")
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
            pass
        self._refresh_position()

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
        )
        self.review_panel.set_review(self.game_review)
        if self.game_review.opening:
            h = self.model.game.headers
            op_txt = f"{self.game_review.opening.eco} {self.game_review.opening.name}"
            bits = [h.get("Result", "*"), h.get("Date", "").replace("?", ""), h.get("Event", ""), op_txt]
            self.subtitle.setText("  ·  ".join(x for x in bits if x))
        self._fill_moves()

    # ---------- tentar novamente ----------
    def _start_retry(self, ply: int) -> None:
        if not self.game_review:
            return
        mr = self.game_review.move_at(ply)
        if mr is None or mr.move_class not in BAD_CLASSES:
            return
        self._retry_ply = ply
        self.model.go(ply - 1)
        self.board.set_position(self.model.board, self.model.last_move)
        self.board.set_arrows([])
        self.board.set_badge(None, None)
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

        if mr.best_move and move == mr.best_move:
            fb = f"Excelente! {tried_san} é o melhor lance recomendado pelo Stockfish."
            self.board.set_arrows([(move.from_square, move.to_square, "#6aa84f")])
        elif move.uci() == mr.uci:
            fb = f"{tried_san} foi o mesmo lance jogado na partida. Tente outra ideia!"
            self.board.set_arrows([(move.from_square, move.to_square, "#e6912c")])
        else:
            # Verifica se o lance está entre as melhores linhas do MultiPV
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
                    fb = f"Boa alternativa! {tried_san} mantém a posição bem melhor que {mr.san} (melhor: {mr.best_san})."
                    self.board.set_arrows([(move.from_square, move.to_square, "#96bc4b")])
                else:
                    fb = f"{tried_san} ainda cede vantagem. Tente encontrar uma ideia mais forte (melhor: {mr.best_san})."
                    self.board.set_arrows([(move.from_square, move.to_square, "#f7c631")])
            else:
                fb = f"{tried_san} não está entre as principais recomendações. Tente novamente ou confira: {mr.best_san}."
                self.board.set_arrows([])
        self.review_panel.show_retry_prompt(mr, feedback=fb)

    def _on_job_cancelled(self, job_id: int, res: GameAnalysis) -> None:
        if job_id != self._job_id:
            return
        self.game_analysis = res
        self._pos_analyses.update(res.positions)
        self.analyze_btn.setText("Analisar partida")
        self.job_info.setText(
            f"Cancelada ({len(res.positions)}/{len(self.model.boards)} posições salvas)"
        )
        self.statusBar().showMessage("Análise cancelada")
        self._refresh_position()

    def _on_job_failed(self, job_id: int, msg: str) -> None:
        if job_id != self._job_id:
            return
        self.analyze_btn.setText("Analisar partida")
        self.job_info.setText("Falha na análise da partida")
        self._on_failed(0, msg)
        self.statusBar().showMessage("Erro na análise da partida")

    def closeEvent(self, e) -> None:
        self.settings.save(self.storage)
        self.service.shutdown()
        super().closeEvent(e)
