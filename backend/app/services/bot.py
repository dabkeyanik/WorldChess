"""
Bot for World Chess variant.

Decision layers (in order):
  1. Deterministic: take the winning move if one exists (no search needed)
  2. Search with the analysis engine (:mod:`analysis_engine`), with depth,
     time and work set by the level (``BOT_LEVELS``); weaker levels pick
     among near-equal moves, and Beginner sometimes plays a random safe move
     or overlooks an instant win
  3. Fallback: random legal move

The older search in this module (``_alpha_beta``) is kept only for
``analyze_position``/``review_game`` callers that still import it. In engine
matches the analysis engine at 1 s per move beat it at its 7 s cap by
+21 =7 -2, so gameplay uses the analysis engine.
"""

import asyncio
import logging
import os
import sys
import threading
import random
import copy
import json
import time as _time
import platform as _platform
from concurrent.futures import ThreadPoolExecutor
from typing import List, Optional, Tuple

from ..models.types import Color, PieceType, Position, Move
from ..models.engine import GameEngine
from .. import telemetry as _telemetry
from . import analysis_engine, opening_book

DEFAULT_DEPTH = 3
_TIME_LIMIT = 7.0          # seconds — hard cap for all difficulties
_QUIESCENCE_DEPTH = 3      # resolve forcing capture sequences past nominal depth

# Phase thresholds (total pieces on board).
# WorldChess starts with up to 32 pieces; some countries replace/remove pieces so
# the real opening count may be slightly lower — thresholds are intentionally loose.
_OPENING_MIN_PIECES  = 26   # ≥ this → opening  (reduce depth: high branching, low tactics)
_ENDGAME_MAX_PIECES  = 12   # ≤ this → endgame  (depth unchanged but search is already fast)
# Two searches are enough for bot play without letting several large search
# trees compete for a small production instance's memory.
_executor = ThreadPoolExecutor(max_workers=2)

PIECE_VALUES: dict[str, int] = {
    "queen":  900,
    "rook":   500,
    "bishop": 330,
    "knight": 320,
    "pawn":   100,
    "king":   10000,
}


# ---------------------------------------------------------------------------
# Deterministic win detection
# ---------------------------------------------------------------------------

def _blast_hits_royal(target_pos: Position, royal_pos: Position, radius: int) -> bool:
    return (
        abs(target_pos.file - royal_pos.file) <= radius and
        abs(target_pos.rank - royal_pos.rank) <= radius
    )


def _find_winning_move(
    engine: GameEngine, bot_color: Color, all_moves: bool = False
):
    """Return a move that captures (or destroys via explosion) the opponent's royal piece.

    With ``all_moves``, return every such move's (from, to) squares instead.
    """
    found: List[Tuple[str, str]] = []
    opponent_rules = engine.black_rules if bot_color == Color.WHITE else engine.white_rules
    royal = opponent_rules.find_royal_piece(engine.board)
    if not royal:
        return found if all_moves else None

    bot_country = (engine.white_country if bot_color == Color.WHITE
                   else engine.black_country).value

    candidates: List[Tuple[str, str, Optional[PieceType]]] = []

    for piece in engine.board.get_all_pieces(bot_color):
        for move in engine.get_effective_legal_moves(piece):
            if move.to_pos == royal.position:
                candidates.append((move.from_pos.to_notation(),
                                   move.to_pos.to_notation(),
                                   move.promotion_to))
                continue

            if not move.is_capture:
                continue

            is_3x3 = (
                (bot_country == "GERMANY" and piece.type == PieceType.KNIGHT) or
                (bot_country in ("SAUDI_ARABIA", "JAPAN") and piece.type == PieceType.BISHOP)
            )
            if is_3x3 and _blast_hits_royal(move.to_pos, royal.position, radius=1):
                candidates.append((move.from_pos.to_notation(),
                                   move.to_pos.to_notation(),
                                   move.promotion_to))
                continue

            if bot_country == "JEFF" and piece.type == PieceType.QUEEN:
                if _blast_hits_royal(move.to_pos, royal.position, radius=2):
                    candidates.append((move.from_pos.to_notation(),
                                       move.to_pos.to_notation(),
                                       move.promotion_to))

    # Verify each candidate actually ends the game — catches Ndongo where capturing
    # the first queen doesn't win (the second queen converts to a king instead).
    for frm, to, promo in candidates:
        sim = _copy_engine_for_search(engine)
        _apply_move_sim(sim, Move(Position.from_notation(frm),
                                  Position.from_notation(to),
                                  promotion_to=promo))
        if sim.game_over and sim.winner == bot_color:
            if not all_moves:
                return (frm, to, promo)
            found.append((frm, to))

    return found if all_moves else None


def _winning_moves(engine: GameEngine, bot_color: Color) -> List[Tuple[str, str]]:
    """Every (from, to) that wins on the spot."""
    return _find_winning_move(engine, bot_color, all_moves=True)


# ---------------------------------------------------------------------------
# Search helpers
# ---------------------------------------------------------------------------

_analysis_jobs: dict[str, threading.Event] = {}
_analysis_jobs_lock = threading.Lock()
_search_metrics = threading.local()


def begin_analysis_job(key: str) -> threading.Event:
    """Cancel an obsolete analysis and register its replacement."""
    event = threading.Event()
    with _analysis_jobs_lock:
        previous = _analysis_jobs.get(key)
        if previous:
            previous.set()
        _analysis_jobs[key] = event
    return event


def finish_analysis_job(key: str, event: threading.Event) -> None:
    with _analysis_jobs_lock:
        if _analysis_jobs.get(key) is event:
            _analysis_jobs.pop(key, None)


def _interactive_analysis_busy() -> bool:
    with _analysis_jobs_lock:
        return bool(_analysis_jobs)


def _metric(name: str, amount: int = 1) -> None:
    metrics = getattr(_search_metrics, "current", None)
    if metrics is not None:
        metrics[name] = metrics.get(name, 0) + amount

def _copy_engine_for_search(engine: GameEngine) -> GameEngine:
    """Copy an engine for search without ever mutating the live game.

    Move history can be large, so search clones deliberately replace it with
    empty lists through deepcopy's memo.  The previous implementation briefly
    assigned empty histories to ``engine`` itself.  A concurrent legal-moves,
    persistence, or SSE request could therefore observe and save a partially
    dismantled live game while the bot was thinking.
    """
    _metric("engine_clones")
    memo = {
        id(engine.move_history): [],
        id(engine.move_log): [],
        id(engine._initial_snapshot): [],
    }
    sim = copy.deepcopy(engine, memo)
    sim.white_time = sim.black_time = 9999.0
    sim.turn_start = _time.time()
    return sim


