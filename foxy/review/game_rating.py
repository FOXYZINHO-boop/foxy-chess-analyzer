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
import struct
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

V1_FEATURE_NAMES: Tuple[str, ...] = (
    "mean_loss",
    "log_mean_loss",
    "difficulty_weighted_loss",
    "mean_difficulty",
    "severe_error_rate",
    "blunder_rate",
    "exact_best_rate",
)

V2_FEATURE_NAMES: Tuple[str, ...] = (
    "mean_loss",
    "log_mean_loss",
    "median_loss",
    "log_median_loss",
    "p25_loss",
    "p75_loss",
    "p90_loss",
    "log_p90_loss",
    "top3_mean_loss",
    "max_loss",
    "inaccuracy_rate",
    "severe_error_rate",
    "blunder_rate",
    "catastrophic_rate",
    "exact_best_rate",
    "near_best_rate",
    "log_diff_weighted_loss",
    "opening_mean_loss",
    "middlegame_mean_loss",
    "endgame_mean_loss",
    "endgame_blunder_rate",
    "has_endgame",
    "endgame_move_share",
    "book_depth_norm",
    "loss_std",
    "loss_iqr",
    "good_move_rate",
    "eval_volatility",
    "log_informative_moves",
    "difficulty_weighted_loss",
    "mean_difficulty",
    "critical_mean_loss",
    "critical_exact_rate",
    "critical_blunder_rate",
    "critical_move_rate",
    "sharp_mean_loss",
    "sharp_move_rate",
    "competitive_mean_loss",
    "competitive_move_share",
    "winning_pos_loss",
    "losing_pos_loss",
)

FEATURE_NAMES: Tuple[str, ...] = V1_FEATURE_NAMES

SUPPORTED_V2_MODEL_TYPES: Tuple[str, ...] = (
    "hybrid_ridge_gbdt",
    "linear_v2",
    "gbdt",
    "forest",
    "mlp",
)

_TC_RANK_MAP: Dict[str, float] = {
    "bullet": 0.0,
    "blitz": 1.0,
    "rapid": 2.0,
    "classical": 3.0,
}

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
    """Features numéricas agregadas por lado com paridade exata de calibração (V1 e V2)."""

    # Original V1 fields + informative_moves preserved in exact 8-field order
    mean_loss: float
    log_mean_loss: float
    difficulty_weighted_loss: float
    mean_difficulty: float
    severe_error_rate: float
    blunder_rate: float
    exact_best_rate: float
    informative_moves: int

    # Extended V2 fields (appended with 0.0 defaults for backwards compatibility)
    median_loss: float = 0.0
    log_median_loss: float = 0.0
    p25_loss: float = 0.0
    p75_loss: float = 0.0
    p90_loss: float = 0.0
    log_p90_loss: float = 0.0
    top3_mean_loss: float = 0.0
    max_loss: float = 0.0
    inaccuracy_rate: float = 0.0
    catastrophic_rate: float = 0.0
    near_best_rate: float = 0.0
    log_diff_weighted_loss: float = 0.0
    opening_mean_loss: float = 0.0
    middlegame_mean_loss: float = 0.0
    endgame_mean_loss: float = 0.0
    endgame_blunder_rate: float = 0.0
    has_endgame: float = 0.0
    endgame_move_share: float = 0.0
    book_depth_norm: float = 0.0
    loss_std: float = 0.0
    loss_iqr: float = 0.0
    good_move_rate: float = 0.0
    eval_volatility: float = 0.0
    log_informative_moves: float = 0.0
    critical_mean_loss: float = 0.0
    critical_exact_rate: float = 0.0
    critical_blunder_rate: float = 0.0
    critical_move_rate: float = 0.0
    sharp_mean_loss: float = 0.0
    sharp_move_rate: float = 0.0
    competitive_mean_loss: float = 0.0
    competitive_move_share: float = 0.0
    winning_pos_loss: float = 0.0
    losing_pos_loss: float = 0.0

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


def _is_strict_int(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, int)


