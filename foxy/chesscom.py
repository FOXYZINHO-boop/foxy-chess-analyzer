"""Cliente da API pública do Chess.com (somente leitura, sem senha, com cache SQLite)."""
from __future__ import annotations
import json
from dataclasses import dataclass
from datetime import datetime
from typing import List, Optional
import requests
from .storage import Storage

USER_AGENT = "FoxyChessAnalyzer/1.0 (open-source study tool; https://github.com/FOXYZINHO-boop/foxy-chess-analyzer)"
API_BASE = "https://api.chess.com/pub/player"

# Resultados do Chess.com agrupados para o usuário
_WIN_CODES = {"win"}
_DRAW_CODES = {
    "agreed", "repetition", "stalemate", "insufficient",
    "50move", "timevsinsufficient", "draw",
}


class ChessComError(RuntimeError):
    pass


@dataclass(frozen=True)
class ChessComGame:
    url: str
    white: str
    black: str
    white_rating: int
    black_rating: int
    user_color: str          # "white" | "black"
    opponent: str
    opponent_rating: int
    user_rating: int
    result_for_user: str     # "vitoria" | "derrota" | "empate"
    time_class: str          # "bullet" | "blitz" | "rapid" | "daily"
    end_time: int
    date_str: str
    pgn: str

    @property
    def result_label(self) -> str:
        return {"vitoria": "Vitória", "derrota": "Derrota", "empate": "Empate"}.get(
            self.result_for_user, self.result_for_user
        )


def _classify_result(code: str) -> str:
    c = (code or "").lower()
    if c in _WIN_CODES:
        return "vitoria"
    if c in _DRAW_CODES:
        return "empate"
    return "derrota"


def parse_game_item(item: dict, username: str) -> Optional[ChessComGame]:
    pgn = item.get("pgn")
    if not pgn:
        return None
    w = item.get("white") or {}
    b = item.get("black") or {}
    w_name = str(w.get("username", "?"))
    b_name = str(b.get("username", "?"))
    w_elo = int(w.get("rating", 0) or 0)
    b_elo = int(b.get("rating", 0) or 0)

    is_white = w_name.lower() == username.strip().lower()
    if is_white:
        user_color = "white"
        opp, opp_elo, user_elo = b_name, b_elo, w_elo
        res = _classify_result(w.get("result", ""))
    else:
        user_color = "black"
        opp, opp_elo, user_elo = w_name, w_elo, b_elo
        res = _classify_result(b.get("result", ""))

    end_ts = int(item.get("end_time", 0) or 0)
    date_str = datetime.fromtimestamp(end_ts).strftime("%d/%m/%Y %H:%M") if end_ts else ""
    return ChessComGame(
        url=str(item.get("url", "")),
        white=w_name,
        black=b_name,
        white_rating=w_elo,
        black_rating=b_elo,
        user_color=user_color,
        opponent=opp,
        opponent_rating=opp_elo,
        user_rating=user_elo,
        result_for_user=res,
        time_class=str(item.get("time_class", "")).lower(),
        end_time=end_ts,
        date_str=date_str,
        pgn=pgn,
    )


class ChessComClient:
    def __init__(self, storage: Optional[Storage] = None, timeout: float = 15.0):
        self.storage = storage
        self.timeout = timeout
        self._session = requests.Session()
        self._session.headers.update({
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
        })

    def _get_json(self, url: str, cache_ttl_s: float, force_refresh: bool = False) -> dict:
        if self.storage is not None and not force_refresh and cache_ttl_s > 0:
            cached = self.storage.get_cache(url, cache_ttl_s)
            if cached is not None:
                try:
                    return json.loads(cached)
                except ValueError:
                    pass
        try:
            resp = self._session.get(url, timeout=self.timeout)
        except requests.RequestException as e:
            raise ChessComError(f"Erro de rede ao acessar o Chess.com: {e}") from e
        if resp.status_code == 404:
            raise ChessComError("Usuário ou arquivo mensal não encontrado no Chess.com.")
        if resp.status_code == 429:
            raise ChessComError("Limite de requisições do Chess.com atingido. Tente novamente em instantes.")
        if resp.status_code != 200:
            raise ChessComError(f"Chess.com retornou HTTP {resp.status_code}.")
        try:
            data = resp.json()
        except ValueError as e:
            raise ChessComError("Resposta inválida recebida do Chess.com.") from e
        if self.storage is not None:
            self.storage.set_cache(url, resp.text)
        return data

    def list_archives(self, username: str, force_refresh: bool = False) -> List[str]:
        """Retorna URLs dos arquivos mensais em ordem mais recente -> mais antiga."""
        u = username.strip().lower()
        if not u:
            raise ChessComError("Informe um nome de usuário do Chess.com.")
        url = f"{API_BASE}/{u}/games/archives"
        data = self._get_json(url, cache_ttl_s=600.0, force_refresh=force_refresh)
        archives = list(data.get("archives") or [])
        archives.reverse()
        return archives

    def get_month_games(
        self,
        username: str,
        archive_url: str,
        force_refresh: bool = False,
    ) -> List[ChessComGame]:
        """Baixa (ou lê do cache) as partidas de um mês em ordem mais recente -> mais antiga."""
        # Meses anteriores ficam em cache por 30 dias; mês atual por 10 min
        now_ym = datetime.now().strftime("%Y/%m")
        ttl = 600.0 if archive_url.rstrip("/").endswith(now_ym) else 30 * 86400.0
        data = self._get_json(archive_url, cache_ttl_s=ttl, force_refresh=force_refresh)
        out: List[ChessComGame] = []
        for item in data.get("games") or []:
            parsed = parse_game_item(item, username)
            if parsed is not None:
                out.append(parsed)
        out.sort(key=lambda g: g.end_time, reverse=True)
        return out


def filter_games(
    games: List[ChessComGame],
    time_class: str = "",
    result: str = "",
    opponent_query: str = "",
) -> List[ChessComGame]:
    tc = time_class.strip().lower()
    rs = result.strip().lower()
    q = opponent_query.strip().lower()
    res = []
    for g in games:
        if tc and g.time_class != tc:
            continue
        if rs and g.result_for_user != rs:
            continue
        if q and q not in g.opponent.lower():
            continue
        res.append(g)
    return res
