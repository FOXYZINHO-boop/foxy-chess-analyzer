"""PGN and FEN import/export with multi-level variations, NAGs, and Unicode comments (Qt-free)."""
from __future__ import annotations

import io
from pathlib import Path

import chess
import chess.pgn

_DEFAULT_STR_HEADERS = {
    "Event": "?",
    "Site": "?",
    "Date": "????.??.??",
    "Round": "?",
    "White": "?",
    "Black": "?",
    "Result": "*",
}


def _is_meaningful_game(game: chess.pgn.Game) -> bool:
    """Return True if parsed PGN game contains moves, a valid FEN, or real PGN headers."""
    if game.variations:
        return True
    if game.errors:
        return False
    if "FEN" in game.headers:
        try:
            game.board()
            return True
        except ValueError:
            return False
    # Reject garbage plain text that python-chess parses into an empty default-header stub
    for k, v in game.headers.items():
        if k not in _DEFAULT_STR_HEADERS:
            if (v or "").strip():
                return True
        elif v != _DEFAULT_STR_HEADERS[k]:
            return True
    return False


def read_games(text: str, limit: int = 500) -> list[chess.pgn.Game]:
    """Read all valid games from a PGN string (up to ``limit``), skipping non-PGN garbage."""
    if not text or not text.strip():
        return []
    stream, games = io.StringIO(text), []
    while len(games) < limit:
        try:
            g = chess.pgn.read_game(stream)
        except (ValueError, KeyError):
            break
        if g is None:
            break
        if not _is_meaningful_game(g):
            continue
        games.append(g)
    return games


def read_pgn_file(path: str | Path) -> list[chess.pgn.Game]:
    """Read PGN games from disk with UTF-8/UTF-16 BOM detection and Latin-1 fallback."""
    data = Path(path).read_bytes()
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        encodings = ("utf-16", "utf-8-sig", "latin-1")
    elif b"\x00" in data[:256]:
        encodings = ("utf-16-le", "utf-16-be", "utf-8-sig", "latin-1")
    else:
        encodings = ("utf-8-sig", "latin-1")

    for enc in encodings:
        try:
            return read_games(data.decode(enc))
        except UnicodeDecodeError:
            continue
    return []


def game_from_fen(fen: str) -> chess.pgn.Game:
    """Create a game starting from a FEN string. Raises ValueError if illegal."""
    board = chess.Board(fen.strip())
    if not board.is_valid():
        raise ValueError("Invalid position: " + str(board.status()))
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
    include_variations: bool = True,
) -> str:
    """Export PGN combining mainline ``[%eval ...]``, NAGs, review comments, and full nested variations.

    Never mutates ``game`` in place. Preserves arbitrary-depth ``( ... )`` variations,
    existing NAGs, and Unicode comments, and avoids duplicating ``[%eval ...]`` or review
    annotations on re-export.
    """
    from .review.criteria import MoveClass, class_label

    class_to_nag = {
        MoveClass.BRILHANTE: chess.pgn.NAG_BRILLIANT_MOVE,   # $3 (!!)
        MoveClass.OTIMO: chess.pgn.NAG_GOOD_MOVE,            # $1 (!)
        MoveClass.IMPRECISAO: chess.pgn.NAG_DUBIOUS_MOVE,    # $6 (?!)
        MoveClass.ERRO: chess.pgn.NAG_MISTAKE,               # $2 (?)
        MoveClass.PERDIDO: chess.pgn.NAG_MISTAKE,            # $2 (?)
        MoveClass.ERRO_GRAVE: chess.pgn.NAG_BLUNDER,         # $4 (??)
    }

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
    if (game.comment or "").strip():
        out.comment = game.comment.strip()

    def _copy_children(
        src: chess.pgn.GameNode,
        dst: chess.pgn.GameNode,
        on_mainline: bool,
        ply: int,
    ) -> None:
        for idx, src_child in enumerate(src.variations):
            if not include_variations and idx > 0:
                continue
            if src_child.move is None:
                continue
            child_is_mainline = on_mainline and (idx == 0)
            dst_child = dst.add_variation(src_child.move)
            dst_child.nags = set(src_child.nags)

            existing = (src_child.comment or "").strip()
            parts: list[str] = []

            if child_is_mainline:
                an = analyses.get(ply) if analyses else None
                if an is not None and an.top is not None:
                    top = an.top
                    if top.mate is not None:
                        ev = f"#{top.mate}" if top.mate > 0 else f"#-{abs(top.mate)}"
                    else:
                        ev = f"{(top.cp or 0) / 100.0:+.2f}"
                    eval_tag = f"[%eval {ev}]"
                    if "[%eval " not in existing:
                        parts.append(eval_tag)

                if review is not None:
                    mr = review.move_at(ply)
                    if mr is not None:
                        nag = class_to_nag.get(mr.move_class)
                        if nag is not None:
                            dst_child.nags.add(nag)
                        label = class_label(mr.move_class)
                        review_txt = f"[{label}] {mr.explanation}".strip()
                        if review_txt and review_txt not in existing:
                            parts.append(review_txt)

            if existing:
                parts.append(existing)

            if parts:
                dst_child.comment = " ".join(parts)

            _copy_children(src_child, dst_child, child_is_mainline, ply + 1)

    _copy_children(game, out, True, 1)

    exporter = chess.pgn.StringExporter(
        headers=True,
        variations=include_variations,
        comments=True,
    )
    return out.accept(exporter) + "\n"
