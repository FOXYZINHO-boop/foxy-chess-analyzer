"""Persistência local em SQLite: partidas, análises, classificações, histórico, config e cache (sem Qt)."""
from __future__ import annotations
import hashlib
import io
import json
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import chess
import chess.pgn
from .analysis_job import GameAnalysis
from .engine import PVLine, PositionAnalysis
from .paths import data_dir
from .review.classify import GameReview

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS games (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    game_hash TEXT UNIQUE NOT NULL,
    source TEXT NOT NULL DEFAULT 'pgn',
    source_id TEXT NOT NULL DEFAULT '',
    white TEXT NOT NULL DEFAULT '?',
    black TEXT NOT NULL DEFAULT '?',
    white_elo TEXT NOT NULL DEFAULT '',
    black_elo TEXT NOT NULL DEFAULT '',
    result TEXT NOT NULL DEFAULT '*',
    date TEXT NOT NULL DEFAULT '',
    event TEXT NOT NULL DEFAULT '',
    time_class TEXT NOT NULL DEFAULT '',
    opening TEXT NOT NULL DEFAULT '',
    pgn TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS analyses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    engine_name TEXT NOT NULL DEFAULT '',
    target_depth INTEGER NOT NULL,
    multipv INTEGER NOT NULL DEFAULT 1,
    time_limit_s REAL,
    threads INTEGER NOT NULL DEFAULT 0,
    hash_mb INTEGER NOT NULL DEFAULT 0,
    completed INTEGER NOT NULL DEFAULT 0,
    elapsed_s REAL NOT NULL DEFAULT 0.0,
    white_accuracy REAL,
    black_accuracy REAL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS positions (
    analysis_id INTEGER NOT NULL REFERENCES analyses(id) ON DELETE CASCADE,
    ply INTEGER NOT NULL,
    fen TEXT NOT NULL,
    target_depth INTEGER NOT NULL,
    multipv INTEGER NOT NULL DEFAULT 1,
    finished INTEGER NOT NULL DEFAULT 1,
    engine_name TEXT NOT NULL DEFAULT '',
    lines_json TEXT NOT NULL,
    move_class TEXT NOT NULL DEFAULT '',
    explanation TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (analysis_id, ply)
);

CREATE TABLE IF NOT EXISTS chesscom_cache (
    url TEXT PRIMARY KEY,
    payload TEXT NOT NULL,
    fetched_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS lichess_cache (
    username TEXT PRIMARY KEY,
    fetched_at INTEGER NOT NULL,
    payload_json TEXT NOT NULL
);
"""


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def game_canonical_hash(game: chess.pgn.Game) -> str:
    """Hash estável baseado na posição inicial (EPD) e sequência UCI de lances."""
    start_epd = game.board().epd()
    ucis = " ".join(m.uci() for m in game.mainline_moves())
    raw = f"{start_epd}|{ucis}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _game_to_pgn(game: chess.pgn.Game) -> str:
    exporter = chess.pgn.StringExporter(headers=True, variations=False, comments=False)
    return game.accept(exporter)


def _pgn_to_game(pgn_text: str) -> Optional[chess.pgn.Game]:
    return chess.pgn.read_game(io.StringIO(pgn_text))


class Storage:
    def __init__(self, db_path: Optional[Path] = None):
        self.db_path = Path(db_path) if db_path is not None else (data_dir() / "foxy.db")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(SCHEMA)

    # ---------- configurações ----------
    def load_settings_dict(self) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = 'app_settings'").fetchone()
            if row is None:
                return None
            try:
                return json.loads(row["value"])
            except ValueError:
                return None

    def save_settings_dict(self, data: Dict[str, Any]) -> None:
        payload = json.dumps(data, ensure_ascii=False)
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO settings(key, value) VALUES('app_settings', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (payload,),
            )

    # ---------- partidas e análises ----------
    def save_game_analysis(
        self,
        game: chess.pgn.Game,
        analysis: GameAnalysis,
        review: Optional[GameReview] = None,
        source: str = "pgn",
        source_id: str = "",
        time_class: str = "",
    ) -> int:
        ghash = game_canonical_hash(game)
        h = game.headers
        opening_txt = ""
        if review and review.opening:
            opening_txt = f"{review.opening.eco} {review.opening.name}"
        elif h.get("Opening"):
            opening_txt = h.get("Opening", "")
        now = _now_iso()
        pgn_text = _game_to_pgn(game)

        with self._connect() as conn:
            row = conn.execute("SELECT id FROM games WHERE game_hash = ?", (ghash,)).fetchone()
            if row is None:
                cur = conn.execute(
                    """INSERT INTO games
                       (game_hash, source, source_id, white, black, white_elo, black_elo,
                        result, date, event, time_class, opening, pgn, created_at, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        ghash, source, source_id,
                        h.get("White", "?"), h.get("Black", "?"),
                        h.get("WhiteElo", ""), h.get("BlackElo", ""),
                        h.get("Result", "*"), h.get("Date", ""),
                        h.get("Event", ""), time_class, opening_txt,
                        pgn_text, now, now,
                    ),
                )
                game_id = int(cur.lastrowid)
            else:
                game_id = int(row["id"])
                conn.execute(
                    """UPDATE games SET opening = COALESCE(NULLIF(?, ''), opening),
                                        updated_at = ?
                       WHERE id = ?""",
                    (opening_txt, now, game_id),
                )

            cur = conn.execute(
                """INSERT INTO analyses
                   (game_id, engine_name, target_depth, multipv, time_limit_s,
                    threads, hash_mb, completed, elapsed_s, white_accuracy, black_accuracy, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    game_id,
                    analysis.engine_name,
                    analysis.target_depth,
                    analysis.multipv,
                    analysis.time_limit_s,
                    analysis.threads,
                    analysis.hash_mb,
                    1 if analysis.completed else 0,
                    round(analysis.elapsed_s, 3),
                    review.white_accuracy if review else None,
                    review.black_accuracy if review else None,
                    now,
                ),
            )
            analysis_id = int(cur.lastrowid)

            rows = []
            for ply, pos in analysis.positions.items():
                lines_json = json.dumps(
                    [
                        {
                            "multipv": ln.multipv,
                            "cp": ln.cp,
                            "mate": ln.mate,
                            "depth": ln.depth,
                            "pv": [m.uci() for m in ln.pv],
                        }
                        for ln in pos.lines
                    ]
                )
                mclass = ""
                expl = ""
                if review is not None and ply >= 1:
                    mr = review.move_at(ply)
                    if mr is not None:
                        mclass = mr.move_class.value
                        expl = mr.explanation
                rows.append(
                    (
                        analysis_id,
                        ply,
                        pos.fen,
                        pos.target_depth,
                        pos.multipv,
                        1 if pos.finished else 0,
                        pos.engine_name,
                        lines_json,
                        mclass,
                        expl,
                    )
                )
            conn.executemany(
                """INSERT INTO positions
                   (analysis_id, ply, fen, target_depth, multipv, finished,
                    engine_name, lines_json, move_class, explanation)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                rows,
            )
            return game_id

    def _load_analysis_by_id(self, conn: sqlite3.Connection, analysis_row: sqlite3.Row) -> GameAnalysis:
        pos_rows = conn.execute(
            "SELECT * FROM positions WHERE analysis_id = ? ORDER BY ply ASC",
            (analysis_row["id"],),
        ).fetchall()
        positions: Dict[int, PositionAnalysis] = {}
        for pr in pos_rows:
            raw_lines = json.loads(pr["lines_json"])
            lines = [
                PVLine(
                    multipv=ln["multipv"],
                    cp=ln["cp"],
                    mate=ln["mate"],
                    depth=ln["depth"],
                    pv=tuple(chess.Move.from_uci(u) for u in ln.get("pv", [])),
                )
                for ln in raw_lines
            ]
            positions[int(pr["ply"])] = PositionAnalysis(
                fen=pr["fen"],
                target_depth=pr["target_depth"],
                multipv=pr["multipv"],
                lines=lines,
                finished=bool(pr["finished"]),
                from_cache=True,
                engine_name=pr["engine_name"],
            )
        return GameAnalysis(
            target_depth=analysis_row["target_depth"],
            multipv=analysis_row["multipv"],
            time_limit_s=analysis_row["time_limit_s"],
            threads=analysis_row["threads"],
            hash_mb=analysis_row["hash_mb"],
            engine_name=analysis_row["engine_name"],
            positions=positions,
            completed=bool(analysis_row["completed"]),
            elapsed_s=analysis_row["elapsed_s"] or 0.0,
        )

    def find_saved_analysis(self, game: chess.pgn.Game) -> Optional[GameAnalysis]:
        """Busca a análise mais recente (preferencialmente completa) de uma partida pelo hash."""
        ghash = game_canonical_hash(game)
        with self._connect() as conn:
            grow = conn.execute("SELECT id FROM games WHERE game_hash = ?", (ghash,)).fetchone()
            if grow is None:
                return None
            arow = conn.execute(
                """SELECT * FROM analyses
                   WHERE game_id = ?
                   ORDER BY completed DESC, target_depth DESC, id DESC
                   LIMIT 1""",
                (grow["id"],),
            ).fetchone()
            if arow is None:
                return None
            return self._load_analysis_by_id(conn, arow)

    def list_history(self, limit: int = 100) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT g.id, g.source, g.white, g.black, g.white_elo, g.black_elo,
                          g.result, g.date, g.opening, g.time_class, g.updated_at,
                          a.engine_name, a.target_depth, a.multipv, a.completed,
                          a.white_accuracy, a.black_accuracy, a.created_at AS analyzed_at
                   FROM games g
                   LEFT JOIN analyses a ON a.id = (
                       SELECT id FROM analyses
                       WHERE game_id = g.id
                       ORDER BY completed DESC, id DESC LIMIT 1
                   )
                   ORDER BY g.updated_at DESC, g.id DESC
                   LIMIT ?""",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def load_game_with_analysis(self, game_id: int) -> Optional[Tuple[chess.pgn.Game, Optional[GameAnalysis]]]:
        with self._connect() as conn:
            grow = conn.execute("SELECT * FROM games WHERE id = ?", (game_id,)).fetchone()
            if grow is None:
                return None
            game = _pgn_to_game(grow["pgn"])
            if game is None:
                return None
            arow = conn.execute(
                """SELECT * FROM analyses
                   WHERE game_id = ?
                   ORDER BY completed DESC, target_depth DESC, id DESC
                   LIMIT 1""",
                (game_id,),
            ).fetchone()
            an = self._load_analysis_by_id(conn, arow) if arow is not None else None
            return game, an

    def delete_game(self, game_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM games WHERE id = ?", (game_id,))

    # ---------- cache Chess.com ----------
    def get_cache(self, url: str, max_age_s: float) -> Optional[str]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload, fetched_at FROM chesscom_cache WHERE url = ?", (url,)
            ).fetchone()
            if row is None:
                return None
            if (time.time() - float(row["fetched_at"])) > max_age_s:
                return None
            return str(row["payload"])

    def set_cache(self, url: str, payload: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO chesscom_cache(url, payload, fetched_at) VALUES(?, ?, ?) "
                "ON CONFLICT(url) DO UPDATE SET payload = excluded.payload, fetched_at = excluded.fetched_at",
                (url, payload, time.time()),
            )

    # ---------- cache Lichess ----------
    def load_lichess_cache(self, username: str, max_age_s: float = 600.0) -> Optional[str]:
        key = username.strip().lower()
        if not key:
            return None
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload_json, fetched_at FROM lichess_cache WHERE username = ?",
                (key,),
            ).fetchone()
            if row is None:
                return None
            if (time.time() - int(row["fetched_at"])) > max_age_s:
                return None
            return str(row["payload_json"])

    def save_lichess_cache(self, username: str, payload_json: str) -> None:
        key = username.strip().lower()
        if not key:
            return
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO lichess_cache(username, fetched_at, payload_json) VALUES(?, ?, ?) "
                "ON CONFLICT(username) DO UPDATE SET fetched_at = excluded.fetched_at, "
                "payload_json = excluded.payload_json",
                (key, int(time.time()), payload_json),
            )

    # ---------- consultas agregadas (stats / mistake trainer) ----------
    def list_all_analyzed_games(self, limit: int = 500) -> List[Dict[str, Any]]:
        """Return games that have saved analyses along with their latest analysis positions."""
        with self._connect() as conn:
            game_rows = conn.execute(
                """SELECT g.id AS game_id, g.source, g.source_id, g.white, g.black,
                          g.white_elo, g.black_elo, g.result, g.date, g.event,
                          g.time_class, g.opening, g.pgn, g.updated_at,
                          a.id AS analysis_id, a.engine_name, a.target_depth, a.multipv,
                          a.completed, a.white_accuracy, a.black_accuracy,
                          a.created_at AS analyzed_at
                   FROM games g
                   INNER JOIN analyses a ON a.id = (
                       SELECT id FROM analyses
                       WHERE game_id = g.id
                       ORDER BY completed DESC, target_depth DESC, id DESC
                       LIMIT 1
                   )
                   ORDER BY g.updated_at DESC, g.id DESC
                   LIMIT ?""",
                (limit,),
            ).fetchall()

            results: List[Dict[str, Any]] = []
            for row in game_rows:
                item = dict(row)
                pos_rows = conn.execute(
                    """SELECT ply, fen, lines_json, move_class, explanation
                       FROM positions
                       WHERE analysis_id = ?
                       ORDER BY ply ASC""",
                    (row["analysis_id"],),
                ).fetchall()
                positions: List[Dict[str, Any]] = []
                for pr in pos_rows:
                    try:
                        lines = json.loads(pr["lines_json"])
                    except ValueError:
                        lines = []
                    positions.append(
                        {
                            "ply": int(pr["ply"]),
                            "fen": str(pr["fen"]),
                            "lines": lines if isinstance(lines, list) else [],
                            "move_class": str(pr["move_class"] or ""),
                            "explanation": str(pr["explanation"] or ""),
                        }
                    )
                item["positions"] = positions
                results.append(item)
            return results
