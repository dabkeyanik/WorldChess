"""
Bot for World Chess variant.

Decision layers (in order):
  1. Deterministic: take the winning move if one exists (no search needed)
  2. Minimax: alpha-beta search at depth 3, ranked by material score
  3. Fallback: random legal move
"""

import copy
import random
import time as _time
from typing import List, Optional, Tuple

from .models.types import Color, PieceType, Position, Move
from .models.engine import GameEngine

DEFAULT_DEPTH = 3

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
    engine: GameEngine, bot_color: Color
) -> Optional[Tuple[str, str, Optional[PieceType]]]:
    """Return a move that captures (or destroys via explosion) the opponent's royal piece."""
    opponent_rules = engine.black_rules if bot_color == Color.WHITE else engine.white_rules
    royal = opponent_rules.find_royal_piece(engine.board)
    if not royal:
        return None

    bot_country = (engine.white_country if bot_color == Color.WHITE
                   else engine.black_country).value

    for piece in engine.board.get_all_pieces(bot_color):
        for move in engine.get_effective_legal_moves(piece):
            if move.to_pos == royal.position:
                return (move.from_pos.to_notation(),
                        move.to_pos.to_notation(),
                        move.promotion_to)

            if not move.is_capture:
                continue

            is_3x3 = (
                (bot_country == "GERMANY" and piece.type == PieceType.KNIGHT) or
                (bot_country in ("SAUDI_ARABIA", "JAPAN") and piece.type == PieceType.BISHOP)
            )
            if is_3x3 and _blast_hits_royal(move.to_pos, royal.position, radius=1):
                return (move.from_pos.to_notation(),
                        move.to_pos.to_notation(),
                        move.promotion_to)

            if bot_country == "JEFF" and piece.type == PieceType.QUEEN:
                if _blast_hits_royal(move.to_pos, royal.position, radius=2):
                    return (move.from_pos.to_notation(),
                            move.to_pos.to_notation(),
                            move.promotion_to)

    return None


# ---------------------------------------------------------------------------
# Minimax / alpha-beta
# ---------------------------------------------------------------------------

def _copy_engine_for_search(engine: GameEngine) -> GameEngine:
    """Deepcopy the engine without move history — significantly faster."""
    hist, log, snap = engine.move_history, engine.move_log, engine._initial_snapshot
    engine.move_history = engine.move_log = engine._initial_snapshot = []
    sim = copy.deepcopy(engine)
    engine.move_history, engine.move_log, engine._initial_snapshot = hist, log, snap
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

    # Update en passant target
    engine.board.en_passant_target = None
    moved = engine.board.get_piece(move.to_pos)
    if (moved and moved.type == PieceType.PAWN and
            move.to_pos.file == move.from_pos.file and
            abs(move.to_pos.rank - move.from_pos.rank) == 2):
        ep_rank = (move.from_pos.rank + move.to_pos.rank) // 2
        engine.board.en_passant_target = Position(move.to_pos.file, ep_rank)

    opp_rules.on_opponent_move(move, engine.board, result)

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
    """Material count from the bot's perspective."""
    opp_color = Color.BLACK if bot_color == Color.WHITE else Color.WHITE
    score = 0
    for piece in engine.board.get_all_pieces(bot_color):
        score += PIECE_VALUES.get(piece.type.value, 0)
    for piece in engine.board.get_all_pieces(opp_color):
        score -= PIECE_VALUES.get(piece.type.value, 0)
    return score


def _moves_for_search(engine: GameEngine) -> List[Move]:
    """All legal moves for the current player, captures sorted first for better pruning."""
    moves: List[Move] = []
    for piece in engine.board.get_all_pieces(engine.current_player):
        moves.extend(engine.get_effective_legal_moves(piece))

    def _priority(m: Move) -> int:
        target = engine.board.get_piece(m.to_pos)
        return PIECE_VALUES.get(target.type.value, 0) if target else 0

    moves.sort(key=_priority, reverse=True)
    return moves


def _alpha_beta(
    engine: GameEngine,
    depth: int,
    alpha: int,
    beta: int,
    maximizing: bool,
    bot_color: Color,
) -> int:
    if engine.game_over:
        return 100000 if engine.winner == bot_color else -100000

    if depth == 0:
        return _evaluate(engine, bot_color)

    moves = _moves_for_search(engine)
    if not moves:
        return _evaluate(engine, bot_color)

    if maximizing:
        value = -999999
        for move in moves:
            sim = _copy_engine_for_search(engine)
            _apply_move_sim(sim, move)
            value = max(value, _alpha_beta(sim, depth - 1, alpha, beta, False, bot_color))
            alpha = max(alpha, value)
            if alpha >= beta:
                break
        return value
    else:
        value = 999999
        for move in moves:
            sim = _copy_engine_for_search(engine)
            _apply_move_sim(sim, move)
            value = min(value, _alpha_beta(sim, depth - 1, alpha, beta, True, bot_color))
            beta = min(beta, value)
            if alpha >= beta:
                break
        return value


def _minimax_best_move(
    engine: GameEngine, bot_color: Color, depth: int = DEFAULT_DEPTH
) -> Optional[Tuple[str, str, Optional[PieceType]]]:
    """Run alpha-beta at the given depth and return the best move found."""
    best_score = -999999
    best_move: Optional[Move] = None

    for piece in engine.board.get_all_pieces(bot_color):
        for move in engine.get_effective_legal_moves(piece):
            sim = _copy_engine_for_search(engine)
            _apply_move_sim(sim, move)
            score = _alpha_beta(
                sim, depth - 1, -999999, 999999, False, bot_color
            )
            if score > best_score:
                best_score = score
                best_move = move

    if best_move is None:
        return None
    return (
        best_move.from_pos.to_notation(),
        best_move.to_pos.to_notation(),
        best_move.promotion_to,
    )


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

async def pick_move(
    engine: GameEngine, bot_color: Color, depth: int = DEFAULT_DEPTH
) -> Optional[Tuple[str, str, Optional[PieceType]]]:
    """Pick the best move for the bot. Returns (from_sq, to_sq, promotion) or None."""
    # Layer 1 — instant win, never miss it
    winning = _find_winning_move(engine, bot_color)
    if winning:
        return winning

    # Layer 2 — minimax at requested depth
    best = _minimax_best_move(engine, bot_color, depth=depth)
    if best:
        return best

    # Layer 3 — random fallback (should almost never reach here)
    return _random_move(engine, bot_color)
