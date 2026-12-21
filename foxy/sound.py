"""Reprodução leve e assíncrona de sons de xadrez (sem dependência de Qt)."""
from __future__ import annotations
import os
import sys
from pathlib import Path
from typing import Optional
import chess
from .paths import app_root

if sys.platform == "win32":
    import winsound
else:  # pragma: no cover
    winsound = None


def sounds_dir() -> Path:
    return app_root() / "assets" / "sounds"


def sound_kind_for_move(
    board_before: chess.Board,
    move: chess.Move,
    board_after: Optional[chess.Board] = None,
) -> str:
    """Retorna 'check', 'capture', 'castle' ou 'move'."""
    after = board_after
    if after is None:
        after = board_before.copy()
        after.push(move)
    if after.is_check():
        return "check"
    if board_before.is_capture(move):
        return "capture"
    if board_before.is_castling(move):
        return "castle"
    return "move"


class SoundPlayer:
    def __init__(self, enabled: bool = True):
        self.enabled = enabled
        self._dir = sounds_dir()

    def play(self, kind: str) -> None:
        if not self.enabled or os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            return
        wav = self._dir / f"{kind}.wav"
        if not wav.is_file() or winsound is None:
            return
        try:
            winsound.PlaySound(
                str(wav),
                winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT,
            )
        except RuntimeError:
            pass

    def play_move(
        self,
        board_before: chess.Board,
        move: chess.Move,
        board_after: Optional[chess.Board] = None,
    ) -> str:
        kind = sound_kind_for_move(board_before, move, board_after)
        self.play(kind)
        return kind
