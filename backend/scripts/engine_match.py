"""Play the analysis engine against an earlier version of itself.

Use this before merging any change to ``app/services/analysis_engine.py``: a
change is an improvement only if it scores better in games, not because it
looks right.

    cd backend
    python scripts/engine_match.py                       # working tree vs HEAD
    python scripts/engine_match.py --baseline origin/main --pairs 100 --time 0.5

Each pair plays the same countries and opening twice, once with each engine
as White, so neither side benefits from a lucky draw of countries. Country
pairs, Colombia's El Dorado piece and the random opening moves all come from
``--seed``, so a run can be repeated exactly against a different baseline.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import multiprocessing
import os
import random
import subprocess
import sys
import time
import types
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ENGINE_PATH = "backend/app/services/analysis_engine.py"
sys.path.insert(0, str(BACKEND))

# Importing ``app`` loads the database-backed state module. Matches only need
# the pure game rules, so give them an empty stand-in instead of a database.
_state = types.ModuleType("app.state")
_state.session_manager = _state.user_db = _state.coordination = None
sys.modules.setdefault("app.state", _state)

from app.models.engine import GameEngine  # noqa: E402
from app.models.types import Color, Country, PieceType, Position  # noqa: E402
from app.services import analysis_engine as candidate_engine  # noqa: E402

_ENGINES: dict = {}


def load_baseline(ref: str):
    """Import the analysis engine as it was at git ``ref``, or from a file path."""
    if ref.endswith(".py") and Path(ref).is_file():
        source = Path(ref).read_text()
    else:
        source = subprocess.run(["git", "show", f"{ref}:{ENGINE_PATH}"], cwd=BACKEND,
                                check=True, capture_output=True, text=True).stdout
    name = "app.services._analysis_engine_baseline"
    spec = importlib.util.spec_from_loader(name, loader=None)
    module = importlib.util.module_from_spec(spec)
    module.__package__ = "app.services"
    sys.modules[name] = module
    exec(compile(source, f"{ref}:{ENGINE_PATH}", "exec"), module.__dict__)
    return module


def _init_worker(ref: str) -> None:
    _ENGINES["candidate"] = candidate_engine
    _ENGINES["baseline"] = load_baseline(ref)


def _new_game(white: Country, black: Country, rng: random.Random, opening_plies: int) -> list:
    """Return the opening as (from, to, promotion) moves, after picking El Dorado pieces."""
    engine = GameEngine(white, black, initial_time_seconds=10**7)
    bosses = {}
    for color, rules in ((Color.WHITE, engine.white_rules), (Color.BLACK, engine.black_rules)):
        if hasattr(rules, "set_cartel_boss"):
            choices = [p for p in engine.board.get_all_pieces(color)
                       if p.type not in (PieceType.KING, PieceType.QUEEN)]
            bosses[color.value] = rng.choice(choices).position.to_notation()
    _apply_bosses(engine, bosses)
    opening = []
    for _ in range(opening_plies):
        moves = [m for p in engine.board.get_all_pieces(engine.current_player)
                 for m in engine.get_effective_legal_moves(p)]
        if not moves or engine.game_over:
            break
        move = rng.choice(moves)
        opening.append((move.from_pos.to_notation(), move.to_pos.to_notation(),
                        move.promotion_to.value if move.promotion_to else None))
        engine.turn_start = time.time()
        engine.make_move(move)
    return bosses, opening


def _apply_bosses(engine: GameEngine, bosses: dict) -> None:
    for color, rules in ((Color.WHITE, engine.white_rules), (Color.BLACK, engine.black_rules)):
        if color.value in bosses:
            rules.set_cartel_boss(engine.board.get_piece(Position.from_notation(bosses[color.value])))


def _play(engine: GameEngine, frm: str, to: str, promotion) -> bool:
    piece = engine.board.get_piece(Position.from_notation(frm))
    if piece is None or piece.color != engine.current_player:
        return False
    target = Position.from_notation(to)
    promo = PieceType(promotion) if promotion else None
    move = next((m for m in engine.get_effective_legal_moves(piece)
                 if m.to_pos == target and m.promotion_to == promo), None)
    engine.turn_start = time.time()
    return bool(move and engine.make_move(move))


def play_game(job: dict) -> dict:
    """Play one game; ``job['candidate_color']`` says which side the candidate has."""
    engine = GameEngine(Country(job["white"]), Country(job["black"]), initial_time_seconds=10**7)
    _apply_bosses(engine, job["bosses"])
    for frm, to, promotion in job["opening"]:
        _play(engine, frm, to, promotion)
    sides = {job["candidate_color"]: "candidate",
             ("black" if job["candidate_color"] == "white" else "white"): "baseline"}
    for module in _ENGINES.values():
        module._TT.__init__()
        module._CACHE.clear()
    depths = {"candidate": [], "baseline": []}
    error = None
    while not engine.game_over and len(engine.move_history) < job["max_plies"]:
        name = sides[engine.current_player.value]
        result = _ENGINES[name].analyze_position(engine, max_depth=job["depth"],
                                                 time_limit=job["time"], multipv=1)
        depths[name].append(result["completed_depth"])
        best = result.get("best_move")
        if not best or not _play(engine, best["from"], best["to"], best.get("promotion")):
            error = f"{name} produced no legal move ({best})"
            engine.game_over, engine.termination_reason = True, "engine_error"
            engine.winner = Color.BLACK if engine.current_player == Color.WHITE else Color.WHITE
            break
    if engine.winner is None:
        outcome = 0.5
    else:
        outcome = 1.0 if engine.winner.value == job["candidate_color"] else 0.0
    return {**job, "outcome": outcome, "plies": len(engine.move_history),
            "reason": engine.termination_reason or "move_limit", "error": error,
            "avg_depth": {k: round(sum(v) / len(v), 2) if v else 0 for k, v in depths.items()}}


def make_jobs(args) -> list:
    rng = random.Random(args.seed)
    countries = [Country(c) for c in args.countries.split(",")] if args.countries else list(Country)
    jobs = []
    for pair in range(args.pairs):
        if args.always:
            fixed = Country(args.always)
            other = rng.choice([c for c in countries if c != fixed])
            white, black = (fixed, other) if pair % 2 == 0 else (other, fixed)
        else:
            white, black = rng.sample(countries, 2)
        bosses, opening = _new_game(white, black, rng, args.opening_plies)
        for color in ("white", "black"):
            jobs.append({"pair": pair, "white": white.value, "black": black.value,
                         "bosses": bosses, "opening": opening, "candidate_color": color,
                         "depth": args.depth, "time": args.time, "max_plies": args.max_plies})
    return jobs


def summarize(results: list) -> dict:
    n = len(results)
    wins = sum(r["outcome"] == 1.0 for r in results)
    draws = sum(r["outcome"] == 0.5 for r in results)
    losses = n - wins - draws
    score = (wins + draws / 2) / n

    def elo(s: float) -> float:
        s = min(max(s, 1e-3), 1 - 1e-3)
        return -400 * math.log10(1 / s - 1)

    variance = sum((r["outcome"] - score) ** 2 for r in results) / n
    margin = 1.96 * math.sqrt(variance / n)
    decisive = wins + losses
    los = 0.5 * (1 + math.erf((wins - losses) / math.sqrt(2 * decisive))) if decisive else 0.5
    return {"games": n, "wins": wins, "draws": draws, "losses": losses,
            "score": round(score, 4), "elo": round(elo(score), 1),
            "elo_low": round(elo(score - margin), 1), "elo_high": round(elo(score + margin), 1),
            "likelihood_of_superiority": round(los, 4)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--baseline", default="HEAD",
                        help="git ref, or path to an analysis_engine.py, to play against (default: HEAD)")
    parser.add_argument("--pairs", type=int, default=20,
                        help="game pairs; each pair is two games with colours swapped")
    parser.add_argument("--time", type=float, default=1.0, help="seconds per move")
    parser.add_argument("--depth", type=int, default=10, help="maximum search depth per move")
    parser.add_argument("--max-plies", type=int, default=200,
                        help="games still running after this many plies are drawn")
    parser.add_argument("--opening-plies", type=int, default=2,
                        help="random moves played before the engines take over")
    parser.add_argument("--countries", help="comma-separated countries to draw from (default: all)")
    parser.add_argument("--always", help="country that plays in every game, e.g. NDONGO")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    parser.add_argument("--json", help="write every game and the summary to this file")
    args = parser.parse_args()

    load_baseline(args.baseline)  # fail fast on a bad ref
    jobs = make_jobs(args)
    print(f"Candidate (working tree) vs baseline ({args.baseline}): {len(jobs)} games, "
          f"{args.time}s/move, {args.workers} workers", flush=True)
    results = []
    context = multiprocessing.get_context("spawn")
    with context.Pool(args.workers, initializer=_init_worker, initargs=(args.baseline,)) as pool:
        for result in pool.imap_unordered(play_game, jobs):
            results.append(result)
            mark = {1.0: "win", 0.5: "draw", 0.0: "loss"}[result["outcome"]]
            print(f"  [{len(results):3d}/{len(jobs)}] pair {result['pair']:3d} "
                  f"{result['white']} v {result['black']}, candidate {result['candidate_color']}: "
                  f"{mark} ({result['reason']}, {result['plies']} plies, depth "
                  f"{result['avg_depth']['candidate']} v {result['avg_depth']['baseline']})"
                  + (f" ERROR {result['error']}" if result["error"] else ""), flush=True)
    summary = summarize(results)
    print(f"\nCandidate: +{summary['wins']} ={summary['draws']} -{summary['losses']} "
          f"score {summary['score']:.1%}, Elo {summary['elo']:+.0f} "
          f"(95% interval {summary['elo_low']:+.0f} to {summary['elo_high']:+.0f}), "
          f"likelihood of superiority {summary['likelihood_of_superiority']:.1%}")
    if args.json:
        Path(args.json).write_text(json.dumps({"args": vars(args), "summary": summary,
                                               "games": results}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