def _apply_move_sim(engine: GameEngine, move: Move) -> None:
    """Apply a move for search — no logging, no SAN, no clock deduction."""
    piece = engine.board.get_piece(move.from_pos)
    if not piece:
        return

    rules = engine.white_rules if piece.color == Color.WHITE else engine.black_rules
    opp_rules = engine.black_rules if piece.color == Color.WHITE else engine.white_rules

    result = rules.apply_move(move, engine.board)

    engine.board.en_passant_target = None
    moved = engine.board.get_piece(move.to_pos)
    if (moved and moved.type == PieceType.PAWN and
            move.to_pos.file == move.from_pos.file and
            abs(move.to_pos.rank - move.from_pos.rank) == 2):
        ep_rank = (move.from_pos.rank + move.to_pos.rank) // 2
        engine.board.en_passant_target = Position(move.to_pos.file, ep_rank)

    opp_rules.on_opponent_move(move, engine.board, result)
    rules.after_move(engine.board)
    opp_rules.after_move(engine.board)

    opp_color = Color.BLACK if piece.color == Color.WHITE else Color.WHITE
    if opp_rules.find_royal_piece(engine.board) is None:
        engine.game_over = True
        engine.winner = piece.color
    elif rules.find_royal_piece(engine.board) is None:
        engine.game_over = True
        engine.winner = opp_color
    else:
        engine.current_player = opp_color


def _evaluate(engine: GameEngine, bot_color: Color) -> int:
    _metric("evaluations")
    opp_color = Color.BLACK if bot_color == Color.WHITE else Color.WHITE
    score = 0
    # Material remains dominant, but positional terms break the enormous number
    # of equal-material ties that previously made the bot pick the first legal
    # move (often a meaningless edge-pawn move).
    bot_pieces = list(engine.board.get_all_pieces(bot_color))
    opp_pieces = list(engine.board.get_all_pieces(opp_color))
    total_pieces = len(bot_pieces) + len(opp_pieces)

    for piece in bot_pieces:
        score += PIECE_VALUES.get(piece.type.value, 0)
        center = 7 - (abs(piece.position.file - 3.5) + abs(piece.position.rank - 3.5))
        score += int(center * (4 if piece.type in (PieceType.KNIGHT, PieceType.BISHOP) else 1))
    for piece in opp_pieces:
        score -= PIECE_VALUES.get(piece.type.value, 0)
        center = 7 - (abs(piece.position.file - 3.5) + abs(piece.position.rank - 3.5))
        score -= int(center * (4 if piece.type in (PieceType.KNIGHT, PieceType.BISHOP) else 1))

    # Mobility and immediate captures reward development, pressure and variant
    # abilities without hard-coding every country matchup.
    capture_pressure = {bot_color: 0, opp_color: 0}
    for color, sign in ((bot_color, 1), (opp_color, -1)):
        old_player = engine.current_player
        engine.current_player = color
        moves = _sorted_moves(engine)
        engine.current_player = old_player
        score += sign * len(moves) * 2
        for move in moves:
            target = engine.board.get_piece(move.to_pos)
            if target:
                victim = PIECE_VALUES.get(target.type.value, 0)
                attacker = engine.board.get_piece(move.from_pos)
                attacker_value = PIECE_VALUES.get(attacker.type.value, 0) if attacker else 0
                # A real, legal capture threat matters far more than vague
                # mobility. Prefer favorable exchanges and heavily punish a
                # royal that can be taken immediately.
                pressure = victim // 6 + max(0, victim - attacker_value) // 5
                if target.type == PieceType.KING:
                    pressure += 50000
                capture_pressure[color] = max(capture_pressure[color], pressure)
        enemy_rules = engine.black_rules if color == Color.WHITE else engine.white_rules
        enemy_royal = enemy_rules.find_royal_piece(engine.board)
        if enemy_royal:
            distance = min(
                (abs(p.position.file - enemy_royal.position.file) +
                 abs(p.position.rank - enemy_royal.position.rank)
                 for p in engine.board.get_all_pieces(color)),
                default=14,
            )
            score += sign * max(0, 10 - distance) * 3

    score += capture_pressure[bot_color]
    score -= capture_pressure[opp_color]

    # Opening discipline and queen safety. A shallow search otherwise values a
    # pawn raid immediately but cannot see that the queen will run out of safe
    # squares several quiet moves later (the reported ...Qh4/...Qxh2 trap).
    # Apply the same terms to both sides so alpha-beta can compare plans fairly.
    if total_pieces >= _OPENING_MIN_PIECES:
        for color, sign in ((bot_color, 1), (opp_color, -1)):
            home_rank = 0 if color == Color.WHITE else 7
            pieces = bot_pieces if color == bot_color else opp_pieces
            for piece in pieces:
                if piece.type == PieceType.QUEEN:
                    distance_from_home = abs(piece.position.rank - home_rank)
                    # Crossing deep into the opponent camp before pieces are
                    # developed must earn more than a single pawn to be sound.
                    score -= sign * distance_from_home * 34

                    old_player = engine.current_player
                    engine.current_player = color
                    queen_moves = engine.get_effective_legal_moves(piece)
                    engine.current_player = old_player
                    mobility = len(queen_moves)
                    if mobility <= 1:
                        score -= sign * 220
                    elif mobility <= 3:
                        score -= sign * 110

                # Reward moving minor pieces off their original back rank. This
                # makes ordinary development beat repeated queen sorties when
                # no concrete tactic justifies them.
                if piece.type in (PieceType.KNIGHT, PieceType.BISHOP):
                    score += sign * (18 if piece.position.rank != home_rank else -8)
    return score


def _sorted_moves(engine: GameEngine) -> List[Move]:
    """Legal moves for the current player, captures sorted first."""
    _metric("legal_move_generations")
    moves: List[Move] = []
    for piece in engine.board.get_all_pieces(engine.current_player):
        moves.extend(engine.get_effective_legal_moves(piece))

    def _priority(m: Move) -> int:
        target = engine.board.get_piece(m.to_pos)
        attacker = engine.board.get_piece(m.from_pos)
        victim_value = PIECE_VALUES.get(target.type.value, 0) if target else 0
        attacker_value = PIECE_VALUES.get(attacker.type.value, 0) if attacker else 0
        # Most-valuable-victim / least-valuable-attacker ordering improves
        # alpha-beta cutoffs and makes forcing tactics finish within the cap.
        return victim_value * 10 - attacker_value if target else 0

    moves.sort(key=_priority, reverse=True)
    return moves


