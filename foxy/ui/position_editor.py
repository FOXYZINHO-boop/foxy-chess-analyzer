"""Visual custom position / FEN editor dialog with cached SVG piece rendering."""
from __future__ import annotations

from typing import Optional

import chess
from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDialog, QHBoxLayout, QLabel,
    QLineEdit, QPushButton, QVBoxLayout, QWidget,
)

from ..i18n import is_rtl, t
from ..pieces import DEFAULT_PIECE_SET
from .board import get_piece_renderer
from .theme import BORDER, DARK_SQ, LIGHT_SQ

_PALETTE = [
    ("wK", chess.Piece(chess.KING, chess.WHITE)),
    ("wQ", chess.Piece(chess.QUEEN, chess.WHITE)),
    ("wR", chess.Piece(chess.ROOK, chess.WHITE)),
    ("wB", chess.Piece(chess.BISHOP, chess.WHITE)),
    ("wN", chess.Piece(chess.KNIGHT, chess.WHITE)),
    ("wP", chess.Piece(chess.PAWN, chess.WHITE)),
    ("bK", chess.Piece(chess.KING, chess.BLACK)),
    ("bQ", chess.Piece(chess.QUEEN, chess.BLACK)),
    ("bR", chess.Piece(chess.ROOK, chess.BLACK)),
    ("bB", chess.Piece(chess.BISHOP, chess.BLACK)),
    ("bN", chess.Piece(chess.KNIGHT, chess.BLACK)),
    ("bP", chess.Piece(chess.PAWN, chess.BLACK)),
]


def _palette_icon(piece_set: str, symbol: str, size: int = 26) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    ren = get_piece_renderer(piece_set, symbol)
    if ren is not None:
        ren.render(p, QRectF(1, 1, size - 2, size - 2))
    p.end()
    return QIcon(pm)


