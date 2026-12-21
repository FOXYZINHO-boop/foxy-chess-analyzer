"""Leitura de PGN/FEN."""
from __future__ import annotations
import io
from pathlib import Path
import chess, chess.pgn


def read_games(text: str, limit: int = 500) -> list[chess.pgn.Game]:
    """Lê todas as partidas de um texto PGN (até `limit`)."""
    stream, games = io.StringIO(text), []
    while len(games) < limit:
        try:
            g = chess.pgn.read_game(stream)
        except (ValueError, KeyError):
            break
        if g is None:
            break
        if g.errors and not list(g.mainline_moves()):
            continue
        games.append(g)
    return games


def read_pgn_file(path: str | Path) -> list[chess.pgn.Game]:
    data = Path(path).read_bytes()
    for enc in ("utf-8-sig", "latin-1"):
        try:
            return read_games(data.decode(enc))
        except UnicodeDecodeError:
            continue
    return []


def game_from_fen(fen: str) -> chess.pgn.Game:
    """Cria uma partida a partir de um FEN. Levanta ValueError se inválido."""
    board = chess.Board(fen.strip())
    if not board.is_valid():
        raise ValueError("Posição ilegal: " + str(board.status()))
    g = chess.pgn.Game()
    g.setup(board)
    return g


def game_title(g: chess.pgn.Game) -> str:
    h = g.headers
    return f"{h.get('White', '?')} x {h.get('Black', '?')}  {h.get('Result', '*')}  {h.get('Date', '')}".strip()


def export_annotated_pgn(
    game: chess.pgn.Game,
    analyses: dict,
    review=None,
) -> str:
    """Exporta PGN com avaliações [%eval ...] e comentários do Game Review."""
    from .review.criteria import CLASS_META

    out = chess.pgn.Game()
    for k, v in game.headers.items():
        out.headers[k] = v
    out.headers["Annotator"] = "Foxy Chess Analyzer"
    if review is not None and review.opening is not None:
        out.headers["ECO"] = review.opening.eco
        out.headers["Opening"] = review.opening.name

    start_board = game.board()
    if start_board.epd() != chess.Board().epd():
        out.setup(start_board)

    node = out
    for idx, move in enumerate(game.mainline_moves()):
        ply = idx + 1
        node = node.add_variation(move)
        parts: list[str] = []

        an = analyses.get(ply)
        if an is not None and an.top is not None:
            top = an.top
            if top.mate is not None:
                ev = f"#{top.mate}" if top.mate > 0 else f"#-{abs(top.mate)}"
            else:
                ev = f"{(top.cp or 0) / 100.0:+.2f}"
            parts.append(f"[%eval {ev}]")

        if review is not None:
            mr = review.move_at(ply)
            if mr is not None:
                label, _, _ = CLASS_META[mr.move_class]
                parts.append(f"[{label}] {mr.explanation}")

        if parts:
            node.comment = " ".join(parts)

    exporter = chess.pgn.StringExporter(headers=True, variations=False, comments=True)
    return out.accept(exporter) + "\n"