def _search_key(engine: GameEngine) -> tuple:
    """Deterministic key including board and country-rule state.

    Clocks and move notation are intentionally excluded; everything that can
    alter legal moves or a variant outcome is included.
    """
    pieces = tuple(sorted(
        (piece.color.value, piece.type.value, piece.position.to_notation(),
         bool(piece.has_moved), piece.id or '')
        for color in (Color.WHITE, Color.BLACK)
        for piece in engine.board.get_all_pieces(color)
    ))
    rules = json.dumps({
        "white": engine._rules_persistence(engine.white_rules),
        "black": engine._rules_persistence(engine.black_rules),
    }, sort_keys=True, separators=(',', ':'))
    return (engine.white_country.value, engine.black_country.value,
            engine.current_player.value, pieces,
            engine.board.en_passant_target.to_notation() if engine.board.en_passant_target else None,
            engine.game_over, engine.winner.value if engine.winner else None, rules)


# ---------------------------------------------------------------------------
# Alpha-beta with stop-event support
# ---------------------------------------------------------------------------

class _SearchAborted(Exception):
    pass


class _CombinedStop:
    def __init__(self, external: Optional[threading.Event] = None):
        self.local = threading.Event()
        self.external = external

    def set(self) -> None:
        self.local.set()

    def is_set(self) -> bool:
        return self.local.is_set() or bool(self.external and self.external.is_set())


def _quiescence(
    engine: GameEngine,
    alpha: int,
    beta: int,
    maximizing: bool,
    bot_color: Color,
    stop: threading.Event,
    depth: int = _QUIESCENCE_DEPTH,
) -> int:
    """Continue through captures so the bot cannot stop analysis immediately
    after hanging a queen/rook or winning a poisoned-looking pawn."""
    if stop.is_set():
        raise _SearchAborted()
    if engine.game_over:
        return 0 if engine.winner is None else 100000 if engine.winner == bot_color else -100000

    stand_pat = _evaluate(engine, bot_color)
    if depth <= 0:
        return stand_pat

    captures = [m for m in _sorted_moves(engine) if m.is_capture or m.is_en_passant]
    if not captures:
        return stand_pat

    if maximizing:
        value = stand_pat
        if value >= beta:
            return value
        alpha = max(alpha, value)
        for move in captures:
            sim = _copy_engine_for_search(engine)
            _apply_move_sim(sim, move)
            value = max(value, _quiescence(sim, alpha, beta, False, bot_color, stop, depth - 1))
            alpha = max(alpha, value)
            if alpha >= beta:
                break
        return value

    value = stand_pat
    if value <= alpha:
        return value
    beta = min(beta, value)
    for move in captures:
        sim = _copy_engine_for_search(engine)
        _apply_move_sim(sim, move)
        value = min(value, _quiescence(sim, alpha, beta, True, bot_color, stop, depth - 1))
        beta = min(beta, value)
        if alpha >= beta:
            break
    return value


def _alpha_beta(
    engine: GameEngine,
    depth: int,
    alpha: int,
    beta: int,
    maximizing: bool,
    bot_color: Color,
    stop: threading.Event,
    tt: Optional[dict] = None,
) -> int:
    _metric("nodes")
    if stop.is_set():
        raise _SearchAborted()

    if engine.game_over:
        return 0 if engine.winner is None else 100000 if engine.winner == bot_color else -100000

    if depth == 0:
        return _quiescence(engine, alpha, beta, maximizing, bot_color, stop)

    alpha_original, beta_original = alpha, beta
    key = (_search_key(engine), bot_color.value, maximizing)
    cached = tt.get(key) if tt is not None else None
    tt_move = None
    if cached and cached[0] >= depth:
        _metric("transposition_hits")
        _, cached_score, bound, tt_move = cached
        if bound == 'exact':
            return cached_score
        if bound == 'lower':
            alpha = max(alpha, cached_score)
        elif bound == 'upper':
            beta = min(beta, cached_score)
        if alpha >= beta:
            return cached_score

    moves = _sorted_moves(engine)
    if tt_move:
        moves.sort(key=lambda move: 0 if (move.from_pos.to_notation(), move.to_pos.to_notation()) == tt_move else 1)
    if not moves:
        return _evaluate(engine, bot_color)

    if maximizing:
        value = -999999
        best_move = None
        for move in moves:
            sim = _copy_engine_for_search(engine)
            _apply_move_sim(sim, move)
            candidate = _alpha_beta(sim, depth - 1, alpha, beta, False, bot_color, stop, tt)
            if candidate > value:
                value, best_move = candidate, move
            alpha = max(alpha, value)
            if alpha >= beta:
                break
        if tt is not None:
            bound = 'upper' if value <= alpha_original else 'lower' if value >= beta_original else 'exact'
            tt[key] = (depth, value, bound, (best_move.from_pos.to_notation(), best_move.to_pos.to_notation()) if best_move else None)
        return value
    else:
        value = 999999
        best_move = None
        for move in moves:
            sim = _copy_engine_for_search(engine)
            _apply_move_sim(sim, move)
            candidate = _alpha_beta(sim, depth - 1, alpha, beta, True, bot_color, stop, tt)
            if candidate < value:
                value, best_move = candidate, move
            beta = min(beta, value)
            if alpha >= beta:
                break
        if tt is not None:
            bound = 'upper' if value <= alpha_original else 'lower' if value >= beta_original else 'exact'
            tt[key] = (depth, value, bound, (best_move.from_pos.to_notation(), best_move.to_pos.to_notation()) if best_move else None)
        return value


# ---------------------------------------------------------------------------
# Iterative-deepening root search (runs in a worker thread)
# ---------------------------------------------------------------------------

