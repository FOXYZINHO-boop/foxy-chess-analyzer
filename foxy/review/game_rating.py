"""Estimativa estatística de Foxy Game Rating em tempo de execução (100% sem Qt).

Nota: Foxy Game Rating é uma estimativa estatística própria do Foxy Chess Analyzer,
calibrada a partir de avaliações do Stockfish e partidas públicas ranqueadas.
Não implementa nem aproxima fórmulas proprietárias de terceiros.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import logging
import math
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import chess

from .. import evalutil
from .. import paths as _paths
from ..engine import PVLine, PositionAnalysis
from ..paths import app_root
from .criteria import ReviewCriteria
from .openings import OpeningBook, default_opening_book

logger = logging.getLogger(__name__)

_ORIG_APP_ROOT = app_root

SUPPORTED_TIME_CONTROLS: Tuple[str, ...] = ("bullet", "blitz", "rapid", "classical")
REFERENCE_TIME_CONTROL: str = "blitz"

FEATURE_NAMES: Tuple[str, ...] = (
    "mean_loss",
    "log_mean_loss",
    "difficulty_weighted_loss",
    "mean_difficulty",
    "severe_error_rate",
    "blunder_rate",
    "exact_best_rate",
)

N_REF: float = 25.0
DEFAULT_CONFIDENCE_LEVEL: float = 0.80
DEFAULT_MIN_HALF_WIDTH: int = 60
DEFAULT_MAX_HALF_WIDTH: int = 450
DEFAULT_MIN_RATING: int = 100
DEFAULT_MAX_RATING: int = 3500

_TC_BASE_INC_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(?:\+\s*(\d+(?:\.\d+)?))?\s*$")
_TC_MOVES_PER_TIME_RE = re.compile(
    r"^\s*(\d+)\s*/\s*(\d+(?:\.\d+)?)(?:\s*\+\s*(\d+(?:\.\d+)?))?(?::.*)?\s*$"
)


@dataclass(frozen=True)
class PlayerGameFeatures:
    """Features numéricas agregadas por lado com paridade exata de calibração."""

    mean_loss: float
    log_mean_loss: float
    difficulty_weighted_loss: float
    mean_difficulty: float
    severe_error_rate: float
    blunder_rate: float
    exact_best_rate: float
    informative_moves: int

    def to_dict(self) -> Dict[str, float | int]:
        return asdict(self)

    def feature_vector(self, names: Sequence[str] = FEATURE_NAMES) -> List[float]:
        return [float(getattr(self, name)) for name in names]


@dataclass(frozen=True)
class GameRatingEstimate:
    """Estimativa de Foxy Game Rating e intervalo de incerteza para um lado."""

    rating: int
    lower: int
    upper: int
    half_width: int
    informative_moves: int
    time_control: str
    time_control_assumed: bool = False
    confidence_level: float = DEFAULT_CONFIDENCE_LEVEL


def _line_win_prob(
    line: Optional[PVLine],
    mover: chess.Color,
    board: Optional[chess.Board] = None,
) -> float:
    if line is None:
        if board is not None and board.is_game_over():
            res = board.result()
            if res == "1/2-1/2":
                return 0.5
            white_won = res == "1-0"
            return 1.0 if (white_won == (mover == chess.WHITE)) else 0.0
        return 0.5
    white_wp = evalutil.bar_fraction(line.cp, line.mate)
    return white_wp if mover == chess.WHITE else (1.0 - white_wp)


def _is_finite_number(value: Any) -> bool:
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(float(value))
    )


def _get_field(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(key, default)
    return getattr(obj, key, default)


def rating_model_path() -> Path:
    """Caminho de ``assets/rating_model.json`` em dev checkout ou PyInstaller ``_MEIPASS``."""
    root_fn = app_root if app_root is not _ORIG_APP_ROOT else _paths.app_root
    return Path(root_fn()) / "assets" / "rating_model.json"


def _validate_rating_model(raw: Any, source: Path) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        logger.warning("Foxy rating model is not a JSON object: %s", source)
        return None

    for key in ("scaler", "intercept", "weights", "uncertainty"):
        if key not in raw:
            logger.warning("Foxy rating model missing required key '%s': %s", key, source)
            return None

    if not _is_finite_number(raw["intercept"]):
        logger.warning("Foxy rating model has invalid 'intercept': %s", source)
        return None

    raw_features = raw.get("feature_names")
    if raw_features is not None:
        if (
            not isinstance(raw_features, list)
            or not raw_features
            or not all(isinstance(name, str) and name for name in raw_features)
        ):
            logger.warning("Foxy rating model has invalid 'feature_names': %s", source)
            return None
        feature_names: Sequence[str] = raw_features
    else:
        feature_names = FEATURE_NAMES

    scaler = raw["scaler"]
    if (
        not isinstance(scaler, dict)
        or not isinstance(scaler.get("mean"), dict)
        or not isinstance(scaler.get("std"), dict)
    ):
        logger.warning("Foxy rating model 'scaler' must have 'mean' and 'std' dicts: %s", source)
        return None

    weights = raw["weights"]
    if not isinstance(weights, dict):
        logger.warning("Foxy rating model 'weights' must be a dict: %s", source)
        return None

    means = scaler["mean"]
    stds = scaler["std"]
    for name in feature_names:
        if (
            name not in means
            or name not in stds
            or name not in weights
            or not _is_finite_number(means[name])
            or not _is_finite_number(stds[name])
            or not _is_finite_number(weights[name])
        ):
            logger.warning(
                "Foxy rating model missing or non-numeric parameters for feature '%s': %s",
                name,
                source,
            )
            return None

    if "min_informative_moves" in raw:
        min_moves = raw["min_informative_moves"]
        if not _is_finite_number(min_moves) or int(min_moves) < 1:
            logger.warning("Foxy rating model has invalid 'min_informative_moves': %s", source)
            return None

    tc_offsets = raw.get("time_control_offsets")
    if tc_offsets is not None:
        if not isinstance(tc_offsets, dict) or not all(
            isinstance(k, str) and _is_finite_number(v) for k, v in tc_offsets.items()
        ):
            logger.warning("Foxy rating model has invalid 'time_control_offsets': %s", source)
            return None

    unc = raw["uncertainty"]
    if not isinstance(unc, dict):
        logger.warning("Foxy rating model 'uncertainty' must be a dict: %s", source)
        return None

    for unc_key in (
        "target_coverage",
        "n_ref",
        "quantile_factor",
        "global_scale",
        "min_half_width",
        "max_half_width",
    ):
        if unc_key in unc and not _is_finite_number(unc[unc_key]):
            logger.warning(
                "Foxy rating model has invalid 'uncertainty.%s': %s", unc_key, source
            )
            return None

    tc_scales = unc.get("time_control_scales")
    if tc_scales is not None:
        if not isinstance(tc_scales, dict) or not all(
            isinstance(k, str) and _is_finite_number(v) for k, v in tc_scales.items()
        ):
            logger.warning("Foxy rating model has invalid 'uncertainty.time_control_scales': %s", source)
            return None

    bounds = raw.get("rating_bounds")
    if bounds is not None:
        if not isinstance(bounds, dict):
            logger.warning("Foxy rating model has invalid 'rating_bounds': %s", source)
            return None
        for bkey in ("min", "max"):
            if bkey in bounds and not _is_finite_number(bounds[bkey]):
                logger.warning("Foxy rating model has invalid 'rating_bounds.%s': %s", bkey, source)
                return None

    return raw


def load_rating_model(path: Optional[Path | str] = None) -> Optional[Dict[str, Any]]:
    """Lê e valida o modelo JSON de Foxy Game Rating (retorna ``None`` em caso de falha)."""
    p = Path(path) if path is not None else rating_model_path()
    if not p.is_file():
        logger.warning("Foxy rating model file not found: %s", p)
        return None
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        logger.warning("Failed to read Foxy rating model %s: %s", p, exc)
        return None
    return _validate_rating_model(raw, p)


_MODEL_CACHE: Dict[Tuple[Path, Optional[Tuple[int, int]]], Optional[Dict[str, Any]]] = {}


def _file_stat_sig(p: Path) -> Optional[Tuple[int, int]]:
    try:
        st = p.stat()
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def default_rating_model() -> Optional[Dict[str, Any]]:
    """Carrega o modelo padrão com cache indexado pelo caminho resolvido."""
    p = rating_model_path()
    try:
        resolved = p.resolve()
    except OSError:
        resolved = p
    cache_key = (resolved, _file_stat_sig(resolved))
    if cache_key not in _MODEL_CACHE:
        _MODEL_CACHE[cache_key] = load_rating_model(resolved)
    return _MODEL_CACHE[cache_key]


def clear_rating_model_cache() -> None:
    """Limpa o cache em memória do modelo padrão de Foxy Game Rating."""
    _MODEL_CACHE.clear()


def classify_time_control(time_control: str, event: str = "") -> Optional[str]:
    """Classifica cabeçalhos PGN TimeControl/Event em bullet/blitz/rapid/classical ou None.

    Usa duração estimada padrão ``base + 40 * inc`` (segundos):
      - ``< 180``   -> ``"bullet"``
      - ``< 600``   -> ``"blitz"``
      - ``< 1800``  -> ``"rapid"``
      - ``>= 1800`` -> ``"classical"``

    Faz fallback para ``event`` quando ``time_control`` é ausente/simbólico.
    Retorna ``None`` para jogos desconhecidos, ilimitados ou correspondência/daily.
    """
    tc_raw = (time_control or "").strip()
    ev_low = (event or "").strip().lower()

    # Explicitly reject correspondence / daily games
    if "correspondence" in ev_low or "daily" in ev_low:
        return None
    if tc_raw.lower() in {"correspondence", "daily"}:
        return None

    # Standard "<base>" or "<base>+<inc>" format (Lichess & Chess.com live)
    m = _TC_BASE_INC_RE.match(tc_raw)
    if m:
        base = float(m.group(1))
        inc = float(m.group(2) or 0.0)
        est = base + 40.0 * inc
        if est > 0.0:
            if est < 180.0:
                return "bullet"
            if est < 600.0:
                return "blitz"
            if est < 1800.0:
                return "rapid"
            return "classical"

    # Ratio format "<moves>/<seconds>[+<inc>][:...]"
    m_ratio = _TC_MOVES_PER_TIME_RE.match(tc_raw)
    if m_ratio:
        moves_n = int(m_ratio.group(1))
        secs = float(m_ratio.group(2))
        if moves_n <= 1 and secs >= 14400.0:
            return None
        if moves_n >= 20 and secs >= 1800.0:
            return "classical"
        return None

    # Fallback to Event header when TimeControl is "-", "?", "", "*", etc.
    if tc_raw in {"", "-", "?", "*"} or not tc_raw:
        if (
            "ultrabullet" in ev_low
            or "ultra bullet" in ev_low
            or "hyperbullet" in ev_low
            or "bullet" in ev_low
        ):
            return "bullet"
        if "blitz" in ev_low:
            return "blitz"
        if "rapid" in ev_low:
            return "rapid"
        if "classical" in ev_low:
            return "classical"

    return None


def extract_side_rating_features(
    boards: Sequence[chess.Board],
    moves: Sequence[chess.Move],
    analyses: Mapping[int, PositionAnalysis],
    *,
    opening_book: Optional[OpeningBook] = None,
    criteria: Optional[ReviewCriteria] = None,
    min_informative_moves: int = 10,
) -> Dict[chess.Color, Optional[PlayerGameFeatures]]:
    """Extrai features por lado com paridade matemática 1:1 com a calibração."""
    if len(boards) < len(moves):
        raise ValueError("boards must have at least len(moves) entries")

    crit = criteria or ReviewCriteria()
    book = opening_book if opening_book is not None else default_opening_book()
    opening = book.identify(list(boards)) if book is not None else None
    last_book_ply = opening.last_book_ply if opening is not None else 0

    per_side: Dict[chess.Color, List[Tuple[float, float, float]]] = {
        chess.WHITE: [],
        chess.BLACK: [],
    }
    # Each tuple: (wp_loss, gap, difficulty_weight)

    for idx, move in enumerate(moves):
        ply = idx + 1
        board_before = boards[idx]
        mover = board_before.turn
        if ply < len(boards):
            after = boards[ply]
        else:
            after = board_before.copy(stack=False)
            after.push(move)

        an_before = analyses.get(idx)
        an_after = analyses.get(ply)
        if an_before is None or (an_before.top is None and not board_before.is_game_over()):
            continue
        if (an_after is None or an_after.top is None) and not after.is_game_over():
            continue

        best_line = an_before.top
        second_line = an_before.lines[1] if len(an_before.lines) >= 2 else None
        after_line = an_after.top if an_after else None

        wp_before = _line_win_prob(best_line, mover, board_before)
        wp_after = _line_win_prob(after_line, mover, after)
        wp_loss_after = max(0.0, wp_before - wp_after)

        best_move = best_line.best if best_line else None
        is_best_move = (best_move == move) or after.is_checkmate()

        # Exact horizon-noise guard from foxy.review.classify._classify_single
        if is_best_move:
            wp_loss = 0.0
            wp_after = max(wp_after, wp_before)
        else:
            wp_loss = wp_loss_after
            for ln in an_before.lines:
                if ln.best == move:
                    wp_pv = _line_win_prob(ln, mover, board_before)
                    wp_loss = min(wp_loss_after, max(0.0, wp_before - wp_pv))
                    wp_after = max(wp_after, wp_pv)
                    break

        # Exact book exclusion from foxy.review.classify._classify_single
        in_book = ply <= last_book_ply
        if in_book and ply <= crit.max_book_ply and wp_loss <= crit.book_max_wp_loss:
            continue

        # Exclude single-legal moves (forced recaptures / only legal king move)
        if board_before.legal_moves.count() <= 1:
            continue

        if second_line is not None and best_line is not None:
            wp_second = _line_win_prob(second_line, mover, board_before)
            gap = max(0.0, wp_before - wp_second)
        else:
            gap = 0.0

        comp = 1.0 - abs(2.0 * wp_before - 1.0)
        weight = 0.5 + comp + 2.0 * gap
        per_side[mover].append((wp_loss, gap, weight))

    out: Dict[chess.Color, Optional[PlayerGameFeatures]] = {}
    min_n = max(1, int(min_informative_moves))
    for color in (chess.WHITE, chess.BLACK):
        rows = per_side[color]
        n = len(rows)
        if n < min_n:
            out[color] = None
            continue
        losses = [r[0] for r in rows]
        gaps = [r[1] for r in rows]
        weights = [r[2] for r in rows]

        mean_loss = sum(losses) / n
        log_mean_loss = math.log1p(mean_loss * 100.0)
        total_w = sum(weights)
        diff_weighted_loss = (
            sum(w * l for w, l in zip(weights, losses)) / total_w
            if total_w > 0.0
            else mean_loss
        )
        mean_diff = sum(gaps) / n
        severe_rate = sum(1 for l in losses if l >= 0.10) / n
        blunder_rate = sum(1 for l in losses if l >= 0.20) / n
        exact_best_rate = sum(1 for l in losses if l <= 0.002) / n

        out[color] = PlayerGameFeatures(
            mean_loss=mean_loss,
            log_mean_loss=log_mean_loss,
            difficulty_weighted_loss=diff_weighted_loss,
            mean_difficulty=mean_diff,
            severe_error_rate=severe_rate,
            blunder_rate=blunder_rate,
            exact_best_rate=exact_best_rate,
            informative_moves=n,
        )

    return out


def _resolve_time_control(
    time_control: Optional[str],
    event: str,
    model: Mapping[str, Any],
) -> Tuple[str, bool]:
    ref = str(model.get("reference_time_control", REFERENCE_TIME_CONTROL))
    supported = set(model.get("supported_time_controls") or SUPPORTED_TIME_CONTROLS)
    if time_control:
        low = str(time_control).strip().lower()
        if low in supported:
            return low, False
    classified = classify_time_control(time_control or "", event or "")
    if classified is not None and classified in supported:
        return classified, False
    return ref, True


def estimate_from_features(
    features: Optional[PlayerGameFeatures | Mapping[str, Any]],
    time_control: str,
    model: Mapping[str, Any],
    *,
    time_control_assumed: bool = False,
) -> Optional[GameRatingEstimate]:
    """Estima Foxy Game Rating e intervalo de incerteza a partir das features de um lado."""
    if features is None or not model:
        return None

    min_moves = int(model.get("min_informative_moves", 10))
    n_inf = int(_get_field(features, "informative_moves", 0))
    if n_inf < min_moves:
        return None

    tc, resolved_assumed = _resolve_time_control(time_control, "", model)
    assumed = bool(time_control_assumed or resolved_assumed)

    feature_names = model.get("feature_names") or FEATURE_NAMES
    scaler = model["scaler"]
    means = scaler["mean"]
    stds = scaler["std"]
    weights = model["weights"]
    tc_offsets = model.get("time_control_offsets") or {}

    pred = float(model["intercept"])
    for name in feature_names:
        val = float(_get_field(features, name, 0.0))
        mu = float(means[name])
        sd = float(stds[name]) or 1.0
        pred += float(weights[name]) * ((val - mu) / sd)
    pred += float(tc_offsets.get(tc, 0.0))

    unc = model["uncertainty"]
    n_ref = float(unc.get("n_ref", N_REF))
    q_factor = float(unc.get("quantile_factor", 1.28155))
    tc_scales = unc.get("time_control_scales") or {}
    scale = float(tc_scales.get(tc, unc.get("global_scale", 150.0)))
    raw_hw = q_factor * scale * math.sqrt(1.0 + n_ref / max(1, n_inf))

    min_hw = int(unc.get("min_half_width", DEFAULT_MIN_HALF_WIDTH))
    max_hw = int(unc.get("max_half_width", DEFAULT_MAX_HALF_WIDTH))
    half_width = int(round(max(min_hw, min(max_hw, raw_hw))))

    bounds = model.get("rating_bounds") or {}
    min_r = int(bounds.get("min", DEFAULT_MIN_RATING))
    max_r = int(bounds.get("max", DEFAULT_MAX_RATING))

    rating = int(round(max(min_r, min(max_r, pred))))
    lower = max(min_r, rating - half_width)
    upper = min(max_r, rating + half_width)
    confidence_level = float(unc.get("target_coverage", DEFAULT_CONFIDENCE_LEVEL))

    return GameRatingEstimate(
        rating=rating,
        lower=lower,
        upper=upper,
        half_width=half_width,
        informative_moves=n_inf,
        time_control=tc,
        time_control_assumed=assumed,
        confidence_level=confidence_level,
    )


def estimate_game_ratings(
    boards: Sequence[chess.Board],
    moves: Sequence[chess.Move],
    analyses: Mapping[int, PositionAnalysis],
    *,
    time_control: str = "",
    event: str = "",
    opening_book: Optional[OpeningBook] = None,
    criteria: Optional[ReviewCriteria] = None,
    model: Optional[Mapping[str, Any]] = None,
) -> Tuple[Optional[GameRatingEstimate], Optional[GameRatingEstimate]]:
    """Estima ``(white_estimate, black_estimate)`` para uma partida analisada."""
    resolved_model = model if model is not None else default_rating_model()
    if resolved_model is None:
        return None, None

    tc, tc_assumed = _resolve_time_control(time_control, event, resolved_model)
    min_moves = int(resolved_model.get("min_informative_moves", 10))
    side_features = extract_side_rating_features(
        boards,
        moves,
        analyses,
        opening_book=opening_book,
        criteria=criteria,
        min_informative_moves=min_moves,
    )

    white_est = estimate_from_features(
        side_features.get(chess.WHITE),
        tc,
        resolved_model,
        time_control_assumed=tc_assumed,
    )
    black_est = estimate_from_features(
        side_features.get(chess.BLACK),
        tc,
        resolved_model,
        time_control_assumed=tc_assumed,
    )
    return white_est, black_est


__all__ = [
    "DEFAULT_CONFIDENCE_LEVEL",
    "DEFAULT_MAX_HALF_WIDTH",
    "DEFAULT_MAX_RATING",
    "DEFAULT_MIN_HALF_WIDTH",
    "DEFAULT_MIN_RATING",
    "FEATURE_NAMES",
    "GameRatingEstimate",
    "N_REF",
    "PlayerGameFeatures",
    "REFERENCE_TIME_CONTROL",
    "SUPPORTED_TIME_CONTROLS",
    "classify_time_control",
    "clear_rating_model_cache",
    "default_rating_model",
    "estimate_from_features",
    "estimate_game_ratings",
    "extract_side_rating_features",
    "load_rating_model",
    "rating_model_path",
]