def _get_field(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _to_f32(val: float) -> float:
    try:
        return struct.unpack("<f", struct.pack("<f", float(val)))[0]
    except OverflowError:
        return float(val)


def _percentile(sorted_vals: Sequence[float], q: float) -> float:
    """Pure-Python linear-interpolation percentile matching numpy.percentile."""
    n = len(sorted_vals)
    if n == 0:
        return 0.0
    if n == 1:
        return float(sorted_vals[0])
    pos = max(0.0, min(1.0, float(q))) * (n - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return float(sorted_vals[lo])
    frac = pos - lo
    return float(sorted_vals[lo]) * (1.0 - frac) + float(sorted_vals[hi]) * frac


def _total_non_pawn_material(board: chess.Board) -> int:
    """Deterministic total non-pawn material on board (Q=9, R=5, B=3, N=3)."""
    return (
        9 * (len(board.pieces(chess.QUEEN, chess.WHITE)) + len(board.pieces(chess.QUEEN, chess.BLACK)))
        + 5 * (len(board.pieces(chess.ROOK, chess.WHITE)) + len(board.pieces(chess.ROOK, chess.BLACK)))
        + 3 * (len(board.pieces(chess.BISHOP, chess.WHITE)) + len(board.pieces(chess.BISHOP, chess.BLACK)))
        + 3 * (len(board.pieces(chess.KNIGHT, chess.WHITE)) + len(board.pieces(chess.KNIGHT, chess.BLACK)))
    )


def _classify_phase(ply: int, total_npm: int) -> str:
    if ply <= 20 and total_npm >= 44:
        return "opening"
    if total_npm <= 26:
        return "endgame"
    return "middlegame"


def rating_model_path() -> Path:
    """Caminho de ``assets/rating_model.json`` em dev checkout ou PyInstaller ``_MEIPASS``."""
    root_fn = app_root if app_root is not _ORIG_APP_ROOT else _paths.app_root
    return Path(root_fn()) / "assets" / "rating_model.json"


_V1_STRICT_REQUIRED_KEYS: Tuple[str, ...] = (
    "disclaimer",
    "min_informative_moves",
    "feature_names",
    "scaler",
    "intercept",
    "weights",
    "time_control_offsets",
    "uncertainty",
)

_V2_STRICT_REQUIRED_KEYS: Tuple[str, ...] = (
    "disclaimer",
    "min_informative_moves",
    "feature_names",
    "model_type",
    "uncertainty",
)


def _validate_non_empty_str_list(value: Any, label: str) -> List[str]:
    if (
        not isinstance(value, list)
        or not value
        or not all(isinstance(name, str) and bool(name) for name in value)
    ):
        raise ValueError(f"Rating model has invalid '{label}'")
    return value


def _validate_linear_v2_spec(spec: Any) -> None:
    if not isinstance(spec, dict):
        raise ValueError("Rating model 'linear' must be a dict")
    for req in ("feature_names", "scaler", "intercept", "weights"):
        if req not in spec:
            raise ValueError(f"Rating model 'linear' missing required key '{req}'")

    feature_names = _validate_non_empty_str_list(spec["feature_names"], "linear.feature_names")

    if not _is_finite_number(spec["intercept"]):
        raise ValueError("Rating model has invalid 'linear.intercept'")

    scaler = spec["scaler"]
    if (
        not isinstance(scaler, dict)
        or not isinstance(scaler.get("mean"), dict)
        or not isinstance(scaler.get("std"), dict)
    ):
        raise ValueError("Rating model 'linear.scaler' must contain 'mean' and 'std' dicts")

    weights = spec["weights"]
    if not isinstance(weights, dict):
        raise ValueError("Rating model 'linear.weights' must be a dict")

    means = scaler["mean"]
    stds = scaler["std"]
    for name in feature_names:
        if (
            name not in means
            or name not in stds
            or name not in weights
            or not _is_finite_number(means[name])
            or not _is_finite_number(stds[name])
            or float(stds[name]) <= 0.0
            or not _is_finite_number(weights[name])
        ):
            raise ValueError(
                f"Rating model 'linear' has missing or invalid parameters for feature '{name}'"
            )

    sq_weights = spec.get("sq_weights")
    if sq_weights is not None:
        if not isinstance(sq_weights, dict) or not all(
            isinstance(k, str) and _is_finite_number(v) for k, v in sq_weights.items()
        ):
            raise ValueError("Rating model has invalid 'linear.sq_weights'")

    tc_offsets = spec.get("time_control_offsets")
    if tc_offsets is not None:
        if not isinstance(tc_offsets, dict) or not all(
            isinstance(k, str) and _is_finite_number(v) for k, v in tc_offsets.items()
        ):
            raise ValueError("Rating model has invalid 'linear.time_control_offsets'")

    tc_weights = spec.get("time_control_weights")
    if tc_weights is not None:
        if not isinstance(tc_weights, dict):
            raise ValueError("Rating model has invalid 'linear.time_control_weights'")
        for tc_key, wmap in tc_weights.items():
            if not isinstance(tc_key, str) or not isinstance(wmap, dict):
                raise ValueError("Rating model has invalid 'linear.time_control_weights' entry")
            if not all(isinstance(k, str) and _is_finite_number(v) for k, v in wmap.items()):
                raise ValueError(
                    f"Rating model has invalid weights in 'linear.time_control_weights.{tc_key}'"
                )


def _validate_compact_tree(tree: Any, n_inputs: int, label: str) -> None:
    if not isinstance(tree, dict):
        raise ValueError(f"Rating model '{label}' entry must be a dict")
    for k in ("f", "t", "l", "r", "v"):
        if k not in tree or not isinstance(tree[k], list) or not tree[k]:
            raise ValueError(f"Rating model '{label}' missing or empty '{k}'")

    feats = tree["f"]
    thresh = tree["t"]
    left = tree["l"]
    right = tree["r"]
    val = tree["v"]
    n_nodes = len(feats)
    if not (len(thresh) == len(left) == len(right) == len(val) == n_nodes):
        raise ValueError(f"Rating model '{label}' arrays must have equal length")

    for i in range(n_nodes):
        fi = feats[i]
        li = left[i]
        ri = right[i]
        if not _is_strict_int(fi) or not _is_strict_int(li) or not _is_strict_int(ri):
            raise ValueError(f"Rating model '{label}' node {i} has non-integer indices")
        if not _is_finite_number(thresh[i]) or not _is_finite_number(val[i]):
            raise ValueError(f"Rating model '{label}' node {i} has non-finite threshold/value")
        if fi < 0:
            if fi != -1 or li >= 0 or ri >= 0:
                raise ValueError(f"Rating model '{label}' leaf node {i} is malformed")
        else:
            if fi >= n_inputs:
                raise ValueError(
                    f"Rating model '{label}' node {i} feature index {fi} out of bounds ({n_inputs})"
                )
            if not (0 <= li < n_nodes) or not (0 <= ri < n_nodes) or li == i or ri == i:
                raise ValueError(
                    f"Rating model '{label}' node {i} child indices ({li}, {ri}) out of bounds"
                )

    # Verify acyclicity from root node 0
    state = [0] * n_nodes  # 0=unvisited, 1=visiting, 2=done
    stack: List[Tuple[int, bool]] = [(0, False)]
    while stack:
        nd, expanded = stack.pop()
        if expanded:
            state[nd] = 2
            continue
        if state[nd] == 1:
            raise ValueError(f"Rating model '{label}' contains a cycle")
        if state[nd] == 2:
            continue
        state[nd] = 1
        stack.append((nd, True))
        if feats[nd] >= 0:
            for child in (left[nd], right[nd]):
                if state[child] == 1:
                    raise ValueError(f"Rating model '{label}' contains a cycle")
                if state[child] == 0:
                    stack.append((child, False))


def _validate_gbdt_v2_spec(spec: Any) -> None:
    if not isinstance(spec, dict):
        raise ValueError("Rating model 'gbdt' must be a dict")
    for req in ("input_features", "init_prediction", "learning_rate", "trees"):
        if req not in spec:
            raise ValueError(f"Rating model 'gbdt' missing required key '{req}'")

    input_features = _validate_non_empty_str_list(spec["input_features"], "gbdt.input_features")
    if not _is_finite_number(spec["init_prediction"]):
        raise ValueError("Rating model has invalid 'gbdt.init_prediction'")
    if not _is_finite_number(spec["learning_rate"]):
        raise ValueError("Rating model has invalid 'gbdt.learning_rate'")

    trees = spec["trees"]
    if not isinstance(trees, list) or not trees:
        raise ValueError("Rating model 'gbdt.trees' must be a non-empty list")
    n_inputs = len(input_features)
    for idx, tree in enumerate(trees):
        _validate_compact_tree(tree, n_inputs, f"gbdt.trees[{idx}]")


def _validate_forest_v2_spec(spec: Any) -> None:
    if not isinstance(spec, dict):
        raise ValueError("Rating model 'forest' must be a dict")
    for req in ("input_features", "trees"):
        if req not in spec:
            raise ValueError(f"Rating model 'forest' missing required key '{req}'")

    input_features = _validate_non_empty_str_list(spec["input_features"], "forest.input_features")
    trees = spec["trees"]
    if not isinstance(trees, list) or not trees:
        raise ValueError("Rating model 'forest.trees' must be a non-empty list")
    n_inputs = len(input_features)
    for idx, tree in enumerate(trees):
        _validate_compact_tree(tree, n_inputs, f"forest.trees[{idx}]")


def _validate_mlp_v2_spec(spec: Any) -> None:
    if not isinstance(spec, dict):
        raise ValueError("Rating model 'mlp' must be a dict")
    for req in ("input_features", "scaler", "layers"):
        if req not in spec:
            raise ValueError(f"Rating model 'mlp' missing required key '{req}'")

    input_features = _validate_non_empty_str_list(spec["input_features"], "mlp.input_features")
    n_in = len(input_features)

    act = spec.get("activation", "tanh")
    if not isinstance(act, str) or act not in ("relu", "tanh", "identity"):
        raise ValueError("Rating model has invalid 'mlp.activation'")

    scaler = spec["scaler"]
    if (
        not isinstance(scaler, dict)
        or not isinstance(scaler.get("mean"), list)
        or not isinstance(scaler.get("std"), list)
        or len(scaler["mean"]) != n_in
        or len(scaler["std"]) != n_in
        or not all(_is_finite_number(v) for v in scaler["mean"])
        or not all(_is_finite_number(v) and float(v) > 0.0 for v in scaler["std"])
    ):
        raise ValueError("Rating model has invalid 'mlp.scaler'")

    layers = spec["layers"]
    if not isinstance(layers, list) or not layers:
        raise ValueError("Rating model 'mlp.layers' must be a non-empty list")

    cur_dim = n_in
    for l_idx, layer in enumerate(layers):
        if not isinstance(layer, dict) or "w" not in layer or "b" not in layer:
            raise ValueError(f"Rating model 'mlp.layers[{l_idx}]' missing 'w' or 'b'")
        w_mat = layer["w"]
        b_vec = layer["b"]
        if (
            not isinstance(b_vec, list)
            or not b_vec
            or not all(_is_finite_number(v) for v in b_vec)
        ):
            raise ValueError(f"Rating model 'mlp.layers[{l_idx}].b' is invalid")
        out_dim = len(b_vec)
        if not isinstance(w_mat, list) or len(w_mat) != cur_dim:
            raise ValueError(f"Rating model 'mlp.layers[{l_idx}].w' row count mismatch")
        for row in w_mat:
            if (
                not isinstance(row, list)
                or len(row) != out_dim
                or not all(_is_finite_number(v) for v in row)
            ):
                raise ValueError(f"Rating model 'mlp.layers[{l_idx}].w' row is invalid")
        cur_dim = out_dim


def _validate_common_tail(raw: Dict[str, Any]) -> None:
    if "min_informative_moves" in raw:
        min_moves = raw["min_informative_moves"]
        if not _is_finite_number(min_moves) or int(min_moves) < 1:
            raise ValueError("Rating model has invalid 'min_informative_moves'")

    unc = raw.get("uncertainty")
    if not isinstance(unc, dict):
        raise ValueError("Rating model 'uncertainty' must be a dict")

    for unc_key in (
        "target_coverage",
        "n_ref",
        "quantile_factor",
        "global_scale",
        "min_half_width",
        "max_half_width",
    ):
        if unc_key in unc and not _is_finite_number(unc[unc_key]):
            raise ValueError(f"Rating model has invalid 'uncertainty.{unc_key}'")

    tc_scales = unc.get("time_control_scales")
    if tc_scales is not None:
        if not isinstance(tc_scales, dict) or not all(
            isinstance(k, str) and _is_finite_number(v) for k, v in tc_scales.items()
        ):
            raise ValueError("Rating model has invalid 'uncertainty.time_control_scales'")

    bounds = raw.get("rating_bounds")
    if bounds is not None:
        if not isinstance(bounds, dict):
            raise ValueError("Rating model has invalid 'rating_bounds'")
        for bkey in ("min", "max"):
            if bkey in bounds and not _is_finite_number(bounds[bkey]):
                raise ValueError(f"Rating model has invalid 'rating_bounds.{bkey}'")


def _validate_rating_model_or_raise(
    raw: Any,
    *,
    strict_metadata: bool = False,
) -> Dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("Expected JSON object in rating model.")

    raw_sv = raw.get("schema_version", 1)
    if not _is_strict_int(raw_sv) or raw_sv not in (1, 2):
        raise ValueError(f"Unsupported rating model schema_version: {raw_sv!r}")

    if raw_sv == 1:
        req_keys: Sequence[str] = (
            _V1_STRICT_REQUIRED_KEYS
            if strict_metadata
            else ("scaler", "intercept", "weights", "uncertainty")
        )
        missing = [k for k in req_keys if k not in raw]
        if missing:
            raise ValueError(f"Rating model missing required keys: {', '.join(missing)}")

        if not _is_finite_number(raw["intercept"]):
            raise ValueError("Rating model has invalid 'intercept'")

        raw_features = raw.get("feature_names")
        if raw_features is not None:
            feature_names: Sequence[str] = _validate_non_empty_str_list(
                raw_features, "feature_names"
            )
        else:
            feature_names = V1_FEATURE_NAMES

        scaler = raw["scaler"]
        if (
            not isinstance(scaler, dict)
            or not isinstance(scaler.get("mean"), dict)
            or not isinstance(scaler.get("std"), dict)
        ):
            raise ValueError("Rating model 'scaler' must contain 'mean' and 'std'.")

        weights = raw["weights"]
        if not isinstance(weights, dict):
            raise ValueError("Rating model 'weights' must be a dict")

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
                raise ValueError(
                    f"Rating model missing or non-numeric parameters for feature '{name}'"
                )

        tc_offsets = raw.get("time_control_offsets")
        if tc_offsets is not None:
            if not isinstance(tc_offsets, dict) or not all(
                isinstance(k, str) and _is_finite_number(v) for k, v in tc_offsets.items()
            ):
                raise ValueError("Rating model has invalid 'time_control_offsets'")

        _validate_common_tail(raw)
        return raw

    # schema_version == 2
    req_keys = (
        _V2_STRICT_REQUIRED_KEYS
        if strict_metadata
        else ("feature_names", "model_type", "uncertainty")
    )
    missing = [k for k in req_keys if k not in raw]
    if missing:
        raise ValueError(f"Rating model missing required keys: {', '.join(missing)}")

    _validate_non_empty_str_list(raw["feature_names"], "feature_names")

    mtype = raw["model_type"]
    if not isinstance(mtype, str) or mtype not in SUPPORTED_V2_MODEL_TYPES:
        raise ValueError(f"Unsupported V2 model_type: {mtype!r}")

    if mtype == "linear_v2":
        _validate_linear_v2_spec(raw.get("linear"))
    elif mtype == "gbdt":
        _validate_gbdt_v2_spec(raw.get("gbdt"))
    elif mtype == "forest":
        _validate_forest_v2_spec(raw.get("forest"))
    elif mtype == "mlp":
        _validate_mlp_v2_spec(raw.get("mlp"))
    elif mtype == "hybrid_ridge_gbdt":
        if "w_linear" not in raw or not _is_finite_number(raw["w_linear"]):
            raise ValueError("Rating model has invalid or missing 'w_linear'")
        if "w_gbdt" not in raw or not _is_finite_number(raw["w_gbdt"]):
            raise ValueError("Rating model has invalid or missing 'w_gbdt'")
        _validate_linear_v2_spec(raw.get("linear"))
        _validate_gbdt_v2_spec(raw.get("gbdt"))

    _validate_common_tail(raw)
    return raw


def _validate_rating_model(raw: Any, source: Path) -> Optional[Dict[str, Any]]:
    try:
        return _validate_rating_model_or_raise(raw, strict_metadata=False)
    except ValueError as exc:
        logger.warning("Invalid Foxy rating model (%s): %s", source, exc)
        return None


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

    # Each tuple: (wp_loss, gap, difficulty_weight, wp_before, phase)
    per_side: Dict[chess.Color, List[Tuple[float, float, float, float, str]]] = {
        chess.WHITE: [],
        chess.BLACK: [],
    }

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
        total_npm = _total_non_pawn_material(board_before)
        phase = _classify_phase(ply, total_npm)
        per_side[mover].append((wp_loss, gap, weight, wp_before, phase))

    out: Dict[chess.Color, Optional[PlayerGameFeatures]] = {}
    min_n = max(1, int(min_informative_moves))
    book_depth_norm = min(last_book_ply, 24) / 24.0

    for color in (chess.WHITE, chess.BLACK):
        rows = per_side[color]
        n = len(rows)
        if n < min_n:
            out[color] = None
            continue
        losses = [r[0] for r in rows]
        gaps = [r[1] for r in rows]
        weights = [r[2] for r in rows]
        wp_befores = [r[3] for r in rows]
        phases = [r[4] for r in rows]

        sorted_losses = sorted(losses)
        mean_loss = sum(losses) / n
        log_mean_loss = math.log1p(mean_loss * 100.0)
        median_loss = _percentile(sorted_losses, 0.50)
        log_median_loss = math.log1p(median_loss * 100.0)
        p25_loss = _percentile(sorted_losses, 0.25)
        p75_loss = _percentile(sorted_losses, 0.75)
        p90_loss = _percentile(sorted_losses, 0.90)
        log_p90_loss = math.log1p(p90_loss * 100.0)
        top_k = sorted_losses[-3:] if n >= 3 else sorted_losses
        top3_mean_loss = sum(top_k) / len(top_k)
        max_loss = sorted_losses[-1]

        inaccuracy_rate = sum(1 for l in losses if l >= 0.05) / n
        severe_rate = sum(1 for l in losses if l >= 0.10) / n
        blunder_rate = sum(1 for l in losses if l >= 0.20) / n
        catastrophic_rate = sum(1 for l in losses if l >= 0.35) / n
        exact_best_rate = sum(1 for l in losses if l <= 0.002) / n
        near_best_rate = sum(1 for l in losses if l <= 0.02) / n

        total_w = sum(weights)
        diff_weighted_loss = (
            sum(w * l for w, l in zip(weights, losses)) / total_w
            if total_w > 0.0
            else mean_loss
        )
        log_diff_weighted_loss = math.log1p(diff_weighted_loss * 100.0)
        mean_diff = sum(gaps) / n

        # Game phase features (fallback to side mean_loss / blunder_rate when phase count < 3)
        op_losses = [l for l, ph in zip(losses, phases) if ph == "opening"]
        mg_losses = [l for l, ph in zip(losses, phases) if ph == "middlegame"]
        eg_losses = [l for l, ph in zip(losses, phases) if ph == "endgame"]

        opening_mean_loss = (sum(op_losses) / len(op_losses)) if len(op_losses) >= 3 else mean_loss
        middlegame_mean_loss = (sum(mg_losses) / len(mg_losses)) if len(mg_losses) >= 3 else mean_loss
        endgame_mean_loss = (sum(eg_losses) / len(eg_losses)) if len(eg_losses) >= 3 else mean_loss
        endgame_blunder_rate = (
            (sum(1 for l in eg_losses if l >= 0.20) / len(eg_losses))
            if len(eg_losses) >= 3
            else blunder_rate
        )
        has_endgame = 1.0 if len(eg_losses) >= 3 else 0.0
        endgame_move_share = len(eg_losses) / n

        # Consistency features
        var_loss = sum((l - mean_loss) ** 2 for l in losses) / n
        loss_std = math.sqrt(max(0.0, var_loss))
        loss_iqr = max(0.0, p75_loss - p25_loss)
        good_move_rate = sum(1 for l in losses if l <= 0.05) / n
        eval_volatility = (
            sum(abs(wp_befores[i] - wp_befores[i - 1]) for i in range(1, n)) / (n - 1)
            if n >= 2
            else 0.0
        )
        log_informative_moves = math.log1p(n)

        # Difficult / critical positions & evaluation regimes (fallback when count < 2)
        crit_losses = [l for l, g in zip(losses, gaps) if g >= 0.05]
        sharp_losses = [l for l, g in zip(losses, gaps) if g >= 0.12]
        comp_losses = [l for l, wb in zip(losses, wp_befores) if 0.20 <= wb <= 0.80]
        win_losses = [l for l, wb in zip(losses, wp_befores) if wb > 0.80]
        lose_losses = [l for l, wb in zip(losses, wp_befores) if wb < 0.20]

        critical_mean_loss = (
            (sum(crit_losses) / len(crit_losses)) if len(crit_losses) >= 2 else mean_loss
        )
        critical_exact_rate = (
            (sum(1 for l in crit_losses if l <= 0.002) / len(crit_losses))
            if len(crit_losses) >= 2
            else exact_best_rate
        )
        critical_blunder_rate = (
            (sum(1 for l in crit_losses if l >= 0.20) / len(crit_losses))
            if len(crit_losses) >= 2
            else blunder_rate
        )
        critical_move_rate = len(crit_losses) / n
        sharp_mean_loss = (
            (sum(sharp_losses) / len(sharp_losses))
            if len(sharp_losses) >= 2
            else critical_mean_loss
        )
        sharp_move_rate = len(sharp_losses) / n
        competitive_mean_loss = (
            (sum(comp_losses) / len(comp_losses)) if len(comp_losses) >= 2 else mean_loss
        )
        competitive_move_share = len(comp_losses) / n
        winning_pos_loss = (
            (sum(win_losses) / len(win_losses)) if len(win_losses) >= 2 else mean_loss
        )
        losing_pos_loss = (
            (sum(lose_losses) / len(lose_losses)) if len(lose_losses) >= 2 else mean_loss
        )

        out[color] = PlayerGameFeatures(
            mean_loss=mean_loss,
            log_mean_loss=log_mean_loss,
            difficulty_weighted_loss=diff_weighted_loss,
            mean_difficulty=mean_diff,
            severe_error_rate=severe_rate,
            blunder_rate=blunder_rate,
            exact_best_rate=exact_best_rate,
            informative_moves=n,
            median_loss=median_loss,
            log_median_loss=log_median_loss,
            p25_loss=p25_loss,
            p75_loss=p75_loss,
            p90_loss=p90_loss,
            log_p90_loss=log_p90_loss,
            top3_mean_loss=top3_mean_loss,
            max_loss=max_loss,
            inaccuracy_rate=inaccuracy_rate,
            catastrophic_rate=catastrophic_rate,
            near_best_rate=near_best_rate,
            log_diff_weighted_loss=log_diff_weighted_loss,
            opening_mean_loss=opening_mean_loss,
            middlegame_mean_loss=middlegame_mean_loss,
            endgame_mean_loss=endgame_mean_loss,
            endgame_blunder_rate=endgame_blunder_rate,
            has_endgame=has_endgame,
            endgame_move_share=endgame_move_share,
            book_depth_norm=book_depth_norm,
            loss_std=loss_std,
            loss_iqr=loss_iqr,
            good_move_rate=good_move_rate,
            eval_volatility=eval_volatility,
            log_informative_moves=log_informative_moves,
            critical_mean_loss=critical_mean_loss,
            critical_exact_rate=critical_exact_rate,
            critical_blunder_rate=critical_blunder_rate,
            critical_move_rate=critical_move_rate,
            sharp_mean_loss=sharp_mean_loss,
            sharp_move_rate=sharp_move_rate,
            competitive_mean_loss=competitive_mean_loss,
            competitive_move_share=competitive_move_share,
            winning_pos_loss=winning_pos_loss,
            losing_pos_loss=losing_pos_loss,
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


def _eval_linear_v2(
    features: PlayerGameFeatures | Mapping[str, Any],
    tc: str,
    spec: Mapping[str, Any],
) -> float:
    means = spec["scaler"]["mean"]
    stds = spec["scaler"]["std"]
    weights = spec["weights"]
    sq_weights = spec.get("sq_weights") or {}
    tc_offsets = spec.get("time_control_offsets") or {}
    tc_weights = (spec.get("time_control_weights") or {}).get(tc) or {}

    pred = float(spec["intercept"]) + float(tc_offsets.get(tc, 0.0))
    for name in spec["feature_names"]:
        val = float(_get_field(features, name, 0.0))
        sd = float(stds[name]) or 1.0
        z = (val - float(means[name])) / sd
        w = weights.get(name)
        if w:
            pred += float(w) * z
        sw = sq_weights.get(name)
        if sw:
            pred += float(sw) * (z * z)
        tw = tc_weights.get(name)
        if tw:
            pred += float(tw) * z
    return pred


def _build_tree_input_vector(
    features: PlayerGameFeatures | Mapping[str, Any],
    tc: str,
    input_names: Sequence[str],
    *,
    cast_f32: bool = True,
) -> List[float]:
    vec: List[float] = []
    for name in input_names:
        if name == "__tc_bullet__":
            v = 1.0 if tc == "bullet" else 0.0
        elif name == "__tc_blitz__":
            v = 1.0 if tc == "blitz" else 0.0
        elif name == "__tc_rapid__":
            v = 1.0 if tc == "rapid" else 0.0
        elif name == "__tc_classical__":
            v = 1.0 if tc == "classical" else 0.0
        elif name == "__tc_rank__":
            v = _TC_RANK_MAP.get(tc, 1.0)
        else:
            v = float(_get_field(features, name, 0.0))
        vec.append(_to_f32(v) if cast_f32 else v)
    return vec


def _eval_compact_tree(tree: Mapping[str, Any], vec: Sequence[float]) -> float:
    feats = tree["f"]
    thresh = tree["t"]
    left = tree["l"]
    right = tree["r"]
    val = tree["v"]
    node = 0
    steps = 0
    max_steps = len(feats)
    while steps < max_steps:
        fi = feats[node]
        if fi < 0:
            return float(val[node])
        if vec[fi] <= thresh[node]:
            node = left[node]
        else:
            node = right[node]
        steps += 1
    raise ValueError("Cycle detected while traversing decision tree.")


def _eval_gbdt_v2(
    features: PlayerGameFeatures | Mapping[str, Any],
    tc: str,
    spec: Mapping[str, Any],
    *,
    cast_f32: bool = True,
) -> float:
    vec = _build_tree_input_vector(features, tc, spec["input_features"], cast_f32=cast_f32)
    lr = float(spec["learning_rate"])
    pred = float(spec["init_prediction"])
    for tree in spec["trees"]:
        pred += lr * _eval_compact_tree(tree, vec)
    return pred


def _eval_forest_v2(
    features: PlayerGameFeatures | Mapping[str, Any],
    tc: str,
    spec: Mapping[str, Any],
    *,
    cast_f32: bool = True,
) -> float:
    vec = _build_tree_input_vector(features, tc, spec["input_features"], cast_f32=cast_f32)
    trees = spec["trees"]
    if not trees:
        return 1500.0
    total = 0.0
    for tree in trees:
        total += _eval_compact_tree(tree, vec)
    return total / len(trees)


def _eval_mlp_v2(
    features: PlayerGameFeatures | Mapping[str, Any],
    tc: str,
    spec: Mapping[str, Any],
) -> float:
    input_names = spec["input_features"]
    means = spec["scaler"]["mean"]
    stds = spec["scaler"]["std"]
    act = str(spec.get("activation", "tanh"))

    raw = _build_tree_input_vector(features, tc, input_names, cast_f32=False)
    h = [(raw[i] - float(means[i])) / (float(stds[i]) or 1.0) for i in range(len(input_names))]

    layers = spec["layers"]
    last_idx = len(layers) - 1
    for l_idx, layer in enumerate(layers):
        w_mat = layer["w"]
        b_vec = layer["b"]
        out_dim = len(b_vec)
        nxt = [float(b_vec[j]) for j in range(out_dim)]
        for i, hi in enumerate(h):
            if hi == 0.0:
                continue
            row = w_mat[i]
            for j in range(out_dim):
                nxt[j] += hi * float(row[j])
        if l_idx < last_idx:
            if act == "relu":
                h = [x if x > 0.0 else 0.0 for x in nxt]
            elif act == "tanh":
                h = [math.tanh(x) for x in nxt]
            else:
                h = nxt
        else:
            h = nxt
    return float(h[0])


def _predict_raw_v1(
    features: PlayerGameFeatures | Mapping[str, Any],
    tc: str,
    model: Mapping[str, Any],
) -> float:
    feature_names = model.get("feature_names") or V1_FEATURE_NAMES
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
    return pred


def _predict_raw_v2(
    features: PlayerGameFeatures | Mapping[str, Any],
    tc: str,
    model: Mapping[str, Any],
    *,
    cast_f32: bool = True,
) -> float:
    mtype = str(model["model_type"])
    if mtype == "linear_v2":
        return _eval_linear_v2(features, tc, model["linear"])
    if mtype == "gbdt":
        return _eval_gbdt_v2(features, tc, model["gbdt"], cast_f32=cast_f32)
    if mtype == "forest":
        return _eval_forest_v2(features, tc, model["forest"], cast_f32=cast_f32)
    if mtype == "mlp":
        return _eval_mlp_v2(features, tc, model["mlp"])
    if mtype == "hybrid_ridge_gbdt":
        p_lin = _eval_linear_v2(features, tc, model["linear"])
        p_gb = _eval_gbdt_v2(features, tc, model["gbdt"], cast_f32=cast_f32)
        return float(model["w_linear"]) * p_lin + float(model["w_gbdt"]) * p_gb
    raise ValueError(f"Unsupported V2 model_type: {mtype!r}")


def _predict_raw_model(
    features: PlayerGameFeatures | Mapping[str, Any],
    tc: str,
    model: Mapping[str, Any],
) -> float:
    schema_version = model.get("schema_version", 1)
    if schema_version == 2:
        return _predict_raw_v2(features, tc, model)
    if schema_version == 1:
        return _predict_raw_v1(features, tc, model)
    raise ValueError(f"Unsupported rating model schema_version: {schema_version!r}")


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

    try:
        pred = _predict_raw_model(features, tc, model)
    except (KeyError, TypeError, ValueError) as exc:
        logger.warning("Failed to evaluate Foxy rating model: %s", exc)
        return None
    if not math.isfinite(pred):
        return None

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
    "SUPPORTED_V2_MODEL_TYPES",
    "V1_FEATURE_NAMES",
    "V2_FEATURE_NAMES",
    "classify_time_control",
    "clear_rating_model_cache",
    "default_rating_model",
    "estimate_from_features",
    "estimate_game_ratings",
    "extract_side_rating_features",
    "load_rating_model",
    "rating_model_path",
]