# Bot levels, weakest first. Every level searches with the analysis engine.
#   depth:    maximum search depth in half-moves
#   seconds:  thinking time per move
#   nodes:    search work per move (None: time only), so a level plays the
#             same on a fast or a busy server
#   lines:    how many of its top moves the bot considers
#   spread:   plays any considered move within this many centipawns of the best
#   any_move: chance of playing a random move that doesn't lose at once
#   miss_win: chance of overlooking a move that wins on the spot
#   shallow:  chance of searching one half-move less on a given move
#   legacy:   the old numeric ``bot_depth`` for this level, kept in sessions
#             so older code reading them still gets a sensible bot
BOT_LEVELS = {
    # Beginner and Easy are for new players: measured over ~100 positions,
    # Beginner gives away a pawn or more on about half its moves (a piece on
    # about a quarter), Easy on about a fifth (a piece on 1 in 16).
    "beginner": {"label": "Beginner", "depth": 1, "seconds": 0.5, "nodes": 800,
                 "lines": 5, "spread": 400, "any_move": 0.35, "miss_win": 0.75, "legacy": 1},
    "easy":     {"label": "Easy", "depth": 2, "seconds": 1.0, "nodes": 3_000,
                 "lines": 4, "spread": 200, "any_move": 0.12, "miss_win": 0.3, "legacy": 2},
    "casual":   {"label": "Casual", "depth": 3, "seconds": 1.5, "nodes": 12_000,
                 "lines": 3, "spread": 45, "shallow": 0.6, "legacy": 3},
    # Medium and up are limited by work (nodes), not time, so they play the
    # same on any machine, and on the Rust core (ENGINE_CORE=all) as in Python;
    # seconds is only a safety cap. Budgets were sized for the Python search on
    # the free Render instance (~15% of a CPU, PyPy worker): Master ~7-8 s.
    # The budgets alone separate these levels too little, so each one below
    # Master sometimes plays a second-best move within `spread` centipawns.
    # Tough and Hard were cut from 9,000 and 14,000 when the search learned to
    # prune near the end of a line, keeping them as strong as before: 240 games
    # each against their old selves scored 50%. Master and Grandmaster kept
    # their budgets and gained about 110 rating points.
    "medium":   {"label": "Medium", "depth": 3, "seconds": 2.5, "nodes": 6_000,
                 "lines": 2, "spread": 30, "legacy": 3},
    "tough":    {"label": "Tough", "depth": analysis_engine.MAX_DEPTH, "seconds": 3.5, "nodes": 7_000,
                 "lines": 2, "spread": 16, "legacy": 4},
    "hard":     {"label": "Hard", "depth": analysis_engine.MAX_DEPTH, "seconds": 5.0, "nodes": 10_000,
                 "lines": 2, "spread": 7, "legacy": 4},
    "master":   {"label": "Master", "depth": analysis_engine.MAX_DEPTH, "seconds": 8.0, "nodes": 45_000, "legacy": 4},
    # Grandmaster needs the Rust core (ENGINE_CORE=all): about 4x Master's
    # search, about 0.1 s of CPU, which is under a second on the free instance's
    # throttled CPU. (600,000 took ~3 s there, and bot searches run one at a
    # time, so every other bot game waited behind it.) On the Python search the
    # 8 s cap stops it first, so it still plays, at about Master's strength.
    "grandmaster": {"label": "Grandmaster", "depth": analysis_engine.MAX_DEPTH, "seconds": 8.0, "nodes": 200_000, "legacy": 4},
}
_LEVEL_DEFAULTS = {"lines": 1, "spread": 0, "any_move": 0.0, "miss_win": 0.0, "shallow": 0.0}
# Sessions created before named levels stored only a number.
_LEGACY_LEVELS = {1: "beginner", 2: "easy", 3: "medium", 4: "hard"}
DEFAULT_LEVEL = "medium"


def level_name(level) -> str:
    """A level name from a name or an old numeric ``bot_depth``."""
    if isinstance(level, str) and level in BOT_LEVELS:
        return level
    if isinstance(level, int):
        return _LEGACY_LEVELS[max(1, min(level, 4))]
    return DEFAULT_LEVEL


def _level(level) -> dict:
    return {**_LEVEL_DEFAULTS, **BOT_LEVELS[level_name(level)]}


def session_level(session) -> str:
    """The bot level of a session, including sessions saved before names."""
    name = getattr(session, "bot_level", None)
    if name in BOT_LEVELS:
        return name
    return level_name(getattr(session, "bot_depth", 3))


def search_seconds(level) -> float:
    return _level(level)["seconds"]


def _legal_move(engine: GameEngine, payload: Optional[dict]) -> Optional[Move]:
    """The engine's own Move object for an analysis ``best_move`` payload."""
    if not payload:
        return None
    piece = engine.board.get_piece(Position.from_notation(payload["from"]))
    if piece is None:
        return None
    target = Position.from_notation(payload["to"])
    promotion = PieceType(payload["promotion"]) if payload.get("promotion") else None
    return next((m for m in engine.get_effective_legal_moves(piece)
                 if m.to_pos == target and m.promotion_to == promotion), None)


def _move_text(move: Move) -> Tuple[str, str]:
    return move.from_pos.to_notation(), move.to_pos.to_notation()


def _safe_random_move(engine: GameEngine, bot_color: Color, rng, avoid=frozenset()) -> Optional[Move]:
    """A random legal move after which the opponent cannot win on the spot."""
    moves = [m for piece in engine.board.get_all_pieces(bot_color)
             for m in engine.get_effective_legal_moves(piece) if _move_text(m) not in avoid]
    rng.shuffle(moves)
    opponent = Color.BLACK if bot_color == Color.WHITE else Color.WHITE
    for move in moves:
        sim = _copy_engine_for_search(engine)
        _apply_move_sim(sim, move)
        if sim.game_over or _find_winning_move(sim, opponent) is None:
            return move
    return moves[0] if moves else None


def _run_search(engine: GameEngine, bot_color: Color, max_depth: int = 3,
                rng: Optional[random.Random] = None, level=None,
                avoid=frozenset(), max_seconds: Optional[float] = None) -> Optional[Move]:
    """Pick a move for ``bot_color`` with the analysis engine.

    ``level`` is a name from ``BOT_LEVELS`` (``max_depth`` is the old numeric
    form). Levels with a spread choose randomly among the top lines that score
    within it of the best, so weaker bots vary their play. ``avoid`` holds
    (from, to) squares the bot must not play: winning moves it overlooks.
    ``max_seconds`` shortens the level's thinking time when the server is busy.
    """
    if engine.current_player != bot_color or engine.game_over:
        return None
    level = _level(level if level is not None else max_depth)
    rng = rng or random
    if level["any_move"] and rng.random() < level["any_move"]:
        move = _safe_random_move(engine, bot_color, rng, avoid)
        if move is not None:
            return move
    lines = min(5, level["lines"] + len(avoid))
    depth = level["depth"]
    if level["shallow"] and depth > 1 and rng.random() < level["shallow"]:
        depth -= 1
    seconds = level["seconds"] if max_seconds is None else min(level["seconds"], max_seconds)
    cpu_started = _time.process_time()
    result = analysis_engine.analyze_position(engine, max_depth=depth,
                                              time_limit=seconds, multipv=lines,
                                              max_nodes=level["nodes"])
    # How much search each level really gets on this machine: compare these
    # across hosts to see whether time-limited levels are cut short.
    _telemetry.event("bot.search", level=level.get("label"), target_depth=depth,
                     depth=result.get("depth"), nodes=result.get("nodes"),
                     seconds_allowed=round(seconds, 2), wall_ms=result.get("elapsed_ms"),
                     cpu_ms=round((_time.process_time() - cpu_started) * 1000),
                     cache_hit=result.get("cache_hit"),
                     python=_platform.python_implementation())
    top = [line for line in result.get("top_lines") or []
           if (line["move"]["from"], line["move"]["to"]) not in avoid][:level["lines"]]
    if not top:
        best = result.get("best_move")
        if avoid and (not best or (best["from"], best["to"]) in avoid):
            return _safe_random_move(engine, bot_color, rng, avoid)
        return _legal_move(engine, best)
    best = top[0]["move"]
    if level["spread"]:
        sign = 1 if bot_color == Color.WHITE else -1
        score = top[0]["score_pawns"] * sign
        close = [line["move"] for line in top
                 if score - line["score_pawns"] * sign <= level["spread"] / 100]
        best = rng.choice(close)
    return _legal_move(engine, best)


