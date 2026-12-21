"""Painel de Game Review limpo e interativo: precisão, gráfico com hover, pílulas clicáveis e momentos."""
from __future__ import annotations
from typing import Optional
import chess
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget,
)
from ..review.classify import GameReview, MoveReview
from ..review.criteria import CLASS_META, CLASS_ORDER, MoveClass
from .badges import badge_icon, badge_pixmap
from .evalgraph import EvalGraph


class _CategoryPill(QFrame):
    clicked = Signal(object)  # MoveClass

    def __init__(self, mc: MoveClass, white_count: int, black_count: int, parent=None):
        super().__init__(parent)
        self._mc = mc
        label, _, col = CLASS_META[mc]
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(
            f"{label}: {white_count} das Brancas · {black_count} das Pretas\n"
            f"Clique para ir ao próximo lance '{label}'"
        )
        self.setStyleSheet(
            f"QFrame {{ background: #1a1c21; border: 1px solid #2b2e36; border-radius: 7px; }}"
            f"QFrame:hover {{ background: #23262e; border-color: {col}; }}"
            f"QLabel {{ border: none; background: transparent; }}"
        )
        lay = QHBoxLayout(self)
        lay.setContentsMargins(7, 4, 7, 4)
        lay.setSpacing(6)

        ic = QLabel()
        ic.setPixmap(badge_pixmap(mc, 16))
        ic.setFixedSize(16, 16)
        nm = QLabel(label)
        nm.setStyleSheet("color: #d6dae0; font-size: 12px; font-weight: 500;")

        w_lbl = QLabel(str(white_count))
        w_lbl.setAlignment(Qt.AlignCenter)
        w_lbl.setFixedSize(22, 18)
        w_lbl.setStyleSheet(
            "background: #e6e8ec; color: #16171a; border-radius: 4px; font-size: 11px; font-weight: 700;"
            if white_count > 0
            else "background: #2b2e35; color: #666b75; border-radius: 4px; font-size: 11px;"
        )

        b_lbl = QLabel(str(black_count))
        b_lbl.setAlignment(Qt.AlignCenter)
        b_lbl.setFixedSize(22, 18)
        b_lbl.setStyleSheet(
            "background: #101114; color: #eceef2; border: 1px solid #3c404a; border-radius: 4px; font-size: 11px; font-weight: 700;"
            if black_count > 0
            else "background: #181a1e; color: #565b64; border: 1px solid #272a30; border-radius: 4px; font-size: 11px;"
        )

        lay.addWidget(ic)
        lay.addWidget(nm, 1)
        lay.addWidget(w_lbl)
        lay.addWidget(b_lbl)

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.LeftButton:
            self.clicked.emit(self._mc)
        super().mousePressEvent(e)


