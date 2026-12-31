"""Opening & Phase Statistics Dashboard dialog with date filters and accuracy trend chart."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QFrame, QGridLayout, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QProgressBar, QPushButton, QScrollArea,
    QStackedWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from ..i18n import is_rtl, t
from ..review.criteria import CLASS_ORDER, class_label
from ..stats import OverallStats, PhaseStats, compute_stats
from ..storage import Storage
from .accuracy_chart import AccuracyChart
from .badges import badge_pixmap
from .theme import ACCENT, BORDER, SURFACE, TEXT, TEXT_SECONDARY


def _make_summary_card(title: str) -> tuple[QFrame, QLabel, QLabel]:
    card = QFrame()
    card.setObjectName("card")
    lay = QVBoxLayout(card)
    lay.setContentsMargins(14, 12, 14, 12)
    lay.setSpacing(4)
    lbl = QLabel(title)
    lbl.setObjectName("muted")
    val = QLabel("—")
    val.setStyleSheet(f"color: {TEXT}; font-size: 24px; font-weight: 700;")
    sub = QLabel("")
    sub.setObjectName("dim")
    lay.addWidget(lbl)
    lay.addWidget(val)
    lay.addWidget(sub)
    return card, val, sub


def _make_phase_card(title: str) -> tuple[QFrame, QLabel, QProgressBar, QLabel]:
    card = QFrame()
    card.setObjectName("card")
    lay = QVBoxLayout(card)
    lay.setContentsMargins(12, 10, 12, 10)
    lay.setSpacing(6)

    hdr = QHBoxLayout()
    lbl = QLabel(title)
    lbl.setStyleSheet(f"color: {TEXT}; font-weight: 600;")
    val = QLabel("—")
    val.setStyleSheet(f"color: {ACCENT}; font-weight: 700; font-size: 14px;")
    hdr.addWidget(lbl)
    hdr.addStretch(1)
    hdr.addWidget(val)
    lay.addLayout(hdr)

    bar = QProgressBar()
    bar.setRange(0, 100)
    bar.setTextVisible(False)
    bar.setFixedHeight(8)
    lay.addWidget(bar)

    meta = QLabel("")
    meta.setObjectName("dim")
    lay.addWidget(meta)
    return card, val, bar, meta


class StatsDialog(QDialog):
    """Aggregated accuracy by phase, accuracy evolution, move quality, and top openings."""

    def __init__(self, storage: Storage, parent=None):
        super().__init__(parent)
        self.setLayoutDirection(Qt.RightToLeft if is_rtl() else Qt.LeftToRight)
        self.setWindowTitle(t("stats.title"))
        self.resize(860, 640)
        self.setMinimumSize(700, 500)

        self._storage = storage

        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.setInterval(220)
        self._filter_timer.timeout.connect(self._refresh)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        # Top header: title + subtitle
        tcol = QVBoxLayout()
        tcol.setSpacing(2)
        title_lbl = QLabel(t("stats.title"))
        title_lbl.setObjectName("title")
        sub_lbl = QLabel(t("stats.subtitle"))
        sub_lbl.setObjectName("muted")
        sub_lbl.setWordWrap(True)
        tcol.addWidget(title_lbl)
        tcol.addWidget(sub_lbl)
        root.addLayout(tcol)

        # Header filter bar: player filter + date period filter
        filter_bar = QFrame()
        filter_bar.setObjectName("card_subtle")
        fbl = QHBoxLayout(filter_bar)
        fbl.setContentsMargins(10, 7, 10, 7)
        fbl.setSpacing(10)

        flbl = QLabel(t("stats.filter_player"))
        flbl.setObjectName("muted")
        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText(t("stats.filter_placeholder"))
        self.filter_edit.setMinimumWidth(140)
        self.filter_edit.setMaximumWidth(220)
        self.filter_edit.textChanged.connect(self._schedule_refresh)
        self.filter_edit.returnPressed.connect(self._refresh)
        fbl.addWidget(flbl)
        fbl.addWidget(self.filter_edit, 1)

        dlbl = QLabel(t("stats.filter_date"))
        dlbl.setObjectName("muted")
        self.date_cb = QComboBox()
        self.date_cb.setMinimumWidth(135)
        for days_val, i18n_key in (
            (None, "stats.date_all"),
            (7, "stats.date_7d"),
            (30, "stats.date_30d"),
            (90, "stats.date_90d"),
            (365, "stats.date_365d"),
        ):
            self.date_cb.addItem(t(i18n_key), days_val)
        self.date_cb.currentIndexChanged.connect(self._refresh)
        fbl.addWidget(dlbl)
        fbl.addWidget(self.date_cb)
        fbl.addStretch(1)
        root.addWidget(filter_bar)

        # Stack: 0 = empty state, 1 = dashboard
        self.stack = QStackedWidget()
        root.addWidget(self.stack, 1)

        # Page 0: Empty state
        empty_page = QWidget()
        el = QVBoxLayout(empty_page)
        el.addStretch(1)
        empty_card = QFrame()
        empty_card.setObjectName("card")
        ecl = QVBoxLayout(empty_card)
        ecl.setContentsMargins(28, 28, 28, 28)
        self.empty_lbl = QLabel(t("stats.empty"))
        self.empty_lbl.setAlignment(Qt.AlignCenter)
        self.empty_lbl.setWordWrap(True)
        self.empty_lbl.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 14px;")
        ecl.addWidget(self.empty_lbl)
        el.addWidget(empty_card)
        el.addStretch(1)
        self.stack.addWidget(empty_page)

        # Page 1: Scrollable dashboard
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        dash = QWidget()
        dl = QVBoxLayout(dash)
        dl.setContentsMargins(0, 4, 4, 4)
        dl.setSpacing(12)

        # Summary cards row
        sum_row = QHBoxLayout()
        sum_row.setSpacing(10)
        c_games, self.val_games, self.sub_games = _make_summary_card(t("stats.card_games"))
        c_acc, self.val_acc, self.sub_acc = _make_summary_card(t("stats.card_accuracy"))
        sum_row.addWidget(c_games, 1)
        sum_row.addWidget(c_acc, 1)
        dl.addLayout(sum_row)

        # Section: Accuracy Over Time
        tr_hdr = QLabel(t("stats.section_trend").upper())
        tr_hdr.setObjectName("section")
        dl.addWidget(tr_hdr)

        self.accuracy_chart = AccuracyChart()
        dl.addWidget(self.accuracy_chart)

        # Section: Accuracy by Game Phase
        ph_hdr = QLabel(t("stats.section_phases").upper())
        ph_hdr.setObjectName("section")
        dl.addWidget(ph_hdr)

        ph_row = QHBoxLayout()
        ph_row.setSpacing(10)
        self._phase_widgets: dict[str, tuple[QLabel, QProgressBar, QLabel]] = {}
        for phase_key, i18n_key in (
            ("abertura", "stats.card_opening"),
            ("meio_jogo", "stats.card_middlegame"),
            ("final", "stats.card_endgame"),
        ):
            card, val, bar, meta = _make_phase_card(t(i18n_key))
            ph_row.addWidget(card, 1)
            self._phase_widgets[phase_key] = (val, bar, meta)
        dl.addLayout(ph_row)

        # Section: Move Quality Breakdown
        mc_hdr = QLabel(t("stats.section_classes").upper())
        mc_hdr.setObjectName("section")
        dl.addWidget(mc_hdr)

        mc_card = QFrame()
        mc_card.setObjectName("card")
        mc_grid = QGridLayout(mc_card)
        mc_grid.setContentsMargins(12, 10, 12, 10)
        mc_grid.setHorizontalSpacing(10)
        mc_grid.setVerticalSpacing(8)
        self._class_count_labels: dict[str, QLabel] = {}
        for idx, mc in enumerate(CLASS_ORDER):
            pill = QFrame()
            pill.setStyleSheet(
                f"QFrame {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 7px; }}"
                f"QLabel {{ background: transparent; border: none; }}"
            )
            pl = QHBoxLayout(pill)
            pl.setContentsMargins(8, 5, 10, 5)
            pl.setSpacing(6)
            ic = QLabel()
            ic.setPixmap(badge_pixmap(mc, 18))
            ic.setFixedSize(18, 18)
            name = QLabel(class_label(mc))
            name.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 12px;")
            cnt = QLabel("0")
            cnt.setStyleSheet(f"color: {TEXT}; font-size: 13px; font-weight: 700;")
            pl.addWidget(ic)
            pl.addWidget(name, 1)
            pl.addWidget(cnt)
            mc_grid.addWidget(pill, idx // 3, idx % 3)
            self._class_count_labels[mc.value] = cnt
        dl.addWidget(mc_card)

        # Section: Top Openings
        op_hdr = QLabel(t("stats.section_openings").upper())
        op_hdr.setObjectName("section")
        dl.addWidget(op_hdr)

        self.openings_table = QTableWidget(0, 4)
        self.openings_table.setHorizontalHeaderLabels([
            t("stats.col_opening"),
            t("stats.col_games"),
            t("stats.col_record"),
            t("stats.col_accuracy"),
        ])
        self.openings_table.verticalHeader().setVisible(False)
        self.openings_table.setAlternatingRowColors(True)
        self.openings_table.setShowGrid(False)
        self.openings_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.openings_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.openings_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.openings_table.setMinimumHeight(180)
        hh = self.openings_table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        hh.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        dl.addWidget(self.openings_table, 1)

        scroll.setWidget(dash)
        self.stack.addWidget(scroll)

        # Footer
        foot = QHBoxLayout()
        foot.addStretch(1)
        close_btn = QPushButton(t("app.close"))
        close_btn.setObjectName("primary")
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.clicked.connect(self.accept)
        foot.addWidget(close_btn)
        root.addLayout(foot)

        self._refresh()

    def _schedule_refresh(self) -> None:
        self._filter_timer.start()

    def done(self, result: int) -> None:
        if self._filter_timer.isActive():
            self._filter_timer.stop()
        super().done(result)

    def closeEvent(self, e) -> None:
        if self._filter_timer.isActive():
            self._filter_timer.stop()
        super().closeEvent(e)

    def _refresh(self) -> None:
        if self._filter_timer.isActive():
            self._filter_timer.stop()

        days = self.date_cb.currentData()
        st: OverallStats = compute_stats(
            self._storage,
            player_filter=self.filter_edit.text().strip(),
            days=days,
        )
        if st.total_games == 0:
            self.accuracy_chart.clear()
            self.stack.setCurrentIndex(0)
            return
        self.stack.setCurrentIndex(1)

        self.val_games.setText(str(st.total_games))
        self.sub_games.setText(f"{st.wins}W / {st.draws}D / {st.losses}L")

        self.val_acc.setText(f"{st.avg_user_accuracy:.1f}%")
        self.sub_acc.setText(
            f"{t('app.white')}: {st.avg_white_accuracy:.1f}%  ·  {t('app.black')}: {st.avg_black_accuracy:.1f}%"
        )

        self.accuracy_chart.set_points(st.accuracy_trend, avg_acc=st.avg_user_accuracy)

        for phase_key, (val_lbl, bar, meta_lbl) in self._phase_widgets.items():
            ps: PhaseStats = st.phase_stats.get(phase_key, PhaseStats(phase=phase_key))
            if ps.moves_count > 0:
                val_lbl.setText(f"{ps.avg_accuracy:.1f}%")
                bar.setValue(int(round(max(0.0, min(100.0, ps.avg_accuracy)))))
                meta_lbl.setText(
                    f"{ps.moves_count} · ?? {ps.blunders} · ? {ps.mistakes} · ?! {ps.inaccuracies}"
                )
            else:
                val_lbl.setText("—")
                bar.setValue(0)
                meta_lbl.setText("—")

        for cls_key, cnt_lbl in self._class_count_labels.items():
            cnt_lbl.setText(str(st.move_class_counts.get(cls_key, 0)))

        self.openings_table.setRowCount(len(st.top_openings))
        for r, op in enumerate(st.top_openings):
            op_name = f"{op.eco} {op.name}".strip() if op.eco else op.name
            rec = f"{op.wins} / {op.draws} / {op.losses}"
            acc = f"{op.avg_accuracy:.1f}%"
            vals = (op_name, str(op.games), rec, acc)
            for c, txt in enumerate(vals):
                item = QTableWidgetItem(txt)
                if c in (1, 2, 3):
                    item.setTextAlignment(Qt.AlignCenter)
                self.openings_table.setItem(r, c, item)