def _run_alpha_beta(engine: GameEngine, bot_color: Color, max_depth: int) -> Optional[Move]:
    """
    Legacy search: iterative deepening with this module's evaluator.
    Stops early if the 7-second timer fires.
    Always returns the best move found at the deepest *completed* depth.
    """
    stop = threading.Event()
    timer = threading.Timer(_TIME_LIMIT, stop.set)
    timer.daemon = True
    timer.start()

    best_move: Optional[Move] = None
    tt: dict = {}

    try:
        for depth in range(1, max_depth + 1):
            if stop.is_set():
                break

            # Collect and sort root moves each iteration
            root_moves: List[Move] = []
            for piece in engine.board.get_all_pieces(bot_color):
                root_moves.extend(engine.get_effective_legal_moves(piece))

            def _cap_val(m: Move) -> int:
                t = engine.board.get_piece(m.to_pos)
                return PIECE_VALUES.get(t.type.value, 0) if t else 0

            root_moves.sort(key=_cap_val, reverse=True)

            depth_best: Optional[Move] = None
            depth_best_score = -999999

            try:
                for move in root_moves:
                    if stop.is_set():
                        raise _SearchAborted()

                    sim = _copy_engine_for_search(engine)
                    _apply_move_sim(sim, move)
                    score = _alpha_beta(
                        sim, depth - 1, -999999, 999999, False, bot_color, stop, tt
                    )
                    if score > depth_best_score:
                        depth_best_score = score
                        depth_best = move

                # Completed this depth — commit result
                if depth_best is not None:
                    best_move = depth_best

            except _SearchAborted:
                # Partial depth — keep the previous depth's best move
                break

    finally:
        timer.cancel()
        stop.set()

    return best_move


def analyze_position(engine: GameEngine, max_depth: int = 3,
                     time_limit: float = 4.0,
                     cancel_event: Optional[threading.Event] = None) -> dict:
    """Return a variant-aware evaluation and principal variation.

    Scores are always from White's point of view, which keeps the evaluation
    bar stable as the side to move changes. The PV is produced by repeatedly
    searching the resulting position; this is deliberately bounded so an
    analysis request cannot monopolise a web worker.
    """
    started = _time.monotonic()
    _search_metrics.current = {
        "nodes": 0, "engine_clones": 0, "legal_move_generations": 0,
        "evaluations": 0, "transposition_hits": 0,
    }
    root = _copy_engine_for_search(engine)
    perspective = root.current_player
    deadline = _time.monotonic() + max(0.5, min(time_limit, 8.0))
    pv = []
    root_candidates = []
    tt: dict = {}
    score = _evaluate(root, perspective)
    completed_depth = 0
    fallback_used = False
    all_root_moves_completed = False

    for ply in range(max(1, min(max_depth, 5))):
        remaining = deadline - _time.monotonic()
        if remaining <= 0.05 or root.game_over:
            break
        legal = _sorted_moves(root)
        if not legal:
            break
        # Seed every root move with a legal static fallback before the timed
        # search begins.  Previously a deadline during the first candidate
        # left Studio with a single line even when dozens of moves were legal.
        if ply == 0:
            root_candidates = []
            for candidate_move in legal:
                candidate_sim = _copy_engine_for_search(root)
                _apply_move_sim(candidate_sim, candidate_move)
                candidate_score = _evaluate(candidate_sim, Color.WHITE)
                root_candidates.append((candidate_score, candidate_move))
        stop = _CombinedStop(cancel_event)
        timer = threading.Timer(remaining, stop.set)
        timer.daemon = True
        timer.start()
        # Always keep a legal fallback. Dense variant openings can consume the
        # whole time budget before alpha-beta finishes its first candidate;
        # returning an evaluation with no move made the Studio falsely claim
        # that an ordinary opening position was invalid.
        best = legal[0]
        fallback = _copy_engine_for_search(root)
        _apply_move_sim(fallback, best)
        best_score = _evaluate(fallback, root.current_player)
        searched_roots = 0
        try:
            search_depth = max(1, min(max_depth - ply, 3))
            for move in legal:
                if stop.is_set():
                    raise _SearchAborted()
                sim = _copy_engine_for_search(root)
                _apply_move_sim(sim, move)
                candidate = _alpha_beta(
                    sim, search_depth - 1, -999999, 999999, False,
                    root.current_player, stop, tt,
                )
                searched_roots += 1
                if ply == 0:
                    white_score = candidate if perspective == Color.WHITE else -candidate
                    for index, (_, seeded_move) in enumerate(root_candidates):
                        if (seeded_move.from_pos == move.from_pos and seeded_move.to_pos == move.to_pos
                                and seeded_move.promotion_to == move.promotion_to):
                            root_candidates[index] = (white_score, seeded_move)
                            break
                if candidate > best_score:
                    best_score, best = candidate, move
        except _SearchAborted:
            fallback_used = True
        finally:
            timer.cancel()
            stop.set()
        if best is None:
            break
        pv.append({
            "from": best.from_pos.to_notation(),
            "to": best.to_pos.to_notation(),
            "promotion": best.promotion_to.value if best.promotion_to else None,
        })
        if ply == 0:
            score = best_score if perspective == Color.WHITE else -best_score
            all_root_moves_completed = searched_roots == len(legal)
            completed_depth = search_depth if all_root_moves_completed else 0
        _apply_move_sim(root, best)

    def annotate_line(raw_line: list[dict]) -> list[dict]:
        replay = _copy_engine_for_search(engine)
        annotated = []
        for item in raw_line:
            frm, to = Position.from_notation(item["from"]), Position.from_notation(item["to"])
            piece = replay.board.get_piece(frm)
            if not piece:
                break
            matched = next((move for move in replay.get_effective_legal_moves(piece) if move.to_pos == to), None)
            if not matched:
                break
            annotated.append({**item, "notation": replay._compute_san(matched, piece)})
            _apply_move_sim(replay, matched)
        return annotated

    annotated_pv = annotate_line(pv)
    root_candidates.sort(key=lambda item: item[0], reverse=perspective == Color.WHITE)

    def candidate_line(candidate_move: Move, plies: int = 3) -> list[dict]:
        """Build a short, independently playable continuation for each MultiPV root.

        The old response reused the main PV only for line one and returned a
        single move for every alternative.  A bounded greedy continuation is
        substantially cheaper than five full searches while still respecting
        the variant engine's legal moves, explosions, poison and royal rules.
        """
        branch = _copy_engine_for_search(engine)
        line: list[dict] = []
        first = candidate_move
        for _ in range(plies):
            move = first
            first = None
            if move is None:
                legal = _sorted_moves(branch)
                if not legal or branch.game_over:
                    break
                scored = []
                for reply in legal[:8]:
                    sim = _copy_engine_for_search(branch)
                    _apply_move_sim(sim, reply)
                    scored.append((_evaluate(sim, Color.WHITE), reply))
                move = (max(scored, key=lambda item: item[0]) if branch.current_player == Color.WHITE
                        else min(scored, key=lambda item: item[0]))[1]
            piece = branch.board.get_piece(move.from_pos)
            if not piece:
                break
            line.append({
                "from": move.from_pos.to_notation(),
                "to": move.to_pos.to_notation(),
                "promotion": move.promotion_to.value if move.promotion_to else None,
            })
            _apply_move_sim(branch, move)
        return annotate_line(line)

    def present(value: int) -> float:
        # Terminal values are categorical, not a claim that a royal is worth
        # one thousand pawns. Keep the ordering while avoiding absurd UI loss.
        if abs(value) >= 90000:
            return 99.0 if value > 0 else -99.0
        return round(value / 100.0, 2)

    # Publish the principal line first; the subsequent deeper request fills
    # alternatives without delaying the initial useful answer.
    line_limit = 1 if max_depth <= 1 else 5
    top_lines = [{
        "score_pawns": present(candidate_score),
        "move": {
            "from": candidate_move.from_pos.to_notation(),
            "to": candidate_move.to_pos.to_notation(),
            "promotion": candidate_move.promotion_to.value if candidate_move.promotion_to else None,
        },
        "principal_variation": (annotated_pv if annotated_pv and annotated_pv[0]["from"] == candidate_move.from_pos.to_notation()
                                and annotated_pv[0]["to"] == candidate_move.to_pos.to_notation()
                                else candidate_line(candidate_move)),
    } for candidate_score, candidate_move in root_candidates[:line_limit]]

    metrics = dict(getattr(_search_metrics, "current", {}))
    elapsed_ms = round((_time.monotonic() - started) * 1000)
    published_best = top_lines[0]["move"] if top_lines else (pv[0] if pv else None)
    published_pv = top_lines[0]["principal_variation"] if top_lines else annotated_pv
    return {
        "score": score,
        "score_pawns": present(score),
        "forced_result": ("white" if score >= 90000 else "black" if score <= -90000 else None),
        "best_move": published_best,
        "principal_variation": published_pv,
        "top_lines": top_lines,
        "depth": completed_depth,
        "completed_depth": completed_depth,
        "nodes": metrics.get("nodes", 0),
        "elapsed_ms": elapsed_ms,
        "transposition_hits": metrics.get("transposition_hits", 0),
        "engine_clones": metrics.get("engine_clones", 0),
        "legal_move_generations": metrics.get("legal_move_generations", 0),
        "evaluations": metrics.get("evaluations", 0),
        "all_root_moves_completed": all_root_moves_completed,
        "fallback_used": fallback_used,
        "preliminary": fallback_used or not all_root_moves_completed,
        "side_to_move": engine.current_player.value,
        "engine": "WorldChess Variant Engine",
    }


