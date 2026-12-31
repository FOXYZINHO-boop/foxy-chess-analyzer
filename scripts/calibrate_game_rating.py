"""CLI entry point for offline Foxy Game Rating calibration (100% Qt-free).

Example:
    python scripts/calibrate_game_rating.py \\
        --pgn data/calibration_games.pgn \\
        --eval-cache data/eval_cache.jsonl \\
        --output assets/rating_model.json \\
        --depth 14 --multipv 3 --workers 4 --threads 2 --hash-mb 64
"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys
import time
from typing import Any, List, Optional, Sequence

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from rating_calibration import (  # noqa: E402
    DEFAULT_L2_GRID,
    DEFAULT_MAX_HALF_WIDTH,
    SUPPORTED_TIME_CONTROLS,
    build_observations,
    compare_with_baseline,
    evaluate_games,
    evaluate_model,
    fetch_public_calibration_pgn,
    fit_rating_model,
    format_baseline_comparison,
    load_rated_games,
    load_rating_model,
    save_rating_model,
    split_by_player,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Offline calibration pipeline for Foxy Game Rating "
            "(pure Python Ridge regression + player-grouped OOF uncertainty)."
        )
    )
    parser.add_argument(
        "--pgn",
        nargs="+",
        type=Path,
        default=None,
        help="One or more rated PGN files to calibrate on.",
    )
    parser.add_argument(
        "--fetch-public",
        type=Path,
        default=None,
        help="Optional output PGN path to fetch a reproducible public rated sample before calibrating.",
    )
    parser.add_argument(
        "--fetch-per-tc",
        type=int,
        default=40,
        help="Games per time control when --fetch-public is used (default: 40).",
    )
    parser.add_argument(
        "--max-per-player",
        type=int,
        default=2,
        help="Max games per player when --fetch-public is used (default: 2).",
    )
    parser.add_argument(
        "--fetch-resume",
        action="store_true",
        help="Resume/append into an existing --fetch-public PGN file instead of overwriting.",
    )
    parser.add_argument(
        "--eval-cache",
        type=Path,
        default=None,
        help="Incremental JSONL Stockfish evaluation cache path.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("assets/rating_model.json"),
        help="Output JSON path for calibrated weights (default: assets/rating_model.json).",
    )
    parser.add_argument("--depth", type=int, default=14, help="Stockfish search depth (default: 14).")
    parser.add_argument("--multipv", type=int, default=3, help="Stockfish MultiPV lines (default: 3).")
    parser.add_argument("--workers", type=int, default=4, help="Parallel Stockfish worker processes (default: 4).")
    parser.add_argument("--threads", type=int, default=2, help="UCI Threads per Stockfish worker (default: 2).")
    parser.add_argument("--hash-mb", type=int, default=64, help="UCI Hash MB per Stockfish worker (default: 64).")
    parser.add_argument(
        "--time-limit",
        type=float,
        default=20.0,
        help="Per-position time limit in seconds, 0 = no limit (default: 20.0).",
    )
    parser.add_argument(
        "--stockfish",
        type=str,
        default="",
        help="Optional explicit path to Stockfish executable.",
    )
    parser.add_argument(
        "--min-moves",
        type=int,
        default=10,
        help="Minimum informative non-book, non-forced moves per side (default: 10).",
    )
    parser.add_argument(
        "--test-fraction",
        type=float,
        default=0.25,
        help="Fraction of observations assigned to player-grouped test split (default: 0.25).",
    )
    parser.add_argument("--seed", type=int, default=42, help="Random seed for split/CV/fetch (default: 42).")
    parser.add_argument("--l2", type=float, default=2.0, help="Ridge L2 regularization strength (default: 2.0).")
    parser.add_argument(
        "--auto-l2",
        action="store_true",
        help=(
            "Select Ridge L2 alpha via player-grouped inner K-fold CV strictly on the "
            "training split (zero test leakage)."
        ),
    )
    parser.add_argument(
        "--l2-grid",
        nargs="+",
        type=float,
        default=None,
        help="Optional candidate L2 alphas for --auto-l2 (defaults to built-in logarithmic grid).",
    )
    parser.add_argument(
        "--coverage",
        type=float,
        default=0.80,
        help="Target uncertainty interval empirical coverage (default: 0.80).",
    )
    parser.add_argument(
        "--max-half-width",
        type=int,
        default=DEFAULT_MAX_HALF_WIDTH,
        help=f"Upper cap on uncertainty interval half-width in Elo (default: {DEFAULT_MAX_HALF_WIDTH}).",
    )
    parser.add_argument(
        "--baseline",
        type=Path,
        default=None,
        help="Optional baseline rating_model.json path to print a Baseline vs. New comparison table.",
    )
    return parser


def _fmt(val: Optional[float], digits: int = 2, pct: bool = False) -> str:
    if val is None:
        return "n/a"
    if pct:
        return f"{val * 100.0:.1f}%"
    return f"{val:.{digits}f}"


def _print_summary(
    *,
    games_count: int,
    train_obs: Sequence[Any],
    test_obs: Sequence[Any],
    model: dict,
    test_metrics: dict,
    output_path: Path,
    elapsed_s: float,
    baseline_comparison: Optional[dict] = None,
) -> None:
    train_players = {o.player_id for o in train_obs}
    test_players = {o.player_id for o in test_obs}
    train_games = {o.game_id for o in train_obs}
    test_games = {o.game_id for o in test_obs}

    l2_used = model.get("l2_alpha")
    l2_cv = model.get("l2_cv_results")
    l2_desc = f"{l2_used} (inner-CV over {len(l2_cv)} candidates)" if l2_cv else f"{l2_used} (fixed)"

    print("\n=== Foxy Game Rating Calibration Summary ===")
    print(f"Games loaded:      {games_count}")
    print(f"Ridge l2_alpha:    {l2_desc}")
    print(
        f"Train split:       {len(train_obs)} obs | {len(train_players)} unique players | {len(train_games)} games"
    )
    print(
        f"Test split:        {len(test_obs)} obs | {len(test_players)} unique players | {len(test_games)} games"
    )
    print(
        f"Leakage check:     {len(train_players & test_players)} shared players, "
        f"{len(train_games & test_games)} shared games"
    )
    print("")
    header = (
        f"{'Slice':<12} {'N':>5} {'Players':>8} {'MAE':>7} {'RMSE':>7} "
        f"{'Bias':>7} {'R2':>7} {'r':>7} {'Cov':>7} {'HalfW':>7}"
    )
    print(header)
    print("-" * len(header))

    rows = [("overall", test_metrics["overall"])] + [
        (tc, test_metrics["by_time_control"][tc]) for tc in SUPPORTED_TIME_CONTROLS
    ]
    for label, m in rows:
        print(
            f"{label:<12} "
            f"{m['count']:>5d} "
            f"{m['unique_players']:>8d} "
            f"{_fmt(m['mae'], 1):>7} "
            f"{_fmt(m['rmse'], 1):>7} "
            f"{_fmt(m['bias'], 1):>7} "
            f"{_fmt(m['r2'], 3):>7} "
            f"{_fmt(m['pearson_r'], 3):>7} "
            f"{_fmt(m['coverage'], pct=True):>7} "
            f"{_fmt(m['mean_half_width'], 1):>7}"
        )

    if baseline_comparison is not None:
        print(format_baseline_comparison(baseline_comparison))

    print(f"\nSaved calibrated model to: {output_path} ({elapsed_s:.1f}s)")


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if not args.pgn and not args.fetch_public:
        parser.error("Provide at least one --pgn file or --fetch-public <out.pgn>.")

    t0 = time.monotonic()
    pgn_paths: List[Path] = list(args.pgn or [])

    if args.fetch_public is not None:
        print(f"Fetching public rated games ({args.fetch_per_tc}/TC) -> {args.fetch_public} ...")
        fetch_info = fetch_public_calibration_pgn(
            args.fetch_public,
            target_per_tc=args.fetch_per_tc,
            max_per_player=args.max_per_player,
            seed=args.seed,
            resume=args.fetch_resume,
        )
        print(
            f"Fetched {fetch_info['total_games']} games "
            f"({fetch_info['unique_players']} players, resumed={fetch_info.get('resumed_games', 0)}): "
            f"by_tc={fetch_info['by_time_control']} by_band={fetch_info.get('by_elo_band')}"
        )
        if args.fetch_public not in pgn_paths:
            pgn_paths.append(args.fetch_public)

    games = load_rated_games(pgn_paths)
    if not games:
        print("Error: No valid rated standard-chess games found in provided PGN(s).", file=sys.stderr)
        return 1

    tc_counts = {tc: sum(1 for g in games if g.time_control == tc) for tc in SUPPORTED_TIME_CONTROLS}
    print(f"Loaded {len(games)} rated games: {tc_counts}")

    last_log = [0.0]

    def _on_progress(done: int, total: int, msg: str) -> None:
        now = time.monotonic()
        if done == total or done == 1 or done % 10 == 0 or (now - last_log[0]) >= 10.0:
            elapsed = now - t0
            print(f"  [eval {done}/{total} | {elapsed:.1f}s] {msg}", flush=True)
            last_log[0] = now

    analyses_by_game, engine_name = evaluate_games(
        games,
        depth=args.depth,
        multipv=args.multipv,
        workers=args.workers,
        threads=args.threads,
        hash_mb=args.hash_mb,
        time_limit=args.time_limit,
        stockfish_path=args.stockfish,
        cache_path=args.eval_cache,
        progress_cb=_on_progress,
    )

    observations = build_observations(
        games,
        analyses_by_game,
        min_informative_moves=args.min_moves,
    )
    if len(observations) < 4:
        print(
            f"Error: Only {len(observations)} player-side observations passed "
            f"min_informative_moves={args.min_moves}. Need more games.",
            file=sys.stderr,
        )
        return 1

    train_obs, test_obs = split_by_player(
        observations,
        test_fraction=args.test_fraction,
        seed=args.seed,
    )
    if not train_obs:
        print("Error: Train split is empty after player-grouped split.", file=sys.stderr)
        return 1

    train_players = {o.player_id for o in train_obs}
    test_players = {o.player_id for o in test_obs}
    train_games = {o.game_id for o in train_obs}
    test_games = {o.game_id for o in test_obs}
    shared_players = len(train_players & test_players)
    shared_games = len(train_games & test_games)
    if shared_players > 0 or shared_games > 0:
        raise RuntimeError(
            f"Split leakage detected: {shared_players} shared players, {shared_games} shared games."
        )

    l2_grid = (
        list(args.l2_grid)
        if args.l2_grid
        else (list(DEFAULT_L2_GRID) if args.auto_l2 else None)
    )

    model = fit_rating_model(
        train_obs,
        l2_alpha=args.l2,
        l2_grid=l2_grid,
        target_coverage=args.coverage,
        min_informative_moves=args.min_moves,
        max_half_width=args.max_half_width,
        seed=args.seed,
    )

    test_metrics = evaluate_model(test_obs, model)
    train_metrics = evaluate_model(train_obs, model)

    baseline_comparison: Optional[dict] = None
    if args.baseline is not None:
        baseline_model = load_rating_model(args.baseline)
        baseline_comparison = compare_with_baseline(
            test_metrics,
            baseline_model,
            target_coverage=args.coverage,
        )

    calib_meta: dict[str, Any] = {
        "engine_name": engine_name,
        "depth": int(args.depth),
        "multipv": int(args.multipv),
        "threads": int(args.threads),
        "hash_mb": int(args.hash_mb),
        "time_limit_s": float(args.time_limit),
        "pgn_files": [p.name for p in pgn_paths],
        "games_loaded": len(games),
        "games_evaluated": len(analyses_by_game),
        "observations_total": len(observations),
        "train_observations": len(train_obs),
        "test_observations": len(test_obs),
        "train_unique_players": len(train_players),
        "test_unique_players": len(test_players),
        "player_leakage_count": shared_players,
        "game_leakage_count": shared_games,
        "test_fraction": float(args.test_fraction),
        "seed": int(args.seed),
        "l2_selection": "cv" if l2_grid is not None else "fixed",
        "l2_alpha_selected": float(model["l2_alpha"]),
        "train_metrics": train_metrics,
        "test_metrics": test_metrics,
    }
    if "l2_cv_results" in model:
        calib_meta["l2_cv_results"] = model["l2_cv_results"]
    if baseline_comparison is not None:
        calib_meta["baseline_comparison"] = baseline_comparison
    model["calibration_metadata"] = calib_meta

    saved = save_rating_model(args.output, model)
    elapsed_s = time.monotonic() - t0
    _print_summary(
        games_count=len(games),
        train_obs=train_obs,
        test_obs=test_obs,
        model=model,
        test_metrics=test_metrics,
        output_path=saved,
        elapsed_s=elapsed_s,
        baseline_comparison=baseline_comparison,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
