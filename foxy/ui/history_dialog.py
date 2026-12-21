"""Dialog showing saved game reviews in the local SQLite database."""
from __future__ import annotations

from typing import List, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QHBoxLayout, QHeaderView, QLabel,
    QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from ..i18n import is_rtl, t
from ..storage import Storage


class HistoryDialog(QDialog):
    def __init__(self, storage: Storage, parent=None):
        super().__init__(parent)
        self.setLayoutDirection(Qt.RightToLeft if is_rtl() else Qt.LeftToRight)
        self.setWindowTitle(t("history.title"))
        self.resize(840, 490)
        self._storage = storage
        self._rows: List[dict] = []
        self.selected_game_id: Optional[int] = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels([
            t("history.col_game"),
            t("history.col_result"),
            t("history.col_opening"),
            t("history.col_accuracy"),
            t("history.col_engine"),
            t("history.col_depth"),
            t("history.col_analyzed_at"),
        ])
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.cellDoubleClicked.connect(self._open_selected)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        hh.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.Stretch)
        hh.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(5, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(6, QHeaderView.ResizeToContents)
        lay.addWidget(self.table, 1)

        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.info_lbl = QLabel("")
        self.info_lbl.setObjectName("muted")
        self.del_btn = QPushButton(t("app.delete"))
        self.del_btn.setCursor(Qt.PointingHandCursor)
        self.del_btn.setEnabled(False)
        self.del_btn.clicked.connect(self._delete_selected)
        self.open_btn = QPushButton(t("history.open_btn"))
        self.open_btn.setObjectName("primary")
        self.open_btn.setCursor(Qt.PointingHandCursor)
        self.open_btn.setEnabled(False)
        self.open_btn.clicked.connect(self._open_selected)
        close_btn = QPushButton(t("app.close"))
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.clicked.connect(self.reject)
        foot.addWidget(self.info_lbl, 1)
        foot.addWidget(self.del_btn)
        foot.addWidget(self.open_btn)
        foot.addWidget(close_btn)
        lay.addLayout(foot)

        self.table.itemSelectionChanged.connect(self._on_sel)
        self._reload()

    def _reload(self) -> None:
        self._rows = self._storage.list_history(limit=200)
        self.table.setRowCount(len(self._rows))
        vs_txt = t("app.vs")
        for r, row in enumerate(self._rows):
            match_txt = f"{row['white']} {vs_txt} {row['black']}"
            wa, ba = row.get("white_accuracy"), row.get("black_accuracy")
            acc = f"{wa:.1f}% / {ba:.1f}%" if (wa is not None and ba is not None) else "—"
            depth = f"{row['target_depth']}" if row.get("target_depth") else "—"
            vals = (
                match_txt,
                row.get("result") or "*",
                row.get("opening") or "—",
                acc,
                row.get("engine_name") or "—",
                depth,
                (row.get("analyzed_at") or row.get("updated_at") or "")[:16],
            )
            for c, txt in enumerate(vals):
                item = QTableWidgetItem(txt)
                if c in (1, 3, 5, 6):
                    item.setTextAlignment(Qt.AlignCenter)
                self.table.setItem(r, c, item)
        self.info_lbl.setText(t("history.saved_count_fmt", count=len(self._rows)))
        self._on_sel()

    def _on_sel(self) -> None:
        ok = 0 <= self.table.currentRow() < len(self._rows)
        self.open_btn.setEnabled(ok)
        self.del_btn.setEnabled(ok)

    def _open_selected(self) -> None:
        r = self.table.currentRow()
        if 0 <= r < len(self._rows):
            self.selected_game_id = int(self._rows[r]["id"])
            self.accept()

    def _delete_selected(self) -> None:
        r = self.table.currentRow()
        if not (0 <= r < len(self._rows)):
            return
        gid = int(self._rows[r]["id"])
        ans = QMessageBox.question(
            self, t("history.delete_title"), t("history.delete_confirm")
        )
        if ans == QMessageBox.Yes:
            self._storage.delete_game(gid)
            self._reload()