def position_at_ply(engine: GameEngine, ply: int) -> GameEngine:
    """Rebuild a historical variant position by replaying authoritative moves."""
    if ply < 0 or ply > len(engine.move_history):
        raise ValueError("Move index is outside this game")
    replay = engine.fresh_replay()
    for done, (recorded, _) in enumerate(engine.move_history[:ply], 1):
        legal = next((candidate
                      for piece in replay.board.get_all_pieces(replay.current_player)
                      for candidate in replay.get_effective_legal_moves(piece)
                      if candidate.from_pos == recorded.from_pos and candidate.to_pos == recorded.to_pos), None)
        if legal is None:
            raise ValueError(f"Could not replay move {recorded.from_pos.to_notation()}-{recorded.to_pos.to_notation()}")
        if recorded.promotion_to:
            legal.promotion_to = recorded.promotion_to
        _apply_move_sim(replay, legal)
        replay.apply_cartel_choices(done)
    return replay


def review_game(engine: GameEngine) -> dict:
    """Grade a complete game in one pass using variant-aware move regret.

    The ledger uses a reply-aware two-ply comparison.  This is intentionally
    bounded so a review remains interactive, but unlike the old one-ply pass it
    sees the opponent's best immediate capture, explosion, poison response or
    royal threat before assigning a label.  Selected positions still receive
    the deeper interactive search.
    """
    import math

    replay = engine.fresh_replay()
    # A complete review must always return promptly on a small production
    # worker. After this budget, remaining plies receive the fast static pass
    # and are explicitly marked preliminary instead of hanging at 0/N.
    review_deadline = _time.monotonic() + 7.0

    def expected_white(score: int, terminal=None) -> float:
        if terminal == Color.WHITE:
            return 1.0
        if terminal == Color.BLACK:
            return 0.0
        # Isolated calibration layer: replace with self-play calibration later.
        return .5 + .5 * math.tanh(score / 600.0)

    def public_score(score: int) -> float:
        return round(max(-9900, min(9900, score)) / 100.0, 2)

    initial_score = _evaluate(replay, Color.WHITE)
    analyses = [{
        "score_pawns": public_score(initial_score), "depth": 2,
        "engine": "WorldChess Variant Review", "best_move": None,
        "principal_variation": [], "top_lines": [],
    }]

    for recorded, _ in engine.move_history:
        # Interactive board analysis owns CPU priority. A background review
        # yields between plies whenever the user is inspecting or changing a
        # position, then degrades to its preliminary pass at the review budget.
        while _interactive_analysis_busy() and _time.monotonic() < review_deadline:
            _time.sleep(.02)
        mover = replay.current_player
        legal = _sorted_moves(replay)
        candidates = []

        def reply_aware(move: Move):
            """Return the value after the opponent's strongest immediate reply."""
            sim = _copy_engine_for_search(replay)
            _apply_move_sim(sim, move)
            if sim.game_over:
                raw = (100000 if sim.winner == Color.WHITE else
                       -100000 if sim.winner == Color.BLACK else
                       _evaluate(sim, Color.WHITE))
                return raw, sim.winner, []
            if _time.monotonic() >= review_deadline:
                return _evaluate(sim, Color.WHITE), None, []
            # Move ordering puts forcing captures first. A bounded reply set
            # catches immediate tactical refutations without multiplying every
            # ply by the full variant branching factor.
            replies = _sorted_moves(sim)[:6]
            scored_replies = []
            for reply in replies:
                child = _copy_engine_for_search(sim)
                _apply_move_sim(child, reply)
                raw = (100000 if child.winner == Color.WHITE else
                       -100000 if child.winner == Color.BLACK else
                       _evaluate(child, Color.WHITE))
                scored_replies.append((raw, child.winner if child.game_over else None, reply))
            if not scored_replies:
                return _evaluate(sim, Color.WHITE), None, []
            chosen = (max(scored_replies, key=lambda item: item[0])
                      if sim.current_player == Color.WHITE
                      else min(scored_replies, key=lambda item: item[0]))
            return chosen[0], chosen[1], [chosen[2]]

        for move in legal:
            raw, terminal, replies = reply_aware(move)
            candidates.append((raw, move, terminal, replies))

        actual = next((m for m in legal if m.from_pos == recorded.from_pos
                       and m.to_pos == recorded.to_pos), None)
        if actual is None:
            break
        if recorded.promotion_to:
            actual.promotion_to = recorded.promotion_to

        best_raw, best_move, best_terminal, best_replies = ((max(candidates, key=lambda item: item[0])
                                                              if mover == Color.WHITE
                                                              else min(candidates, key=lambda item: item[0]))
                                                             if candidates else (initial_score, actual, None, []))
        best_notation = replay._compute_san(best_move, replay.board.get_piece(best_move.from_pos))
        best_reply_payload = None
        if best_replies:
            branch = _copy_engine_for_search(replay)
            _apply_move_sim(branch, best_move)
            reply = best_replies[0]
            reply_piece = branch.board.get_piece(reply.from_pos)
            best_reply_payload = {
                "from": reply.from_pos.to_notation(),
                "to": reply.to_pos.to_notation(),
                "promotion": reply.promotion_to.value if reply.promotion_to else None,
                "notation": branch._compute_san(reply, reply_piece) if reply_piece else reply.to_pos.to_notation(),
            }
        actual_search_raw, actual_terminal, _ = reply_aware(actual)
        _apply_move_sim(replay, actual)
        replay.apply_cartel_choices(len(analyses))
        actual_raw = (100000 if replay.winner == Color.WHITE else
                      -100000 if replay.winner == Color.BLACK else
                      _evaluate(replay, Color.WHITE))
        best_value = expected_white(best_raw, best_terminal)
        actual_value = expected_white(actual_search_raw, actual_terminal)
        if mover == Color.BLACK:
            best_value, actual_value = 1 - best_value, 1 - actual_value
        regret = max(0.0, best_value - actual_value)
        same_move = (actual.from_pos == best_move.from_pos and actual.to_pos == best_move.to_pos
                     and actual.promotion_to == best_move.promotion_to)
        if same_move or regret <= .005:
            classification = "best"
        elif regret <= .01:
            classification = "excellent"
        elif regret <= .03:
            classification = "good"
        elif regret <= .07:
            classification = "inaccuracy"
        elif regret <= .15:
            classification = "mistake"
        else:
            classification = "blunder"
        if best_terminal == mover and actual_terminal != mover:
            classification = "blunder" if regret > .03 else "mistake"
        if actual_terminal is not None and actual_terminal != mover and best_terminal != actual_terminal:
            classification = "blunder"

        move_payload = {
            "from": best_move.from_pos.to_notation(),
            "to": best_move.to_pos.to_notation(),
            "promotion": best_move.promotion_to.value if best_move.promotion_to else None,
            "notation": best_notation,
        }
        pv_payload = [move_payload]
        if best_reply_payload:
            pv_payload.append(best_reply_payload)
        analyses.append({
            "score_pawns": public_score(actual_raw), "depth": 2,
            "engine": "WorldChess Variant Review", "best_move": move_payload,
            "principal_variation": pv_payload, "top_lines": [],
            "move_quality": {
                "classification": classification,
                "regret": round(regret, 4),
                "expected_before": round(best_value, 4),
                "expected_after": round(actual_value, 4),
                # A two-ply pass is useful for triage, but it is not deep enough
                # to claim Stockfish-like certainty in tactical variants.
                "confidence": "medium" if (_time.monotonic() < review_deadline and (len(legal) <= 8 or same_move)) else "preliminary",
                "completed_depth": 2,
            },
        })

    return {
        "analyses": analyses,
        "calibration": "reply-aware-v2",
        "search_version": "review-search-v2",
        "evaluation_version": "variant-eval-v1",
    }


