"""Editor visual de posições personalizadas (FEN) para estudo e análise."""
from __future__ import annotations
from typing import Optional
import chess
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDialog, QHBoxLayout, QLabel,
    QLineEdit, QPushButton, QVBoxLayout, QWidget,
)
from ..paths import pieces_dir
from .theme import DARK_SQ, LIGHT_SQ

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


class _EditableBoard(QWidget):
    boardChanged = Signal()

    def __init__(self, board: chess.Board, parent=None):
        super().__init__(parent)
        self.setFixedSize(384, 384)
        self.board = board.copy()
        self.brush: Optional[chess.Piece] = chess.Piece(chess.QUEEN, chess.WHITE)
        self._renderers = {}
        d = pieces_dir()
        for key, _ in _PALETTE:
            f = d / f"{key}.svg"
            if f.exists():
                self._renderers[key] = QSvgRenderer(str(f))

    def _sq_rect(self, sq: int) -> QRectF:
        s = self.width() / 8.0
        f, r = chess.square_file(sq), chess.square_rank(sq)
        return QRectF(f * s, (7 - r) * s, s, s)

    def paintEvent(self, _) -> None:
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        s = self.width() / 8.0
        for sq in chess.SQUARES:
            r = self._sq_rect(sq)
            light = (chess.square_file(sq) + chess.square_rank(sq)) % 2 == 1
            p.fillRect(r, QColor(LIGHT_SQ if light else DARK_SQ))
            pc = self.board.piece_at(sq)
            if pc is not None:
                key = ("w" if pc.color else "b") + pc.symbol().upper()
                ren = self._renderers.get(key)
                if ren:
                    ren.render(p, r)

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
        self.update()
        self.boardChanged.emit()


class PositionEditorDialog(QDialog):
    def __init__(self, initial_board: Optional[chess.Board] = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Criar posição personalizada")
        self.result_fen: Optional[str] = None

        board = (initial_board or chess.Board()).copy()
        root = QVBoxLayout(self)
        top = QHBoxLayout()

        self.ed_board = _EditableBoard(board)
        self.ed_board.boardChanged.connect(self._sync_fen_from_board)
        top.addWidget(self.ed_board)

        side = QVBoxLayout()
        side.addWidget(QLabel("Peça selecionada (clique direito apaga):"))

        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        for row_slice in (_PALETTE[:6], _PALETTE[6:]):
            pr = QHBoxLayout()
            for key, piece in row_slice:
                btn = QPushButton(piece.symbol())
                btn.setCheckable(True)
                btn.setFixedSize(36, 36)
                btn.clicked.connect(lambda _=False, p=piece: setattr(self.ed_board, "brush", p))
                self._group.addButton(btn)
                pr.addWidget(btn)
                if key == "wQ":
                    btn.setChecked(True)
            side.addLayout(pr)

        erase_btn = QPushButton("Borracha (remover peça)")
        erase_btn.setCheckable(True)
        erase_btn.clicked.connect(lambda: setattr(self.ed_board, "brush", None))
        self._group.addButton(erase_btn)
        side.addWidget(erase_btn)

        act_row = QHBoxLayout()
        init_btn = QPushButton("Posição inicial")
        init_btn.clicked.connect(self._set_start)
        clear_btn = QPushButton("Limpar")
        clear_btn.clicked.connect(self._set_empty)
        act_row.addWidget(init_btn)
        act_row.addWidget(clear_btn)
        side.addLayout(act_row)

        turn_row = QHBoxLayout()
        turn_row.addWidget(QLabel("Vez:"))
        self.turn_cb = QComboBox()
        self.turn_cb.addItem("Brancas", chess.WHITE)
        self.turn_cb.addItem("Pretas", chess.BLACK)
        self.turn_cb.setCurrentIndex(0 if board.turn == chess.WHITE else 1)
        self.turn_cb.currentIndexChanged.connect(self._sync_meta_to_board)
        turn_row.addWidget(self.turn_cb, 1)
        side.addLayout(turn_row)

        side.addWidget(QLabel("Roques permitidos:"))
        cr_row = QHBoxLayout()
        self.chk_wk = QCheckBox("O-O (B)"); self.chk_wk.setChecked(board.has_kingside_castling_rights(chess.WHITE))
        self.chk_wq = QCheckBox("O-O-O (B)"); self.chk_wq.setChecked(board.has_queenside_castling_rights(chess.WHITE))
        self.chk_bk = QCheckBox("O-O (P)"); self.chk_bk.setChecked(board.has_kingside_castling_rights(chess.BLACK))
        self.chk_bq = QCheckBox("O-O-O (P)"); self.chk_bq.setChecked(board.has_queenside_castling_rights(chess.BLACK))
        for chk in (self.chk_wk, self.chk_wq, self.chk_bk, self.chk_bq):
            chk.toggled.connect(self._sync_meta_to_board)
            cr_row.addWidget(chk)
        side.addLayout(cr_row)
        side.addStretch(1)

        top.addLayout(side)
        root.addLayout(top)

        fen_row = QHBoxLayout()
        fen_row.addWidget(QLabel("FEN:"))
        self.fen_edit = QLineEdit(board.fen())
        self.fen_edit.editingFinished.connect(self._load_from_fen_edit)
        fen_row.addWidget(self.fen_edit, 1)
        root.addLayout(fen_row)

        self.valid_lbl = QLabel("")
        self.valid_lbl.setObjectName("muted")
        root.addWidget(self.valid_lbl)

        foot = QHBoxLayout()
        foot.addStretch(1)
        self.ok_btn = QPushButton("Analisar posição")
        self.ok_btn.clicked.connect(self._accept_if_valid)
        cancel_btn = QPushButton("Cancelar")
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
        if self.chk_wk.isChecked(): cr += "K"
        if self.chk_wq.isChecked(): cr += "Q"
        if self.chk_bk.isChecked(): cr += "k"
        if self.chk_bq.isChecked(): cr += "q"
        b.set_castling_fen(cr or "-")
        self._sync_fen_from_board()

    def _sync_fen_from_board(self) -> None:
        self.fen_edit.setText(self.ed_board.board.fen())
        self._validate()

    def _load_from_fen_edit(self) -> None:
        try:
            b = chess.Board(self.fen_edit.text().strip())
        except ValueError:
            self.valid_lbl.setText("FEN com sintaxe inválida.")
            self.ok_btn.setEnabled(False)
            return
        self.ed_board.board = b
        self.ed_board.update()
        self._sync_controls_from_board()

    def _validate(self) -> bool:
        b = self.ed_board.board
        if b.is_valid():
            self.valid_lbl.setText("Posição válida.")
            self.ok_btn.setEnabled(True)
            return True
        self.valid_lbl.setText("Posição ilegal: verifique os dois reis, peões e xeque.")
        self.ok_btn.setEnabled(False)
        return False

    def _accept_if_valid(self) -> None:
        if self._validate():
            self.result_fen = self.ed_board.board.fen()
            self.accept()
