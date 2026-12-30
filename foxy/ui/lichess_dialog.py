"""Dialog to import public games from Lichess (no password, SQLite-cached, background QThread)."""
from __future__ import annotations

from typing import List, Optional

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from ..i18n import is_rtl, t
from ..lichess import (
    LichessError, LichessGame, extract_lichess_game_id,
    fetch_game_by_url_or_id, fetch_recent_games, filter_lichess_games,
)
from ..storage import Storage

_SPEED_I18N = {
    "bullet": "lichess.speed_bullet",
    "blitz": "lichess.speed_blitz",
    "rapid": "lichess.speed_rapid",
    "classical": "lichess.speed_classical",
}

_RESULT_I18N = {
    "win": "lichess.result_win",
    "loss": "lichess.result_loss",
    "draw": "lichess.result_draw",
}


_ORPHAN_THREADS: set[QThread] = set()


class _LichessWorker(QThread):
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self._fn = fn

    def run(self) -> None:
        try:
            self.done.emit(self._fn())
        except LichessError as e:
            self.failed.emit(str(e))
        except Exception as e:
            self.failed.emit(str(e))


class LichessDialog(QDialog):
    """Import public games by Lichess username or direct Lichess game URL / ID."""

    def __init__(self, username: str, storage: Storage, parent=None):
        super().__init__(parent)
        self.setLayoutDirection(Qt.RightToLeft if is_rtl() else Qt.LeftToRight)
        self.setWindowTitle(t("lichess.title"))
        self.resize(840, 540)

        self._storage = storage
        self._worker: Optional[_LichessWorker] = None
        self._closing = False
        self._all_games: List[LichessGame] = []
        self._filtered: List[LichessGame] = []
        self.selected_game: Optional[LichessGame] = None
        self.selected_pgn: str = ""

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)

        # Row 1: Username + Fetch + Refresh
        r1 = QHBoxLayout()
        r1.setSpacing(6)
        r1.addWidget(QLabel(t("lichess.username")))
        self.user_edit = QLineEdit(username or "")
        self.user_edit.setPlaceholderText(t("lichess.username_placeholder"))
        self.user_edit.returnPressed.connect(lambda: self._load_user_games(force=False))

        self.fetch_btn = QPushButton(t("lichess.fetch"))
        self.fetch_btn.setToolTip(t("lichess.fetch_tip"))
        self.fetch_btn.setCursor(Qt.PointingHandCursor)
        self.fetch_btn.clicked.connect(lambda: self._load_user_games(force=False))

        self.refresh_btn = QPushButton(t("lichess.refresh"))
        self.refresh_btn.setCursor(Qt.PointingHandCursor)
        self.refresh_btn.clicked.connect(lambda: self._load_user_games(force=True))

        r1.addWidget(self.user_edit, 1)
        r1.addWidget(self.fetch_btn)
        r1.addWidget(self.refresh_btn)
        lay.addLayout(r1)

        # Row 2: Direct Lichess Game URL / ID + Load URL
        r_url = QHBoxLayout()
        r_url.setSpacing(6)
        r_url.addWidget(QLabel(t("lichess.url_label")))
        self.url_edit = QLineEdit()
        self.url_edit.setPlaceholderText(t("lichess.url_placeholder"))
        self.url_edit.returnPressed.connect(self._load_by_url)

        self.load_url_btn = QPushButton(t("lichess.load_url"))
        self.load_url_btn.setCursor(Qt.PointingHandCursor)
        self.load_url_btn.clicked.connect(self._load_by_url)

        r_url.addWidget(self.url_edit, 1)
        r_url.addWidget(self.load_url_btn)
        lay.addLayout(r_url)

        # Row 3: Filters (Speed + Result)
        r2 = QHBoxLayout()
        r2.setSpacing(8)
        r2.addWidget(QLabel(t("lichess.filter_speed")))
        self.speed_cb = QComboBox()
        for key, val in (
            ("lichess.filter_all", ""),
            ("lichess.speed_bullet", "bullet"),
            ("lichess.speed_blitz", "blitz"),
            ("lichess.speed_rapid", "rapid"),
            ("lichess.speed_classical", "classical"),
        ):
            self.speed_cb.addItem(t(key), val)
        self.speed_cb.currentIndexChanged.connect(self._apply_filters)
        r2.addWidget(self.speed_cb)

        r2.addWidget(QLabel(t("lichess.filter_result")))
        self.res_cb = QComboBox()
        for key, val in (
            ("lichess.filter_all", ""),
            ("lichess.result_win", "win"),
            ("lichess.result_loss", "loss"),
            ("lichess.result_draw", "draw"),
        ):
            self.res_cb.addItem(t(key), val)
        self.res_cb.currentIndexChanged.connect(self._apply_filters)
        r2.addWidget(self.res_cb)
        r2.addStretch(1)
        lay.addLayout(r2)

        # Games table
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels([
            t("lichess.col_date"),
            t("lichess.col_white"),
            t("lichess.col_black"),
            t("lichess.col_speed"),
            t("lichess.col_result"),
            t("lichess.col_opening"),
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
        hh.setSectionResizeMode(1, QHeaderView.Interactive)
        hh.setSectionResizeMode(2, QHeaderView.Interactive)
        hh.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(5, QHeaderView.Stretch)
        self.table.setColumnWidth(1, 150)
        self.table.setColumnWidth(2, 150)
        lay.addWidget(self.table, 1)

        # Footer
        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.status_lbl = QLabel(t("lichess.status_enter_user"))
        self.status_lbl.setObjectName("muted")
        self.open_btn = QPushButton(t("lichess.open_selected"))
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

        self.table.itemSelectionChanged.connect(self._sync_open_enabled)

        if self.user_edit.text().strip():
            self._load_user_games(force=False)

    def _selected_row(self) -> int:
        row = self.table.currentRow()
        if row >= 0:
            return row
        sm = self.table.selectionModel()
        if sm is not None:
            rows = sm.selectedRows()
            if rows:
                return rows[0].row()
            idxs = sm.selectedIndexes()
            if idxs:
                return idxs[0].row()
        items = self.table.selectedItems()
        if items:
            return items[0].row()
        return -1

    def _sync_open_enabled(self) -> None:
        self.open_btn.setEnabled(0 <= self._selected_row() < len(self._filtered))

    def _run_async(self, fn, on_done) -> None:
        if self._closing or (self._worker is not None and self._worker.isRunning()):
            return
        self._set_busy(True)
        w = _LichessWorker(fn, self)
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
            self.status_lbl.setText(t("lichess.status_error_fmt", error=msg))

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
        self.fetch_btn.setEnabled(not busy)
        self.refresh_btn.setEnabled(not busy)
        self.load_url_btn.setEnabled(not busy)

    def _load_user_games(self, force: bool) -> None:
        user = self.user_edit.text().strip()
        if not user:
            self.status_lbl.setText(t("lichess.status_enter_user"))
            return
        self.status_lbl.setText(t("lichess.status_loading"))
        self._run_async(
            lambda: fetch_recent_games(user, max_games=30, storage=self._storage, force_refresh=force),
            self._on_games,
        )

    def _on_games(self, games: List[LichessGame]) -> None:
        self._all_games = games
        self._apply_filters()
        if not games:
            self.status_lbl.setText(t("lichess.status_empty"))
        else:
            self.status_lbl.setText(t("lichess.status_loaded_fmt", count=len(self._filtered)))

    def _apply_filters(self) -> None:
        self._filtered = filter_lichess_games(
            self._all_games,
            time_class=self.speed_cb.currentData() or "",
            result=self.res_cb.currentData() or "",
        )
        self.table.setRowCount(len(self._filtered))
        for r, g in enumerate(self._filtered):
            w_txt = f"{g.white} ({g.white_rating})" if g.white_rating else g.white
            b_txt = f"{g.black} ({g.black_rating})" if g.black_rating else g.black
            spd_key = _SPEED_I18N.get(g.time_class.lower())
            spd_txt = t(spd_key) if spd_key else g.time_class.capitalize()
            res_key = _RESULT_I18N.get(g.result_for_user.lower())
            res_txt = t(res_key) if res_key else g.result_for_user
            vals = (g.date_str, w_txt, b_txt, spd_txt, res_txt, g.opening or "—")
            for c, txt in enumerate(vals):
                item = QTableWidgetItem(txt)
                if c in (0, 3, 4):
                    item.setTextAlignment(Qt.AlignCenter)
                self.table.setItem(r, c, item)
        if self._all_games:
            self.status_lbl.setText(t("lichess.status_loaded_fmt", count=len(self._filtered)))
        self.open_btn.setEnabled(False)

    def _load_by_url(self) -> None:
        raw = self.url_edit.text().strip()
        try:
            extract_lichess_game_id(raw)
        except LichessError:
            self.status_lbl.setText(t("lichess.status_invalid_url"))
            return
        self.status_lbl.setText(t("lichess.status_loading"))
        self._run_async(lambda: fetch_game_by_url_or_id(raw), self._on_url_pgn)

    def _on_url_pgn(self, pgn: str) -> None:
        self.selected_game = None
        self.selected_pgn = pgn
        self.accept()

    def _accept_selected(self) -> None:
        row = self._selected_row()
        if 0 <= row < len(self._filtered):
            self.selected_game = self._filtered[row]
            self.selected_pgn = self.selected_game.pgn
            self.accept()