# ---------------------------------------------------------------------------
# Random fallback
# ---------------------------------------------------------------------------

def _random_move(
    engine: GameEngine, bot_color: Color
) -> Optional[Tuple[str, str, Optional[PieceType]]]:
    moves: List[Move] = []
    for piece in engine.board.get_all_pieces(bot_color):
        moves.extend(engine.get_effective_legal_moves(piece))
    if not moves:
        return None
    m = random.choice(moves)
    return m.from_pos.to_notation(), m.to_pos.to_notation(), m.promotion_to


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def _phase_depth(engine: GameEngine, max_depth: int) -> Tuple[str, int]:
    """Return (phase_name, adjusted_depth) based on piece count."""
    total = sum(1 for _ in engine.board.get_all_pieces(Color.WHITE)) + \
            sum(1 for _ in engine.board.get_all_pieces(Color.BLACK))
    if total >= _OPENING_MIN_PIECES:
        return "opening", max(1, max_depth - 1)
    if total <= _ENDGAME_MAX_PIECES:
        return "endgame", max_depth          # cheap regardless
    return "middlegame", max_depth


# ---------------------------------------------------------------------------
# Thinking-time budget under load
# ---------------------------------------------------------------------------

# Seconds kept back from a move's deadline for the work around the search:
# the instant-win check, sending the answer and applying the move.
_DEADLINE_MARGIN = 1.0
# Never think for less than this; at worst the bot plays a quick move rather
# than a random one.
_MIN_SECONDS = 0.2


def plan_seconds(level, waiting: int, remaining: Optional[float]) -> float:
    """How long a search may think, given the queue and the time left.

    A level normally thinks for its own ``seconds``. When other bot moves are
    queued behind this one, the think is shared out so the queue keeps moving
    (Master's 6 s becomes 3 s with one move waiting, 2 s with two). It never
    runs past the move's deadline.
    """
    seconds = _level(level)["seconds"]
    if waiting > 0:
        seconds = max(0.5, seconds / (1 + waiting))
    if remaining is not None:
        seconds = min(seconds, remaining - _DEADLINE_MARGIN)
    return max(_MIN_SECONDS, seconds)


class SearchQueue:
    """Counts bot searches that are waiting for a worker thread."""

    def __init__(self):
        self._lock = threading.Lock()
        self.waiting = 0

    def enter(self) -> None:
        with self._lock:
            self.waiting += 1

    def start(self) -> int:
        """A search got a thread; returns how many are still waiting behind it."""
        with self._lock:
            self.waiting -= 1
            return self.waiting

    def leave(self) -> None:
        """A queued search was cancelled before it started."""
        with self._lock:
            self.waiting -= 1