class _EditableBoard(QWidget):
    boardChanged = Signal()

    def __init__(self, board: chess.Board, piece_set: str = DEFAULT_PIECE_SET, parent=None):
        super().__init__(parent)
        self.setLayoutDirection(Qt.LeftToRight)
        self.setFixedSize(384, 384)
        self.board = board.copy()
        self.piece_set = piece_set
        self.brush: Optional[chess.Piece] = chess.Piece(chess.QUEEN, chess.WHITE)

    def _sq_rect(self, sq: int) -> QRectF:
        s = self.width() / 8.0
        f, r = chess.square_file(sq), chess.square_rank(sq)
        return QRectF(f * s, (7 - r) * s, s, s)

    def paintEvent(self, _) -> None:
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        for sq in chess.SQUARES:
            r = self._sq_rect(sq)
            light = (chess.square_file(sq) + chess.square_rank(sq)) % 2 == 1
            p.fillRect(r, QColor(LIGHT_SQ if light else DARK_SQ))
            pc = self.board.piece_at(sq)
            if pc is not None:
                key = ("w" if pc.color else "b") + pc.symbol().upper()
                ren = get_piece_renderer(self.piece_set, key)
                if ren is not None:
                    ren.render(p, r)
        p.setPen(QPen(QColor(BORDER), 1.0))
        p.setBrush(Qt.NoBrush)
        p.drawRect(QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0))

    def mousePressEvent(self, e) -> None:
        s = self.width() / 8.0
        col = int(e.position().x() // s)
        row = int(e.position().y() // s)
        if not (0 <= col < 8 and 0 <= row < 8):
            return
        sq = chess.square(col, 7 - row)
        if e.button() == Qt.RightButton or self.brush is None:
            self.board.remove_piece_at(sq)
        elif e.button() == Qt.LeftButton:
            cur = self.board.piece_at(sq)
            if cur == self.brush:
                self.board.remove_piece_at(sq)
            else:
                self.board.set_piece_at(sq, self.brush)
        # Clear stale en-passant & invalid castling rights after any manual square edit
        self.board.ep_square = None
        self.board.castling_rights = self.board.clean_castling_rights()
        self.update()
        self.boardChanged.emit()


class PositionEditorDialog(QDialog):
    def __init__(
        self,
        initial_board: Optional[chess.Board] = None,
        parent=None,
        piece_set: str = DEFAULT_PIECE_SET,
    ):
        super().__init__(parent)
        self.setLayoutDirection(Qt.RightToLeft if is_rtl() else Qt.LeftToRight)
        self.setWindowTitle(t("editor.title"))
        self.result_fen: Optional[str] = None

        board = (initial_board or chess.Board()).copy()
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(12)

        self.ed_board = _EditableBoard(board, piece_set=piece_set)
        self.ed_board.boardChanged.connect(self._sync_controls_from_board)
        top.addWidget(self.ed_board)

        side = QVBoxLayout()
        side.setSpacing(8)
        side.addWidget(QLabel(t("editor.palette_hint")))

        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        for row_slice in (_PALETTE[:6], _PALETTE[6:]):
            pr = QHBoxLayout()
            pr.setSpacing(5)
            for key, piece in row_slice:
                btn = QPushButton()
                btn.setIcon(_palette_icon(piece_set, key, 26))
                btn.setIconSize(QSize(26, 26))
                btn.setCheckable(True)
                btn.setCursor(Qt.PointingHandCursor)
                btn.setFixedSize(40, 40)
                btn.clicked.connect(lambda _=False, p=piece: setattr(self.ed_board, "brush", p))
                self._group.addButton(btn)
                pr.addWidget(btn)
                if key == "wQ":
                    btn.setChecked(True)
            side.addLayout(pr)

        erase_btn = QPushButton(t("editor.eraser"))
        erase_btn.setCheckable(True)
        erase_btn.setCursor(Qt.PointingHandCursor)
        erase_btn.clicked.connect(lambda: setattr(self.ed_board, "brush", None))
        self._group.addButton(erase_btn)
        side.addWidget(erase_btn)

        act_row = QHBoxLayout()
        act_row.setSpacing(6)
        init_btn = QPushButton(t("editor.start_pos"))
        init_btn.setCursor(Qt.PointingHandCursor)
        init_btn.clicked.connect(self._set_start)
        clear_btn = QPushButton(t("app.clear"))
        clear_btn.setCursor(Qt.PointingHandCursor)
        clear_btn.clicked.connect(self._set_empty)
        act_row.addWidget(init_btn)
        act_row.addWidget(clear_btn)
        side.addLayout(act_row)

        turn_row = QHBoxLayout()
        turn_row.setSpacing(6)
        turn_row.addWidget(QLabel(t("editor.turn")))
        self.turn_cb = QComboBox()
        self.turn_cb.addItem(t("app.white"), chess.WHITE)
        self.turn_cb.addItem(t("app.black"), chess.BLACK)
        self.turn_cb.setCurrentIndex(0 if board.turn == chess.WHITE else 1)
        self.turn_cb.currentIndexChanged.connect(self._sync_meta_to_board)
        turn_row.addWidget(self.turn_cb, 1)
        side.addLayout(turn_row)

        side.addWidget(QLabel(t("editor.castling")))
        cr_row = QHBoxLayout()
        cr_row.setSpacing(6)
        self.chk_wk = QCheckBox(t("editor.castle_wk"))
        self.chk_wk.setChecked(board.has_kingside_castling_rights(chess.WHITE))
        self.chk_wq = QCheckBox(t("editor.castle_wq"))
        self.chk_wq.setChecked(board.has_queenside_castling_rights(chess.WHITE))
        self.chk_bk = QCheckBox(t("editor.castle_bk"))
        self.chk_bk.setChecked(board.has_kingside_castling_rights(chess.BLACK))
        self.chk_bq = QCheckBox(t("editor.castle_bq"))
        self.chk_bq.setChecked(board.has_queenside_castling_rights(chess.BLACK))
        for chk in (self.chk_wk, self.chk_wq, self.chk_bk, self.chk_bq):
            chk.toggled.connect(self._sync_meta_to_board)
            cr_row.addWidget(chk)
        side.addLayout(cr_row)
        side.addStretch(1)

        top.addLayout(side)
        root.addLayout(top)

        fen_row = QHBoxLayout()
        fen_row.setSpacing(6)
        fen_row.addWidget(QLabel(t("editor.fen")))
        self.fen_edit = QLineEdit(board.fen())
        self.fen_edit.setLayoutDirection(Qt.LeftToRight)
        self.fen_edit.editingFinished.connect(self._load_from_fen_edit)
        fen_row.addWidget(self.fen_edit, 1)
        root.addLayout(fen_row)

        self.valid_lbl = QLabel("")
        self.valid_lbl.setObjectName("muted")
        root.addWidget(self.valid_lbl)

        foot = QHBoxLayout()
        foot.setSpacing(8)
        foot.addStretch(1)
        self.ok_btn = QPushButton(t("editor.analyze_btn"))
        self.ok_btn.setObjectName("primary")
        self.ok_btn.setCursor(Qt.PointingHandCursor)
        self.ok_btn.clicked.connect(self._accept_if_valid)
        cancel_btn = QPushButton(t("app.cancel"))
        cancel_btn.setCursor(Qt.PointingHandCursor)
        cancel_btn.clicked.connect(self.reject)
        foot.addWidget(self.ok_btn)
        foot.addWidget(cancel_btn)
        root.addLayout(foot)

        self._validate()

    def _set_start(self) -> None:
        self.ed_board.board = chess.Board()
        self.ed_board.update()
        self._sync_controls_from_board()

    def _set_empty(self) -> None:
        self.ed_board.board = chess.Board(None)
        self.ed_board.update()
        self._sync_controls_from_board()

    def _sync_controls_from_board(self) -> None:
        b = self.ed_board.board
        self.turn_cb.blockSignals(True)
        self.turn_cb.setCurrentIndex(0 if b.turn == chess.WHITE else 1)
        self.turn_cb.blockSignals(False)
        for chk, val in (
            (self.chk_wk, b.has_kingside_castling_rights(chess.WHITE)),
            (self.chk_wq, b.has_queenside_castling_rights(chess.WHITE)),
            (self.chk_bk, b.has_kingside_castling_rights(chess.BLACK)),
            (self.chk_bq, b.has_queenside_castling_rights(chess.BLACK)),
        ):
            chk.blockSignals(True)
            chk.setChecked(val)
            chk.blockSignals(False)
        self._sync_fen_from_board()

    def _sync_meta_to_board(self) -> None:
        b = self.ed_board.board
        b.turn = self.turn_cb.currentData()
        cr = ""
        if self.chk_wk.isChecked():
            cr += "K"
        if self.chk_wq.isChecked():
            cr += "Q"
        if self.chk_bk.isChecked():
            cr += "k"
        if self.chk_bq.isChecked():
            cr += "q"
        b.set_castling_fen(cr or "-")
        self._sync_fen_from_board()

    def _sync_fen_from_board(self) -> None:
        self.fen_edit.setText(self.ed_board.board.fen())
        self._validate()

    def _load_from_fen_edit(self) -> None:
        try:
            b = chess.Board(self.fen_edit.text().strip())
        except ValueError:
            self.valid_lbl.setText(t("editor.fen_invalid"))
            self.ok_btn.setEnabled(False)
            return
        self.ed_board.board = b
        self.ed_board.update()
        self._sync_controls_from_board()

    def _validate(self) -> bool:
        b = self.ed_board.board
        if b.is_valid():
            self.valid_lbl.setText(t("editor.pos_valid"))
            self.ok_btn.setEnabled(True)
            return True
        self.valid_lbl.setText(t("editor.pos_illegal"))
        self.ok_btn.setEnabled(False)
        return False

    def _accept_if_valid(self) -> None:
        if self._validate():
            self.result_fen = self.ed_board.board.fen()
            self.accept()
