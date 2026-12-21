"""Public Lichess API client (read-only, no authentication, SQLite-cached, Qt-free)."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from typing import List, Optional
import requests

from .storage import Storage

USER_AGENT = "FoxyChessAnalyzer/2.0"
API_BASE = "https://lichess.org"

_LICHESS_ID_RE = re.compile(
    r"(?:https?://)?(?:www\.)?lichess\.org/([A-Za-z0-9]{8})(?:[A-Za-z0-9]{4})?(?:[/#?].*)?$"
)
_BARE_ID_RE = re.compile(r"^([A-Za-z0-9]{8})(?:[A-Za-z0-9]{4})?$")

_SPEED_TO_TIME_CLASS = {
    "ultrabullet": "bullet",
    "bullet": "bullet",
    "blitz": "blitz",
    "rapid": "rapid",
    "classical": "classical",
    "correspondence": "correspondence",
}


class LichessError(RuntimeError):
    """Raised when a Lichess API request or response fails."""


@dataclass(frozen=True)
class LichessGame:
    game_id: str
    url: str
    end_time: int            # unix timestamp in seconds
    time_class: str          # "bullet" | "blitz" | "rapid" | "classical" | "correspondence"
    white: str
    black: str
    white_rating: int
    black_rating: int
    result_for_user: str     # "win" | "loss" | "draw"
    opening: str
    pgn: str
    speed: str
    user_color: str = "white"

    @property
    def opponent(self) -> str:
        return self.black if self.user_color == "white" else self.white

    @property
    def opponent_rating(self) -> int:
        return self.black_rating if self.user_color == "white" else self.white_rating

    @property
    def user_rating(self) -> int:
        return self.white_rating if self.user_color == "white" else self.black_rating

    @property
    def date_str(self) -> str:
        return datetime.fromtimestamp(self.end_time).strftime("%Y-%m-%d %H:%M") if self.end_time else ""


def _player_name(player_dict: dict) -> str:
    user = player_dict.get("user") or {}
    name = user.get("name") or user.get("id")
    if name:
        return str(name)
    ai_level = player_dict.get("aiLevel")
    if ai_level is not None:
        return f"Stockfish level {ai_level}"
    return "Anonymous"


def parse_lichess_game(item: dict, username: str) -> Optional[LichessGame]:
    """Parse one NDJSON game object from Lichess into a LichessGame."""
    if not isinstance(item, dict):
        return None
    pgn = str(item.get("pgn") or "").strip()
    if not pgn:
        return None

    game_id = str(item.get("id") or "").strip()
    url = f"{API_BASE}/{game_id}" if game_id else ""

    raw_ts = int(item.get("lastMoveAt") or item.get("createdAt") or 0)
    end_time = raw_ts // 1000 if raw_ts > 10_000_000_000 else raw_ts

    speed = str(item.get("speed") or item.get("perf") or "").strip().lower()
    time_class = _SPEED_TO_TIME_CLASS.get(speed, speed or "blitz")

    players = item.get("players") or {}
    w_obj = players.get("white") or {}
    b_obj = players.get("black") or {}
    white = _player_name(w_obj)
    black = _player_name(b_obj)
    white_rating = int(w_obj.get("rating") or 0)
    black_rating = int(b_obj.get("rating") or 0)

    uname = username.strip().lower()
    is_white = white.lower() == uname
    user_color = "white" if is_white else "black"

    winner = str(item.get("winner") or "").strip().lower()
    if not winner:
        result_for_user = "draw"
    elif winner == user_color:
        result_for_user = "win"
    else:
        result_for_user = "loss"

    opening_obj = item.get("opening") or {}
    eco = str(opening_obj.get("eco") or "").strip()
    op_name = str(opening_obj.get("name") or "").strip()
    opening = f"{eco} {op_name}".strip()

    return LichessGame(
        game_id=game_id,
        url=url,
        end_time=end_time,
        time_class=time_class,
        white=white,
        black=black,
        white_rating=white_rating,
        black_rating=black_rating,
        result_for_user=result_for_user,
        opening=opening,
        pgn=pgn,
        speed=speed,
        user_color=user_color,
    )


def _parse_ndjson(text: str) -> List[dict]:
    items: List[dict] = []
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        try:
            obj = json.loads(s)
        except ValueError:
            continue
        if isinstance(obj, dict):
            items.append(obj)
    return items


def fetch_recent_games(
    username: str,
    max_games: int = 30,
    storage: Optional[Storage] = None,
    force_refresh: bool = False,
    timeout: float = 15.0,
    cache_ttl_s: float = 600.0,
) -> List[LichessGame]:
    """Fetch recent public games for a Lichess user via NDJSON API with SQLite caching."""
    u = username.strip()
    if not u:
        raise LichessError("Please provide a Lichess username.")
    max_games = max(1, min(300, int(max_games)))
    cache_key = u.lower()

    raw_items: Optional[List[dict]] = None
    if storage is not None and not force_refresh and cache_ttl_s > 0:
        cached = storage.load_lichess_cache(cache_key, max_age_s=cache_ttl_s)
        if cached is not None:
            try:
                parsed_cache = json.loads(cached)
                if isinstance(parsed_cache, list):
                    raw_items = parsed_cache
            except ValueError:
                raw_items = None

    if raw_items is None:
        url = (
            f"{API_BASE}/api/games/user/{u}"
            f"?max={max_games}&pgnInJson=true&opening=true&clocks=false&evals=false"
        )
        headers = {
            "User-Agent": USER_AGENT,
            "Accept": "application/x-ndjson",
        }
        try:
            resp = requests.get(url, headers=headers, timeout=timeout)
        except requests.RequestException as e:
            raise LichessError(f"Network error contacting Lichess: {e}") from e

        if resp.status_code == 404:
            raise LichessError(f"Lichess user '{u}' not found.")
        if resp.status_code == 429:
            raise LichessError("Lichess rate limit reached. Please wait a moment and try again.")
        if resp.status_code != 200:
            raise LichessError(f"Lichess returned HTTP {resp.status_code}.")

        raw_items = _parse_ndjson(resp.text)
        if storage is not None:
            storage.save_lichess_cache(cache_key, json.dumps(raw_items, ensure_ascii=False))

    games: List[LichessGame] = []
    for item in raw_items:
        g = parse_lichess_game(item, u)
        if g is not None:
            games.append(g)
    games.sort(key=lambda g: g.end_time, reverse=True)
    return games[:max_games]


def extract_lichess_game_id(url_or_id: str) -> str:
    """Extract the 8-character Lichess game ID from a URL or bare ID."""
    s = (url_or_id or "").strip()
    if not s:
        raise LichessError("Please provide a Lichess game URL or ID.")
    m = _LICHESS_ID_RE.match(s)
    if m:
        return m.group(1)
    m = _BARE_ID_RE.match(s)
    if m:
        return m.group(1)
    raise LichessError(f"Invalid Lichess game URL or ID: '{s}'.")


def fetch_game_by_url_or_id(url_or_id: str, timeout: float = 15.0) -> str:
    """Fetch a single game's PGN from Lichess by URL or 8-char game ID."""
    game_id = extract_lichess_game_id(url_or_id)
    url = f"{API_BASE}/game/export/{game_id}?evals=false&clocks=false"
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/x-chess-pgn",
    }
    try:
        resp = requests.get(url, headers=headers, timeout=timeout)
    except requests.RequestException as e:
        raise LichessError(f"Network error contacting Lichess: {e}") from e

    if resp.status_code == 404:
        raise LichessError(f"Lichess game '{game_id}' not found.")
    if resp.status_code == 429:
        raise LichessError("Lichess rate limit reached. Please wait a moment and try again.")
    if resp.status_code != 200:
        raise LichessError(f"Lichess returned HTTP {resp.status_code}.")

    pgn = resp.text.strip()
    if not pgn:
        raise LichessError(f"Empty PGN returned for Lichess game '{game_id}'.")
    return pgn


def filter_lichess_games(
    games: List[LichessGame],
    time_class: str = "",
    result: str = "",
    opponent_query: str = "",
) -> List[LichessGame]:
    tc = time_class.strip().lower()
    rs = result.strip().lower()
    q = opponent_query.strip().lower()
    out: List[LichessGame] = []
    for g in games:
        if tc and g.time_class != tc:
            continue
        if rs and g.result_for_user != rs:
            continue
        if q and q not in g.opponent.lower():
            continue
        out.append(g)
    return out