_queue = SearchQueue()


def choose_move(engine: GameEngine, bot_color: Color, level=None,
                rng: Optional[random.Random] = None, max_seconds: Optional[float] = None,
                ) -> Optional[Tuple[str, str, Optional[PieceType]]]:
    """The bot's whole decision, synchronously: (from_sq, to_sq, promotion) or None.

    Runs where the CPU work belongs: a worker thread here, or the analysis
    service (see ``analysis_gateway.bot_move``).
    """
    level = level_name(level)
    rng = rng or random
    # Layer 1 — instant win. Only the weakest level ever overlooks one.
    winning = _find_winning_move(engine, bot_color)
    avoid = frozenset()
    if winning:
        if rng.random() >= _level(level)["miss_win"]:
            return winning
        avoid = frozenset(_winning_moves(engine, bot_color))

    # Layer 2 — the opening book, for the stronger levels.
    if level in opening_book.BOOK_LEVELS:
        book_move = opening_book.choose_book_move(engine, rng)
        if book_move:
            return (book_move.from_pos.to_notation(), book_move.to_pos.to_notation(),
                    book_move.promotion_to)

    # Layer 3 — analysis-engine search.
    best_move = _run_search(engine, bot_color, rng=rng, level=level, avoid=avoid,
                            max_seconds=max_seconds)
    if best_move:
        return (
            best_move.from_pos.to_notation(),
            best_move.to_pos.to_notation(),
            best_move.promotion_to,
        )
    if winning:
        return winning

    # Layer 4 — random fallback (almost never reached)
    return _random_move(engine, bot_color)


def _queued_choice(engine, bot_color, level, rng, deadline: Optional[float]):
    waiting = _queue.start()
    remaining = None if deadline is None else deadline - _time.monotonic()
    return choose_move(engine, bot_color, level, rng, plan_seconds(level, waiting, remaining))


_log = logging.getLogger(__name__)
_WORKER_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), "bot_worker.py")


class _ProcessWorker:
    """One low-priority ``bot_worker.py`` process, one search at a time.

    Enabled with ``BOT_WORKER=process`` (set in the Dockerfile). The process is
    started on first use and restarted if it dies or a search is abandoned.
    """

    def __init__(self):
        self.lock = asyncio.Lock()
        self.proc: Optional[asyncio.subprocess.Process] = None
        # BOT_WORKER_PYTHON names a faster interpreter (PyPy in the Docker
        # image); the engine is plain Python, so it runs on either.
        self.python = os.environ.get("BOT_WORKER_PYTHON") or sys.executable

    async def _start(self, python: str) -> asyncio.subprocess.Process:
        proc = await asyncio.create_subprocess_exec(
            python, _WORKER_PATH,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            limit=1 << 22,
        )
        try:
            ready = await asyncio.wait_for(proc.stdout.readline(), timeout=30)
            if not ready:
                raise RuntimeError("bot worker exited during start-up")
        except BaseException:
            if proc.returncode is None:
                proc.kill()
            raise
        _telemetry.event("bot.worker_started", python=json.loads(ready).get("python"),
                         executable=python)
        return proc

    async def _ensure(self) -> asyncio.subprocess.Process:
        if self.proc is None or self.proc.returncode is not None:
            try:
                self.proc = await self._start(self.python)
            except (OSError, RuntimeError, ValueError, asyncio.TimeoutError):
                if self.python == sys.executable:
                    raise
                # PyPy missing or broken: use the web server's own Python.
                _log.warning("bot_worker_python_failed: %s", self.python, exc_info=True)
                self.python = sys.executable
                self.proc = await self._start(self.python)
        return self.proc

    def kill(self) -> None:
        if self.proc is not None and self.proc.returncode is None:
            try:
                self.proc.kill()
            except ProcessLookupError:
                pass
        self.proc = None

    async def call(self, request: dict, timeout: float) -> dict:
        """Send one request and wait for its answer. Hold ``self.lock`` around it."""
        proc = await self._ensure()
        try:
            proc.stdin.write((json.dumps(request, default=str) + "\n").encode())
            await proc.stdin.drain()
            line = await asyncio.wait_for(proc.stdout.readline(), timeout=timeout)
        except BaseException:
            # A half-finished request would desynchronise the pipe.
            self.kill()
            raise
        if not line:
            self.kill()
            raise RuntimeError("bot worker exited")
        reply = json.loads(line)
        if "error" in reply:
            raise RuntimeError(reply["error"])
        return reply

    async def choose(self, engine: GameEngine, bot_color: Color, level: str,
                     max_seconds: float):
        reply = await self.call({"engine_state": engine.to_persistence_dict(),
                                 "color": bot_color.value, "level": level,
                                 "max_seconds": max_seconds}, max_seconds + 10)
        if reply["move"] is None:
            return None
        frm, to, promotion = reply["move"]
        return frm, to, PieceType(promotion) if promotion else None


_workers: dict = {}


def _process_worker() -> Optional[_ProcessWorker]:
    if os.environ.get("BOT_WORKER", "thread") != "process":
        return None
    loop = asyncio.get_running_loop()
    worker = _workers.get(loop)
    if worker is None:
        worker = _workers[loop] = _ProcessWorker()
    return worker


async def _pick_in_process(worker: _ProcessWorker, engine, bot_color, level, deadline):
    _queue.enter()
    started = False
    try:
        async with worker.lock:
            started = True
            waiting = _queue.start()
            remaining = None if deadline is None else deadline - _time.monotonic()
            return await worker.choose(engine, bot_color, level,
                                       plan_seconds(level, waiting, remaining))
    finally:
        if not started:
            _queue.leave()


async def pick_move(
    engine: GameEngine, bot_color: Color, depth: int = DEFAULT_DEPTH, level: Optional[str] = None,
    rng: Optional[random.Random] = None, deadline: Optional[float] = None,
) -> Optional[Tuple[str, str, Optional[PieceType]]]:
    """Pick the bot's move on this server.

    In a low-priority worker process when ``BOT_WORKER=process``, otherwise on
    a worker thread. ``deadline`` (a ``time.monotonic()`` value) bounds the
    thinking time, which is also shortened while other bot moves are queued.
    """
    level = level_name(level if level is not None else depth)
    worker = _process_worker()
    if worker is not None and rng is None:
        try:
            return await _pick_in_process(worker, engine, bot_color, level, deadline)
        except asyncio.CancelledError:
            raise
        except Exception:
            _log.warning("bot_worker_failed; searching in a thread", exc_info=True)
    _queue.enter()
    future = _executor.submit(_queued_choice, engine, bot_color, level, rng, deadline)
    try:
        return await asyncio.wrap_future(future)
    except asyncio.CancelledError:
        if future.cancel():  # true only if it never started
            _queue.leave()
        raise
