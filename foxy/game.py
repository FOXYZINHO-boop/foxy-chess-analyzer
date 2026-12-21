"""Modelo da partida em exibição: lista de posições e navegação."""
from __future__ import annotations
from typing import Optional
import chess, chess.pgn


class GameModel:
    def __init__(self, game: Optional[chess.pgn.Game] = None):
        self.set_game(game or chess.pgn.Game())

    def set_game(self, game: chess.pgn.Game) -> None:
        self.game = game
        self.start_board = game.board()
        self.moves: list[chess.Move] = list(game.mainline_moves())
        self.ply = 0
        self._rebuild()

    def _rebuild(self) -> None:
        b = self.start_board.copy()
        self.boards = [b.copy()]
        self.sans: list[str] = []
        for m in self.moves:
            self.sans.append(b.san(m))
            b.push(m)
            self.boards.append(b.copy())

    @property
    def board(self) -> chess.Board:
        return self.boards[self.ply]

    @property
    def last_move(self) -> Optional[chess.Move]:
        return self.moves[self.ply - 1] if self.ply > 0 else None

    def go(self, ply: int) -> bool:
        ply = max(0, min(len(self.moves), ply))
        changed = ply != self.ply
        self.ply = ply
        return changed

    def push_user(self, move: chess.Move) -> None:
        """Lance do usuário: segue a linha principal se coincidir, senão substitui o restante."""
        if self.ply < len(self.moves) and self.moves[self.ply] == move:
            self.ply += 1
            return
        self.moves = self.moves[: self.ply] + [move]
        self._rebuild()
        self.ply = len(self.moves)

    def move_number_label(self, ply_index: int) -> str:
        """Rótulo SAN com numeração, p.ex. '12. Nf3' / '12... Nc6' (ply_index 0-based)."""
        b = self.boards[ply_index]
        n = b.fullmove_number
        return f"{n}. {self.sans[ply_index]}" if b.turn == chess.WHITE else f"{n}... {self.sans[ply_index]}"
