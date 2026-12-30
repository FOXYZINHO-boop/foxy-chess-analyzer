"""Dialog to import public games from Chess.com (no password, local SQLite cache)."""
from __future__ import annotations

from typing import List, Optional

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from ..chesscom import ChessComClient, ChessComError, ChessComGame, filter_games
from ..i18n import is_rtl, t
from ..storage import Storage

_MODE_I18N = {
    "rapid": "chesscom.mode_rapid",
    "blitz": "chesscom.mode_blitz",
    "bullet": "chesscom.mode_bullet",
    "daily": "chesscom.mode_daily",
}

_RESULT_I18N = {
    "vitoria": "chesscom.result_win",
    "derrota": "chesscom.result_loss",
    "empate": "chesscom.result_draw",
}


_ORPHAN_THREADS: set[QThread] = set()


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
            self.failed.emit(t("chesscom.unexpected_err_fmt", err=e))


class ChessComDialog(QDialog):
    def __init__(self, username: str, storage: Storage, parent=None):
        super().__init__(parent)
        self.setLayoutDirection(Qt.RightToLeft if is_rtl() else Qt.LeftToRight)
        self.setWindowTitle(t("chesscom.title"))
        self.resize(800, 520)
        self._storage = storage
        self._client = ChessComClient(storage=storage)
        self._worker: Optional[_FetchWorker] = None
        self._closing = False
        self._all_games: List[ChessComGame] = []
        self._filtered: List[ChessComGame] = []
        self.selected_game: Optional[ChessComGame] = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)

        # Row 1: user + month + fetch/refresh
        r1 = QHBoxLayout()
        r1.setSpacing(6)
        r1.addWidget(QLabel(t("chesscom.user")))
        self.user_edit = QLineEdit(username or "")
        self.user_edit.setPlaceholderText(t("chesscom.user_placeholder"))
        self.user_edit.returnPressed.connect(lambda: self._load_archives(force=False))
        self.load_btn = QPushButton(t("chesscom.fetch_months"))
        self.load_btn.setCursor(Qt.PointingHandCursor)
        self.load_btn.clicked.connect(lambda: self._load_archives(force=False))
        self.month_cb = QComboBox()
        self.month_cb.setMinimumWidth(120)
        self.month_cb.currentIndexChanged.connect(lambda: self._load_selected_month(force=False))
        self.refresh_btn = QPushButton(t("chesscom.refresh"))
        self.refresh_btn.setCursor(Qt.PointingHandCursor)
        self.refresh_btn.setToolTip(t("chesscom.refresh_tip"))
        self.refresh_btn.clicked.connect(lambda: self._load_selected_month(force=True))
        r1.addWidget(self.user_edit, 1)
        r1.addWidget(self.load_btn)
        r1.addWidget(QLabel(t("chesscom.month")))
        r1.addWidget(self.month_cb)
        r1.addWidget(self.refresh_btn)
        lay.addLayout(r1)

        # Row 2: filters
        r2 = QHBoxLayout()
        r2.setSpacing(6)
        r2.addWidget(QLabel(t("chesscom.mode")))
        self.tc_cb = QComboBox()
        for key, val in (
            ("chesscom.mode_all", ""),
            ("chesscom.mode_rapid", "rapid"),
            ("chesscom.mode_blitz", "blitz"),
            ("chesscom.mode_bullet", "bullet"),
            ("chesscom.mode_daily", "daily"),
        ):
            self.tc_cb.addItem(t(key), val)
        self.tc_cb.currentIndexChanged.connect(self._apply_filters)

        r2.addWidget(self.tc_cb)
        r2.addWidget(QLabel(t("chesscom.result")))
        self.res_cb = QComboBox()
        for key, val in (
            ("chesscom.result_all", ""),
            ("chesscom.result_win", "vitoria"),
            ("chesscom.result_loss", "derrota"),
            ("chesscom.result_draw", "empate"),
        ):
            self.res_cb.addItem(t(key), val)
        self.res_cb.currentIndexChanged.connect(self._apply_filters)
        r2.addWidget(self.res_cb)

        self.opp_edit = QLineEdit()
        self.opp_edit.setPlaceholderText(t("chesscom.filter_opp"))
        self.opp_edit.textChanged.connect(self._apply_filters)
        r2.addWidget(self.opp_edit, 1)
        lay.addLayout(r2)

        # Games table
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels([
            t("chesscom.col_date"),
            t("chesscom.col_mode"),
            t("chesscom.col_color"),
            t("chesscom.col_opponent"),
            t("chesscom.col_rating"),
            t("chesscom.col_result"),
        ])
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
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

        # Footer
        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.status_lbl = QLabel(t("chesscom.status_ready"))
        self.status_lbl.setObjectName("muted")
        self.open_btn = QPushButton(t("chesscom.open_btn"))
        self.open_btn.setObjectName("primary")
        self.open_btn.setCursor(Qt.PointingHandCursor)
        self.open_btn.setEnabled(False)
        self.open_btn.clicked.connect(self._accept_selected)
        cancel_btn = QPushButton(t("app.close"))
        cancel_btn.setCursor(Qt.PointingHandCursor)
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
        if self._closing or (self._worker is not None and self._worker.isRunning()):
            return
        self._set_busy(True)
        w = _FetchWorker(fn, self)
        self._worker = w

        def _handle_done(res) -> None:
            if self._closing:
                return
            self._set_busy(False)
            on_done(res)

        def _handle_failed(msg: str) -> None:
            if self._closing:
                return
            self._set_busy(False)
            self.status_lbl.setText(msg)

        w.done.connect(_handle_done)
        w.failed.connect(_handle_failed)
        w.start()

    def _cleanup_worker(self) -> None:
        self._closing = True
        w = self._worker
        self._worker = None
        if w is None:
            return
        try:
            w.done.disconnect()
        except (RuntimeError, TypeError):
            pass
        try:
            w.failed.disconnect()
        except (RuntimeError, TypeError):
            pass
        if w.isRunning():
            w.requestInterruption()
            if not w.wait(100):
                # Detach running network thread so QDialog destruction never aborts Qt
                w.setParent(None)
                _ORPHAN_THREADS.add(w)
                w.finished.connect(lambda th=w: (_ORPHAN_THREADS.discard(th), th.deleteLater()))
                return
        w.deleteLater()

    def done(self, result: int) -> None:
        self._cleanup_worker()
        super().done(result)

    def closeEvent(self, e) -> None:
        self._cleanup_worker()
        super().closeEvent(e)

    def _set_busy(self, busy: bool) -> None:
        self.load_btn.setEnabled(not busy)
        self.month_cb.setEnabled(not busy)
        self.refresh_btn.setEnabled(not busy)

    def _load_archives(self, force: bool) -> None:
        user = self.user_edit.text().strip()
        if not user:
            return
        self.status_lbl.setText(t("chesscom.fetching_months_fmt", user=user))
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
            self.status_lbl.setText(t("chesscom.no_public_games"))
            self._all_games = []
            self._apply_filters()
            return
        self._load_selected_month(force=False)

    def _load_selected_month(self, force: bool) -> None:
        url = self.month_cb.currentData()
        user = self.user_edit.text().strip()
        if not url or not user:
            return
        self.status_lbl.setText(t("chesscom.loading_month_fmt", month=self.month_cb.currentText()))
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
            color_txt = t("app.white") if g.user_color == "white" else t("app.black")
            rating_txt = (
                t("chesscom.rating_you_fmt", opp=g.opponent_rating, you=g.user_rating)
                if g.opponent_rating
                else "—"
            )
            mode_key = _MODE_I18N.get(g.time_class.lower())
            mode_txt = t(mode_key) if mode_key else g.time_class.capitalize()
            res_key = _RESULT_I18N.get(g.result_for_user)
            res_txt = t(res_key) if res_key else g.result_for_user
            vals = (g.date_str, mode_txt, color_txt, g.opponent, rating_txt, res_txt)
            for c, txt in enumerate(vals):
                item = QTableWidgetItem(txt)
                if c in (0, 1, 2, 4, 5):
                    item.setTextAlignment(Qt.AlignCenter)
                self.table.setItem(r, c, item)
        self.status_lbl.setText(
            t("chesscom.shown_count_fmt", shown=len(self._filtered), total=len(self._all_games))
        )
        self.open_btn.setEnabled(False)

    def _accept_selected(self) -> None:
        row = self.table.currentRow()
        if 0 <= row < len(self._filtered):
            self.selected_game = self._filtered[row]
            self.accept()
