"""Modelo da partida em exibição: lista de posições, navegação e exploração de variantes (sem Qt)."""
from __future__ import annotations
from typing import Optional
import chess
import chess.pgn


class GameModel:
    def __init__(self, game: Optional[chess.pgn.Game] = None):
        self.set_game(game or chess.pgn.Game())

    def set_game(self, game: chess.pgn.Game) -> None:
        self.game = game
        self.start_board = game.board()
        self.moves: list[chess.Move] = list(game.mainline_moves())
        self.ply = 0
        # Non-destructive variation / side-line state
        self.in_variation: bool = False
        self.variation_anchor_ply: int = 0
        self.variation_moves: list[chess.Move] = []
        self.variation_boards: list[chess.Board] = []
        self.variation_sans: list[str] = []
        self.variation_ply: int = 0
        self._rebuild()

    def _rebuild(self) -> None:
        b = self.start_board.copy()
        self.boards = [b.copy()]
        self.sans: list[str] = []
        for m in self.moves:
            self.sans.append(b.san(m))
            b.push(m)
            self.boards.append(b.copy())

    def _rebuild_variation(self) -> None:
        anchor = self.boards[self.variation_anchor_ply].copy()
        self.variation_boards = [anchor.copy()]
        self.variation_sans = []
        for m in self.variation_moves:
            self.variation_sans.append(anchor.san(m))
            anchor.push(m)
            self.variation_boards.append(anchor.copy())

    @property
    def board(self) -> chess.Board:
        if self.in_variation:
            return self.variation_boards[self.variation_ply]
        return self.boards[self.ply]

    @property
    def current_board(self) -> chess.Board:
        return self.board

    @property
    def last_move(self) -> Optional[chess.Move]:
        if self.in_variation:
            if self.variation_ply > 0:
                return self.variation_moves[self.variation_ply - 1]
            return self.moves[self.variation_anchor_ply - 1] if self.variation_anchor_ply > 0 else None
        return self.moves[self.ply - 1] if self.ply > 0 else None

    def board_at(self, ply: int) -> chess.Board:
        idx = max(0, min(len(self.moves), ply))
        return self.boards[idx]

    def go(self, ply: int) -> bool:
        was_in_var = self.in_variation
        if was_in_var:
            self._clear_variation_state()
        ply = max(0, min(len(self.moves), ply))
        changed = was_in_var or (ply != self.ply)
        self.ply = ply
        return changed

    def go_to(self, ply: int) -> bool:
        return self.go(ply)

    def next_move(self) -> bool:
        if self.in_variation:
            if self.variation_ply < len(self.variation_moves):
                self.variation_ply += 1
                return True
            return False
        return self.go(self.ply + 1)

    def prev_move(self) -> bool:
        if self.in_variation:
            if self.variation_ply > 1:
                self.variation_ply -= 1
                return True
            # Stepping back past the first variation move exits cleanly to the anchor
            self.exit_variation()
            return True
        return self.go(self.ply - 1)

    def first(self) -> bool:
        return self.go(0)

    def last(self) -> bool:
        return self.go(len(self.moves))

    def _clear_variation_state(self) -> None:
        self.in_variation = False
        self.variation_anchor_ply = 0
        self.variation_moves = []
        self.variation_boards = []
        self.variation_sans = []
        self.variation_ply = 0

    def exit_variation(self) -> None:
        if not self.in_variation:
            return
        anchor = self.variation_anchor_ply
        self._clear_variation_state()
        self.ply = anchor

    def enter_variation_move(self, move: chess.Move) -> bool:
        """Play a legal move non-destructively without altering the mainline.

        - If not in a variation and `move` matches the next mainline move, simply advances mainline.
        - Otherwise opens (or continues/branches) a temporary variation from the current position.
        Returns True if the move was legal and applied, False otherwise.
        """
        if move not in self.board.legal_moves:
            return False

        if not self.in_variation:
            if self.ply < len(self.moves) and self.moves[self.ply] == move:
                self.ply += 1
                return True
            self.in_variation = True
            self.variation_anchor_ply = self.ply
            self.variation_moves = [move]
            self._rebuild_variation()
            self.variation_ply = 1
            return True

        # Already inside a variation
        if self.variation_ply < len(self.variation_moves) and self.variation_moves[self.variation_ply] == move:
            self.variation_ply += 1
            return True
        self.variation_moves = self.variation_moves[: self.variation_ply] + [move]
        self._rebuild_variation()
        self.variation_ply = len(self.variation_moves)
        return True

    def push_variation_move(self, move: chess.Move) -> bool:
        """Alias for `enter_variation_move`."""
        return self.enter_variation_move(move)

    def variation_san(self) -> list[str]:
        """Formatted numbered SAN moves for the active variation (e.g. ['3... Nf6', '4. d4'])."""
        if not self.in_variation or not self.variation_moves:
            return []
        out: list[str] = []
        for idx, san in enumerate(self.variation_sans):
            b = self.variation_boards[idx]
            n = b.fullmove_number
            out.append(f"{n}. {san}" if b.turn == chess.WHITE else f"{n}... {san}")
        return out

    def push_user(self, move: chess.Move) -> None:
        """Lance do usuário: segue a linha principal se coincidir, senão substitui o restante."""
        if self.in_variation:
            self.exit_variation()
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
