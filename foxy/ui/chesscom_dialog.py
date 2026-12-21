"""Diálogo de importação de partidas públicas do Chess.com (sem senha, com cache local)."""
from __future__ import annotations
from typing import List, Optional
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)
from ..chesscom import ChessComClient, ChessComError, ChessComGame, filter_games
from ..storage import Storage


class _FetchWorker(QThread):
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self._fn = fn

    def run(self) -> None:
        try:
            self.done.emit(self._fn())
        except ChessComError as e:
            self.failed.emit(str(e))
        except Exception as e:
            self.failed.emit(f"Erro inesperado: {e}")


class ChessComDialog(QDialog):
    def __init__(self, username: str, storage: Storage, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Importar partidas do Chess.com")
        self.resize(780, 520)
        self._storage = storage
        self._client = ChessComClient(storage=storage)
        self._worker: Optional[_FetchWorker] = None
        self._all_games: List[ChessComGame] = []
        self._filtered: List[ChessComGame] = []
        self.selected_game: Optional[ChessComGame] = None

        lay = QVBoxLayout(self)
        lay.setSpacing(8)

        # Linha 1: usuário + mês + carregar/atualizar
        r1 = QHBoxLayout()
        r1.addWidget(QLabel("Usuário:"))
        self.user_edit = QLineEdit(username or "")
        self.user_edit.setPlaceholderText("Seu usuário público do Chess.com (ex.: hikaru)")
        self.user_edit.returnPressed.connect(lambda: self._load_archives(force=False))
        self.load_btn = QPushButton("Buscar meses")
        self.load_btn.clicked.connect(lambda: self._load_archives(force=False))
        self.month_cb = QComboBox()
        self.month_cb.setMinimumWidth(120)
        self.month_cb.currentIndexChanged.connect(lambda: self._load_selected_month(force=False))
        self.refresh_btn = QPushButton("Atualizar")
        self.refresh_btn.setToolTip("Ignora o cache local e baixa novamente")
        self.refresh_btn.clicked.connect(lambda: self._load_selected_month(force=True))
        r1.addWidget(self.user_edit, 1)
        r1.addWidget(self.load_btn)
        r1.addWidget(QLabel("Mês:"))
        r1.addWidget(self.month_cb)
        r1.addWidget(self.refresh_btn)
        lay.addLayout(r1)

        # Linha 2: filtros
        r2 = QHBoxLayout()
        r2.addWidget(QLabel("Modalidade:"))
        self.tc_cb = QComboBox()
        for label, val in (("Todas", ""), ("Rápida (Rapid)", "rapid"), ("Blitz", "blitz"),
                           ("Bullet", "bullet"), ("Diária (Daily)", "daily")):
            self.tc_cb.addItem(label, val)
        self.tc_cb.currentIndexChanged.connect(self._apply_filters)

        r2.addWidget(self.tc_cb)
        r2.addWidget(QLabel("Resultado:"))
        self.res_cb = QComboBox()
        for label, val in (("Todos", ""), ("Vitória", "vitoria"), ("Derrota", "derrota"), ("Empate", "empate")):
            self.res_cb.addItem(label, val)
        self.res_cb.currentIndexChanged.connect(self._apply_filters)
        r2.addWidget(self.res_cb)

        self.opp_edit = QLineEdit()
        self.opp_edit.setPlaceholderText("Filtrar adversário…")
        self.opp_edit.textChanged.connect(self._apply_filters)
        r2.addWidget(self.opp_edit, 1)
        lay.addLayout(r2)

        # Tabela de partidas
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["Data", "Modalidade", "Cor", "Adversário", "Rating", "Resultado"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.cellDoubleClicked.connect(self._accept_selected)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.Stretch)
        hh.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(5, QHeaderView.ResizeToContents)
        lay.addWidget(self.table, 1)

        # Rodapé
        foot = QHBoxLayout()
        self.status_lbl = QLabel("Pronto (API pública — nunca pedimos sua senha).")
        self.status_lbl.setObjectName("muted")
        self.open_btn = QPushButton("Abrir para análise")
        self.open_btn.setEnabled(False)
        self.open_btn.clicked.connect(self._accept_selected)
        cancel_btn = QPushButton("Fechar")
        cancel_btn.clicked.connect(self.reject)
        foot.addWidget(self.status_lbl, 1)
        foot.addWidget(self.open_btn)
        foot.addWidget(cancel_btn)
        lay.addLayout(foot)

        self.table.itemSelectionChanged.connect(
            lambda: self.open_btn.setEnabled(self.table.currentRow() >= 0)
        )

        if self.user_edit.text().strip():
            self._load_archives(force=False)

    def _run_async(self, fn, on_done) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self._set_busy(True)
        w = _FetchWorker(fn, self)
        self._worker = w
        w.done.connect(lambda res: (self._set_busy(False), on_done(res)))
        w.failed.connect(lambda msg: (self._set_busy(False), self.status_lbl.setText(msg)))
        w.start()

    def _set_busy(self, busy: bool) -> None:
        self.load_btn.setEnabled(not busy)
        self.month_cb.setEnabled(not busy)
        self.refresh_btn.setEnabled(not busy)

    def _load_archives(self, force: bool) -> None:
        user = self.user_edit.text().strip()
        if not user:
            return
        self.status_lbl.setText(f"Buscando meses de {user}…")
        self._run_async(lambda: self._client.list_archives(user, force_refresh=force), self._on_archives)

    def _on_archives(self, archives: List[str]) -> None:
        self.month_cb.blockSignals(True)
        self.month_cb.clear()
        for url in archives:
            parts = url.rstrip("/").split("/")
            label = f"{parts[-1]}/{parts[-2]}" if len(parts) >= 2 else url
            self.month_cb.addItem(label, url)
        self.month_cb.blockSignals(False)
        if not archives:
            self.status_lbl.setText("Nenhuma partida pública encontrada para este usuário.")
            self._all_games = []
            self._apply_filters()
            return
        self._load_selected_month(force=False)

    def _load_selected_month(self, force: bool) -> None:
        url = self.month_cb.currentData()
        user = self.user_edit.text().strip()
        if not url or not user:
            return
        self.status_lbl.setText(f"Carregando partidas de {self.month_cb.currentText()}…")
        self._run_async(
            lambda: self._client.get_month_games(user, url, force_refresh=force),
            self._on_games,
        )

    def _on_games(self, games: List[ChessComGame]) -> None:
        self._all_games = games
        self._apply_filters()

    def _apply_filters(self) -> None:
        self._filtered = filter_games(
            self._all_games,
            time_class=self.tc_cb.currentData() or "",
            result=self.res_cb.currentData() or "",
            opponent_query=self.opp_edit.text(),
        )
        self.table.setRowCount(len(self._filtered))
        for r, g in enumerate(self._filtered):
            cor = "Brancas" if g.user_color == "white" else "Pretas"
            rating_txt = f"{g.opponent_rating} (você: {g.user_rating})" if g.opponent_rating else "—"
            vals = (g.date_str, g.time_class.capitalize(), cor, g.opponent, rating_txt, g.result_label)
            for c, txt in enumerate(vals):
                item = QTableWidgetItem(txt)
                if c in (0, 1, 2, 4, 5):
                    item.setTextAlignment(Qt.AlignCenter)
                self.table.setItem(r, c, item)
        self.status_lbl.setText(f"{len(self._filtered)} de {len(self._all_games)} partida(s) exibida(s).")
        self.open_btn.setEnabled(False)

    def _accept_selected(self) -> None:
        row = self.table.currentRow()
        if 0 <= row < len(self._filtered):
            self.selected_game = self._filtered[row]
            self.accept()