class ReviewPanel(QFrame):
    plySelected = Signal(int)
    retryRequested = Signal(int)
    retryCancelled = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        self._review: Optional[GameReview] = None
        self._current_ply: int = 0

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)

        # Precisão estimada em dois cards modernos (Brancas / Pretas)
        acc_row = QHBoxLayout()
        acc_row.setSpacing(8)

        self.white_card = QFrame()
        self.white_card.setStyleSheet(
            "QFrame { background: #e8eaee; border: 1px solid #cfd3da; border-radius: 8px; }"
            "QFrame:hover { border-color: #f28c28; }"
            "QLabel { background: transparent; border: none; color: #16171a; }"
        )
        wl = QHBoxLayout(self.white_card)
        wl.setContentsMargins(10, 5, 10, 5)
        wl.addWidget(QLabel("Brancas"))
        wl.addStretch(1)
        self.white_acc = QLabel("—")
        self.white_acc.setStyleSheet("font-size: 14px; font-weight: 800; color: #16171a;")
        wl.addWidget(self.white_acc)

        self.black_card = QFrame()
        self.black_card.setStyleSheet(
            "QFrame { background: #14161a; border: 1px solid #323640; border-radius: 8px; }"
            "QFrame:hover { border-color: #f28c28; }"
            "QLabel { background: transparent; border: none; color: #e8eaed; }"
        )
        bl = QHBoxLayout(self.black_card)
        bl.setContentsMargins(10, 5, 10, 5)
        bl.addWidget(QLabel("Pretas"))
        bl.addStretch(1)
        self.black_acc = QLabel("—")
        self.black_acc.setStyleSheet("font-size: 14px; font-weight: 800; color: #f2f4f8;")
        bl.addWidget(self.black_acc)

        self.white_card.setToolTip("Precisão estimada das Brancas (critério próprio do Foxy)")
        self.black_card.setToolTip("Precisão estimada das Pretas (critério próprio do Foxy)")
        acc_row.addWidget(self.white_card, 1)
        acc_row.addWidget(self.black_card, 1)
        lay.addLayout(acc_row)

        # Gráfico interativo de avaliação
        self.graph = EvalGraph()
        self.graph.plySelected.connect(self.plySelected)
        lay.addWidget(self.graph)

        # Grade de pílulas clicáveis por classificação (simples e clara: B claro / P escuro)
        self.counts_box = QWidget()
        self.counts_grid = QGridLayout(self.counts_box)
        self.counts_grid.setContentsMargins(0, 0, 0, 0)
        self.counts_grid.setHorizontalSpacing(6)
        self.counts_grid.setVerticalSpacing(5)
        lay.addWidget(self.counts_box)

        # Momentos decisivos clicáveis
        self.moments_row_w = QWidget()
        self.moments_lay = QHBoxLayout(self.moments_row_w)
        self.moments_lay.setContentsMargins(0, 2, 0, 0)
        self.moments_lay.setSpacing(5)
        lay.addWidget(self.moments_row_w)

        # Banner discreto exibido APENAS durante o modo "Tentar novamente"
        self.retry_banner = QFrame()
        self.retry_banner.setStyleSheet(
            "QFrame { background: #1a1c21; border: 1px solid #f28c28; border-radius: 7px; }"
            "QLabel { border: none; background: transparent; }"
        )
        rl = QHBoxLayout(self.retry_banner)
        rl.setContentsMargins(8, 5, 8, 5)
        self.move_expl = QLabel("")
        self.move_expl.setWordWrap(True)
        self.exit_retry_btn = QPushButton("Sair")
        self.exit_retry_btn.clicked.connect(self.retryCancelled)
        rl.addWidget(self.move_expl, 1)
        rl.addWidget(self.exit_retry_btn)
        self.retry_banner.setVisible(False)
        lay.addWidget(self.retry_banner)

        self.setVisible(False)

    def clear_review(self) -> None:
        self._review = None
        self._current_ply = 0
        self.graph.clear()
        self.retry_banner.setVisible(False)
        self.setVisible(False)

    def set_review(self, review: GameReview) -> None:
        self._review = review
        self.white_acc.setText(f"{review.white_accuracy:.1f}%")
        self.black_acc.setText(f"{review.black_accuracy:.1f}%")

        markers = {m.ply: m.move_class for m in review.moves}
        labels = {}
        for m in review.moves:
            num = (m.ply + 1) // 2
            labels[m.ply] = f"{num}.{m.san}" if m.mover == chess.WHITE else f"{num}…{m.san}"
        self.graph.set_data(review.eval_points, markers, labels)
        self._fill_counts(review)
        self._fill_moments(review)
        self.retry_banner.setVisible(False)
        self.setVisible(True)
        self.show_ply(self._current_ply)

    def _fill_counts(self, review: GameReview) -> None:
        while self.counts_grid.count():
            item = self.counts_grid.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        active = [
            c for c in CLASS_ORDER
            if review.white_counts.get(c, 0) > 0 or review.black_counts.get(c, 0) > 0
        ]
        if not active:
            self.counts_box.setVisible(False)
            return
        self.counts_box.setVisible(True)
        for idx, mc in enumerate(active):
            r, c = divmod(idx, 2)
            pill = _CategoryPill(mc, review.white_counts.get(mc, 0), review.black_counts.get(mc, 0))
            pill.clicked.connect(self._jump_to_class)
            self.counts_grid.addWidget(pill, r, c)

    def _jump_to_class(self, mc: MoveClass) -> None:
        if not self._review:
            return
        plies = [m.ply for m in self._review.moves if m.move_class == mc]
        if not plies:
            return
        nxt = next((p for p in plies if p > self._current_ply), plies[0])
        self.plySelected.emit(nxt)

    def _fill_moments(self, review: GameReview) -> None:
        while self.moments_lay.count():
            item = self.moments_lay.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        if not review.key_moments:
            self.moments_row_w.setVisible(False)
            return
        self.moments_row_w.setVisible(True)
        lbl = QLabel("Chave:")
        lbl.setObjectName("muted")
        self.moments_lay.addWidget(lbl)
        for ply in review.key_moments[:5]:
            mr = review.move_at(ply)
            if mr is None:
                continue
            num = (ply + 1) // 2
            tag = f"{num}.{mr.san}" if mr.mover == chess.WHITE else f"{num}…{mr.san}"
            btn = QPushButton(tag)
            btn.setIcon(badge_icon(mr.move_class, 13))
            btn.setCursor(Qt.PointingHandCursor)
            btn.setFocusPolicy(Qt.NoFocus)
            btn.setToolTip(f"{CLASS_META[mr.move_class][0]}: {mr.explanation}")
            btn.setStyleSheet(
                "QPushButton { background: #1a1c21; border: 1px solid #2e323c; border-radius: 6px; "
                "padding: 3px 7px; font-size: 11px; }"
                "QPushButton:hover { background: #262a34; border-color: #f28c28; }"
            )
            btn.clicked.connect(lambda _=False, p=ply: self.plySelected.emit(p))
            self.moments_lay.addWidget(btn)
        self.moments_lay.addStretch(1)

    def show_ply(self, ply: int) -> None:
        self._current_ply = ply
        self.graph.set_current_ply(ply)
        self.retry_banner.setVisible(False)

    def show_retry_prompt(self, mr: MoveReview, feedback: str = "") -> None:
        lado = "Brancas" if mr.mover == chess.WHITE else "Pretas"
        self.move_expl.setText(
            feedback or f"Tentar novamente ({lado}): encontre lance melhor que {mr.san}."
        )
        self.retry_banner.setVisible(True)
