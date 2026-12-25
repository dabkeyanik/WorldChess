"""Variant-safe search used exclusively by Position Studio and Game Review.

Gameplay bots intentionally remain in :mod:`app.bot`.  This module provides a
separate, measurable search path built around reversible mutations instead of
deep-copying a ``GameEngine`` at every node.
"""

from __future__ import annotations

import hashlib
import json
import math
import threading
import time
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Tuple

from ..models.engine import GameEngine
from ..models.types import Color, Move, Piece, PieceType, Position


INF = 1_000_000
MATE = 100_000
MATE_BOUND = MATE - 1000
# Depth of the capture-only search below each leaf, counted from that leaf.
MAX_QPLY = 4
SEARCH_VERSION = "reversible-id-v2"
EVALUATION_VERSION = "variant-eval-v2"
PIECE_VALUE = {
    PieceType.PAWN: 100, PieceType.KNIGHT: 320, PieceType.BISHOP: 335,
    PieceType.ROOK: 510, PieceType.QUEEN: 930, PieceType.KING: 20_000,
}
# Material for the evaluation. A king-type piece is worth nothing as material:
# losing the royal piece ends the game, which search scores directly, and
# countries without a king (Ndongo) must not start 200 pawns behind or gain
# 200 pawns when a captured queen turns their other queen into a king.
MATERIAL = {**PIECE_VALUE, PieceType.KING: 0}


class SearchExpired(Exception):
    pass


@dataclass(slots=True)
class UndoState:
    grid: List[List[Optional[Piece]]]
    piece_fields: List[Tuple[Piece, PieceType, Color, Position, bool, Optional[str]]]
    white_rules: dict
    black_rules: dict
    en_passant: Optional[Position]
    current_player: Color
    game_over: bool
    winner: Optional[Color]
    termination_reason: Optional[str]
    position_hash: int


def _rule_snapshot(rules, pieces: Iterable[Piece]) -> dict:
    """Copy rule state for unmake without a deepcopy.

    Rule state is counters, squares and references to live pieces (Colombia's
    Cartel Boss, Australia's poisoned pieces), which unmake restores in place.
    The only nested mutable state is a list of dicts (Australia's poison
    entries), so copying lists and dicts one level down is exact.
    """
    out = {}
    for name, value in rules.__dict__.items():
        if isinstance(value, list):
            value = [dict(item) if isinstance(item, dict) else item for item in value]
        elif isinstance(value, dict):
            value = dict(value)
        out[name] = value
    return out


def _freeze(value):
    """Hashable, position-only view of a rule-state value."""
    if isinstance(value, Piece):
        return ("piece", value.position.rank * 8 + value.position.file)
    if isinstance(value, Position):
        return (value.file, value.rank)
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(item) for item in value)
    if isinstance(value, dict):
        return tuple(sorted((key, _freeze(item)) for key, item in value.items()))
    return value


def _search_key(engine: GameEngine) -> int:
    """Fast in-process identity for the transposition table and repetition.

    Not stable across processes (Python salts string hashes): use
    :func:`_hash_position` for anything stored outside this process.
    """
    squares = tuple(
        None if piece is None else (piece.type, piece.color, piece.has_moved, piece.id)
        for row in engine.board.board for piece in row
    )
    ep = engine.board.en_passant_target
    return hash((engine.white_country, engine.black_country, engine.current_player, squares,
                 (ep.file, ep.rank) if ep else None,
                 _freeze(engine.white_rules.__dict__), _freeze(engine.black_rules.__dict__)))


def _placement(engine: GameEngine) -> tuple:
    """Piece placement and side to move, in the form ``_repetition_key`` uses."""
    return (engine.current_player.value, tuple(sorted(
        (p.color.value, p.type.value, p.position.to_notation(), bool(p.has_moved))
        for color in (Color.WHITE, Color.BLACK) for p in engine.board.get_all_pieces(color))))


def _apply_search_move(engine: GameEngine, move: Move) -> None:
    """Apply one authoritative variant move without clocks/history/SAN."""
    piece = engine.board.get_piece(move.from_pos)
    if piece is None:
        raise ValueError("Search attempted to move a missing piece")
    mover = piece.color
    rules = engine.white_rules if mover == Color.WHITE else engine.black_rules
    opponent = engine.black_rules if mover == Color.WHITE else engine.white_rules
    result = rules.apply_move(move, engine.board)
    engine.board.en_passant_target = None
    moved = engine.board.get_piece(move.to_pos)
    if moved and moved.type == PieceType.PAWN and abs(move.to_pos.rank - move.from_pos.rank) == 2:
        engine.board.en_passant_target = Position(move.to_pos.file, (move.to_pos.rank + move.from_pos.rank) // 2)
    opponent.on_opponent_move(move, engine.board, result)
    other = Color.BLACK if mover == Color.WHITE else Color.WHITE
    if opponent.find_royal_piece(engine.board) is None:
        engine.game_over, engine.winner, engine.termination_reason = True, mover, "royal_capture"
    elif rules.find_royal_piece(engine.board) is None:
        engine.game_over, engine.winner, engine.termination_reason = True, other, "royal_capture"
    else:
        engine.current_player = other


def _hash_position(engine: GameEngine) -> int:
    """Compact 128-bit identity containing every persisted rule feature."""
    h = hashlib.blake2b(digest_size=16, person=b"WorldChessSearch")
    h.update(engine.white_country.value.encode())
    h.update(b"|")
    h.update(engine.black_country.value.encode())
    h.update(b"|" + engine.current_player.value.encode())
    for piece in sorted(
        engine.board.get_all_pieces(Color.WHITE) + engine.board.get_all_pieces(Color.BLACK),
        key=lambda p: (p.position.rank, p.position.file, p.color.value, p.type.value),
    ):
        h.update(bytes((piece.position.rank * 8 + piece.position.file,
                        0 if piece.color == Color.WHITE else 1,
                        list(PieceType).index(piece.type), int(piece.has_moved))))
        if piece.id:
            h.update(piece.id.encode())
    if engine.board.en_passant_target:
        h.update(b"e" + engine.board.en_passant_target.to_notation().encode())
    for rules in (engine.white_rules, engine.black_rules):
        state = engine._rules_persistence(rules)
        h.update(repr(sorted(state.items(), key=lambda item: item[0])).encode())
    return int.from_bytes(h.digest(), "big")


def _history_digest(engine: GameEngine) -> int:
    """Identity of the game history that repetition draws depend on."""
    keys = sorted(getattr(engine, "position_counts", {}) or ())
    h = hashlib.blake2b(digest_size=8, person=b"WorldChessHist")
    for key in keys:
        h.update(key.encode())
        h.update(b"\0")
    return int.from_bytes(h.digest(), "big")


def cache_identity(engine: GameEngine) -> dict:
    """Everything an analysis result depends on besides the search limits."""
    return {"position_hash": _hash_position(engine), "history": _history_digest(engine),
            "search_version": SEARCH_VERSION, "evaluation_version": EVALUATION_VERSION}


def _is_reversible(board, move: Move) -> bool:
    """False when no later position can equal one from before ``move``."""
    piece = board.get_piece(move.from_pos)
    return bool(piece and piece.has_moved and piece.type != PieceType.PAWN
                and board.get_piece(move.to_pos) is None
                and not (move.is_capture or move.is_en_passant or move.promotion_to
                         or move.is_explosion or move.is_castle))


class SearchPosition:
    """Mutable search position with exact journal-based make/unmake."""

    def __init__(self, source: GameEngine):
        # One boundary copy isolates analysis from gameplay. No recursive node
        # performs an engine deepcopy.
        self.engine = GameEngine.from_persistence_dict(source.to_persistence_dict())
        self.hash = _search_key(self.engine)
        self.stack: List[UndoState] = []
        # Positions the real game has already reached. Steering back into one
        # lets the opponent claim a threefold repetition, so search scores it
        # as a draw.
        self.history = frozenset(getattr(self.engine, "position_counts", {}) or ())
        # Cheap pre-check so most nodes never build the full repetition key.
        self.history_placements = set()
        for key in self.history:
            try:
                data = json.loads(key)
                self.history_placements.add(
                    (data["turn"], tuple(sorted(tuple(piece) for piece in data["pieces"]))))
            except (ValueError, KeyError, TypeError):
                self.history_placements = None  # unknown key format: always check fully
                break
        self.reversible: List[bool] = []

    def moves(self) -> List[Move]:
        moves: List[Move] = []
        for piece in self.engine.board.get_all_pieces(self.engine.current_player):
            moves.extend(self.engine.get_effective_legal_moves(piece))
        return moves

    def make(self, move: Move) -> None:
        self.reversible.append(_is_reversible(self.engine.board, move))
        pieces = self.engine.board.get_all_pieces(Color.WHITE) + self.engine.board.get_all_pieces(Color.BLACK)
        self.stack.append(UndoState(
            grid=[row[:] for row in self.engine.board.board],
            piece_fields=[(p, p.type, p.color, Position(p.position.file, p.position.rank),
                           p.has_moved, p.id) for p in pieces],
            white_rules=_rule_snapshot(self.engine.white_rules, pieces),
            black_rules=_rule_snapshot(self.engine.black_rules, pieces),
            en_passant=(Position(self.engine.board.en_passant_target.file,
                                 self.engine.board.en_passant_target.rank)
                        if self.engine.board.en_passant_target else None),
            current_player=self.engine.current_player,
            game_over=self.engine.game_over,
            winner=self.engine.winner,
            termination_reason=self.engine.termination_reason,
            position_hash=self.hash,
        ))
        _apply_search_move(self.engine, move)
        self.hash = _search_key(self.engine)

    def unmake(self) -> None:
        undo = self.stack.pop()
        self.reversible.pop()
        for piece, kind, color, position, moved, piece_id in undo.piece_fields:
            piece.type, piece.color, piece.position = kind, color, position
            piece.has_moved, piece.id = moved, piece_id
        self.engine.board.board = [row[:] for row in undo.grid]
        self.engine.board.en_passant_target = undo.en_passant
        self.engine.white_rules.__dict__.clear()
        self.engine.white_rules.__dict__.update(undo.white_rules)
        self.engine.black_rules.__dict__.clear()
        self.engine.black_rules.__dict__.update(undo.black_rules)
        self.engine.current_player = undo.current_player
        self.engine.game_over, self.engine.winner = undo.game_over, undo.winner
        self.engine.termination_reason = undo.termination_reason
        self.hash = undo.position_hash

    def is_repetition(self) -> bool:
        """True when this node repeats an earlier position of the game or line.

        Only positions reached through reversible moves can recur, so the
        walk stops at the last capture, pawn move, first piece move or other
        irreversible move.
        """
        index = len(self.stack) - 1
        while index >= 0 and self.reversible[index]:
            if self.stack[index].position_hash == self.hash:
                return True
            index -= 1
        if index < 0 and self.stack:
            if (self.history_placements is not None
                    and _placement(self.engine) not in self.history_placements):
                return False
            return self.engine._repetition_key() in self.history
        return False


@dataclass(slots=True)
class TTEntry:
    key: int
    depth: int
    score: int
    bound: str
    best: Optional[Tuple[int, int, Optional[str]]]
    generation: int


class TranspositionTable:
    def __init__(self, size: int = 1 << 17):
        self.size = size
        self.entries: List[Optional[TTEntry]] = [None] * size
        self.generation = 0

    def new_search(self) -> int:
        self.generation += 1
        return self.generation

    def get(self, key: int) -> Optional[TTEntry]:
        entry = self.entries[key % self.size]
        return entry if entry and entry.key == key else None

    def put(self, entry: TTEntry) -> None:
        index = entry.key % self.size
        old = self.entries[index]
        if old is None or entry.depth >= old.depth or entry.generation > old.generation:
            self.entries[index] = entry


_TT = TranspositionTable()
_CACHE: Dict[Tuple[int, int, int], dict] = {}
_CACHE_LOCK = threading.Lock()


@dataclass
class Context:
    deadline: float
    cancel: Optional[threading.Event]
    generation: int
    nodes: int = 0
    qnodes: int = 0
    tt_hits: int = 0
    cutoffs: int = 0
    selective_depth: int = 0

    def tick(self, ply: int) -> None:
        self.nodes += 1
        self.selective_depth = max(self.selective_depth, ply)
        if self.nodes & 255 == 0 and (time.monotonic() >= self.deadline or (self.cancel and self.cancel.is_set())):
            raise SearchExpired()


def _move_key(move: Move) -> Tuple[int, int, Optional[str]]:
    return (move.from_pos.rank * 8 + move.from_pos.file,
            move.to_pos.rank * 8 + move.to_pos.file,
            move.promotion_to.value if move.promotion_to else None)


def _match_recorded(candidates, recorded: Move) -> Optional[Move]:
    """Find the generated move a stored game move was made with.

    Move generation never sets ``promotion_to`` (applying a promotion without
    one makes a queen), while a stored move keeps the player's choice.  Match on
    the squares and carry that choice over, as ``GameEngine.make_move`` does.
    """
    for move in candidates:
        if move.from_pos == recorded.from_pos and move.to_pos == recorded.to_pos:
            if recorded.promotion_to and recorded.promotion_to != move.promotion_to:
                return Move(move.from_pos, move.to_pos, recorded.promotion_to, move.is_capture,
                            move.is_en_passant, move.is_castle, move.is_explosion)
            return move
    return None


def _to_tt(score: int, ply: int) -> int:
    """Store forced-result scores relative to the node, not the root."""
    if score >= MATE_BOUND: return score + ply
    if score <= -MATE_BOUND: return score - ply
    return score


def _from_tt(score: int, ply: int) -> int:
    if score >= MATE_BOUND: return score - ply
    if score <= -MATE_BOUND: return score + ply
    return score


def _terminal_score(position: SearchPosition, ply: int) -> int:
    """Score a finished game, preferring faster wins and slower losses."""
    score = _evaluate(position)
    if abs(score) >= MATE:
        score += (-ply if score > 0 else ply)
    return score


ENDGAME_TERMS = False
# Bonus for a passed pawn by squares already advanced (index 0 = not moved).
PASSED_PAWN = (0, 10, 20, 35, 60, 100, 150, 150)
# Non-pawn material (both sides) at which a position counts as a full endgame.
ENDGAME_MATERIAL = 1300
OPENING_MATERIAL = 6000


def _pawn_plan(rules, color: Color) -> Optional[Tuple[int, int, float]]:
    """(start rank, direction, value of promoting) for this country's pawns.

    ``None`` when pawns never promote (Mexico).
    """
    country = rules.country.name
    if country == "MEXICO":
        return None
    white = color == Color.WHITE
    if country == "AUSTRALIA":
        return (4, -1, 1.0) if white else (3, 1, 1.0)
    if country == "JAPAN":
        # Promotes a rank early, and only to a bishop.
        return (2, 1, .5) if white else (5, -1, .5)
    return (1, 1, 1.0) if white else (6, -1, 1.0)


def _endgame_terms(engine: GameEngine, phase: float) -> int:
    """Pawn races and mating technique, both fading in as material comes off."""
    board = engine.board
    total = 0
    pawns = {color: [p for p in board.get_all_pieces(color) if p.type == PieceType.PAWN]
             for color in (Color.WHITE, Color.BLACK)}
    for color, sign in ((Color.WHITE, 1), (Color.BLACK, -1)):
        rules = engine.white_rules if color == Color.WHITE else engine.black_rules
        plan = _pawn_plan(rules, color)
        if plan is None:
            continue
        start, direction, worth = plan
        enemy = pawns[Color.BLACK if color == Color.WHITE else Color.WHITE]
        for pawn in pawns[color]:
            file, rank = pawn.position.file, pawn.position.rank
            steps = max(0, min(7, (rank - start) * direction))
            blocked = any(abs(e.position.file - file) <= 1 and
                          (e.position.rank - rank) * direction > 0 for e in enemy)
            bonus = PASSED_PAWN[steps] if not blocked else PASSED_PAWN[steps] // 4
            total += sign * int(bonus * worth * (.35 + .65 * phase))

    if phase > 0:
        # Mop-up: the side ahead drives the enemy royal piece to the edge and
        # brings its own royal piece closer, which is how lone pieces mate.
        material = {color: sum(MATERIAL[p.type] for p in board.get_all_pieces(color))
                    for color in (Color.WHITE, Color.BLACK)}
        lead = material[Color.WHITE] - material[Color.BLACK]
        if abs(lead) >= 250:
            strong = Color.WHITE if lead > 0 else Color.BLACK
            weak = Color.BLACK if strong == Color.WHITE else Color.WHITE
            strong_rules = engine.white_rules if strong == Color.WHITE else engine.black_rules
            weak_rules = engine.white_rules if weak == Color.WHITE else engine.black_rules
            weak_royal = weak_rules.find_royal_piece(board)
            strong_royal = strong_rules.find_royal_piece(board)
            if weak_royal is not None:
                wf, wr = weak_royal.position.file, weak_royal.position.rank
                edge = int(abs(wf - 3.5) + abs(wr - 3.5))  # 1 (centre) .. 7 (corner)
                score = 12 * edge
                if strong_royal is not None:
                    gap = abs(strong_royal.position.file - wf) + abs(strong_royal.position.rank - wr)
                    score += 5 * (14 - gap)
                total += (1 if strong == Color.WHITE else -1) * int(score * phase)
    return total


def _evaluate(position: SearchPosition) -> int:
    engine = position.engine
    if engine.game_over:
        return MATE if engine.winner == Color.WHITE else -MATE if engine.winner == Color.BLACK else 0
    total = 10 if engine.current_player == Color.WHITE else -10
    if ENDGAME_TERMS:
        non_pawn = sum(MATERIAL[p.type] for color in (Color.WHITE, Color.BLACK)
                       for p in engine.board.get_all_pieces(color) if p.type != PieceType.PAWN)
        phase = max(0.0, min(1.0, (OPENING_MATERIAL - non_pawn) / (OPENING_MATERIAL - ENDGAME_MATERIAL)))
        total += _endgame_terms(engine, phase)
    for color, sign in ((Color.WHITE, 1), (Color.BLACK, -1)):
        rules = engine.white_rules if color == Color.WHITE else engine.black_rules
        for piece in engine.board.get_all_pieces(color):
            value = MATERIAL[piece.type]
            center = 7 - (abs(piece.position.file - 3.5) + abs(piece.position.rank - 3.5))
            value += int(center * (5 if piece.type in (PieceType.KNIGHT, PieceType.BISHOP) else 2))
            total += sign * value
        # Variant liabilities/progress which ordinary material misses.
        if hasattr(rules, "poisoned"):
            total -= sign * 90 * len(rules.poisoned)
        if hasattr(rules, "cartel_boss") and rules.cartel_boss is not None:
            distance = abs(rules.cartel_boss.position.rank - rules.target_square.rank) if rules.target_square else 7
            total += sign * (180 - distance * 18)
        if hasattr(rules, "queen_removed") and not rules.queen_removed:
            remaining = max(0, rules.queen_killed_at_move - rules.move_count)
            total -= sign * max(0, 180 - remaining * 12)
    return total


def _ordered(position: SearchPosition, moves: List[Move], tt_move=None) -> List[Move]:
    board = position.engine.board
    def priority(move: Move) -> int:
        if tt_move and _move_key(move) == tt_move:
            return 1_000_000
        attacker = board.get_piece(move.from_pos)
        victim = board.get_piece(move.to_pos)
        score = 0
        if victim and attacker:
            score += 20_000 + PIECE_VALUE[victim.type] * 12 - PIECE_VALUE[attacker.type]
        if move.promotion_to:
            score += 18_000 + PIECE_VALUE[move.promotion_to]
        if move.is_explosion:
            score += 17_000
        if move.is_castle:
            score += 700
        return score
    return sorted(moves, key=priority, reverse=True)


def _quiescence(position: SearchPosition, alpha: int, beta: int, ctx: Context, ply: int,
                qply: int = 0) -> Tuple[int, List[Move]]:
    ctx.tick(ply)
    ctx.qnodes += 1
    if position.engine.game_over:
        return _terminal_score(position, ply), []
    stand = _evaluate(position)
    maximizing = position.engine.current_player == Color.WHITE
    if maximizing:
        if stand >= beta: return stand, []
        alpha = max(alpha, stand)
    else:
        if stand <= alpha: return stand, []
        beta = min(beta, stand)
    # ``qply`` counts capture plies below the leaf. Comparing the root ply
    # here instead silently disabled quiescence from depth 4 onwards.
    if qply >= MAX_QPLY:
        return stand, []
    # Variant quiescence must not recursively chase every nominal capture.
    # Keep forcing effects and captures that pass a cheap SEE-like material
    # screen; cap the branch count as a final safety rail.
    board = position.engine.board
    noisy = []
    for move in position.moves():
        if not (move.is_capture or move.is_en_passant or move.promotion_to or move.is_explosion):
            continue
        attacker, victim = board.get_piece(move.from_pos), board.get_piece(move.to_pos)
        favorable = bool(
            move.promotion_to or move.is_explosion or move.is_en_passant or
            (attacker and victim and (victim.type == PieceType.KING or
             PIECE_VALUE[victim.type] + 100 >= PIECE_VALUE[attacker.type]))
        )
        if favorable:
            noisy.append(move)
    noisy = _ordered(position, noisy)[:8]
    best_score, best_line = stand, []
    for move in noisy:
        position.make(move)
        try:
            score, line = _quiescence(position, alpha, beta, ctx, ply + 1, qply + 1)
        finally:
            position.unmake()
        if (maximizing and score > best_score) or (not maximizing and score < best_score):
            best_score, best_line = score, [move] + line
        if maximizing: alpha = max(alpha, best_score)
        else: beta = min(beta, best_score)
        if alpha >= beta:
            ctx.cutoffs += 1
            break
    return best_score, best_line


def _search(position: SearchPosition, depth: int, alpha: int, beta: int,
            ctx: Context, ply: int = 0) -> Tuple[int, List[Move]]:
    ctx.tick(ply)
    if position.engine.game_over:
        return _terminal_score(position, ply), []
    if ply > 0 and position.is_repetition():
        return 0, []
    if depth <= 0:
        return _quiescence(position, alpha, beta, ctx, ply)
    original_alpha, original_beta = alpha, beta
    entry = _TT.get(position.hash)
    if entry and entry.depth >= depth:
        ctx.tt_hits += 1
        stored = _from_tt(entry.score, ply)
        if entry.bound == "exact": return stored, []
        if entry.bound == "lower": alpha = max(alpha, stored)
        elif entry.bound == "upper": beta = min(beta, stored)
        if alpha >= beta: return stored, []
    moves = _ordered(position, position.moves(), entry.best if entry else None)
    if not moves:
        # The game rules end a position without legal moves as a draw.
        return 0, []
    maximizing = position.engine.current_player == Color.WHITE
    best = -INF if maximizing else INF
    best_move, best_line = None, []
    for move in moves:
        position.make(move)
        try:
            score, child = _search(position, depth - 1, alpha, beta, ctx, ply + 1)
        finally:
            position.unmake()
        if (maximizing and score > best) or (not maximizing and score < best):
            best, best_move, best_line = score, move, [move] + child
        if maximizing: alpha = max(alpha, best)
        else: beta = min(beta, best)
        if alpha >= beta:
            ctx.cutoffs += 1
            break
    bound = "upper" if best <= original_alpha else "lower" if best >= original_beta else "exact"
    _TT.put(TTEntry(position.hash, depth, _to_tt(best, ply), bound,
                    _move_key(best_move) if best_move else None, ctx.generation))
    return best, best_line


def _payload(move: Move, engine: Optional[GameEngine] = None) -> dict:
    notation = None
    if engine:
        piece = engine.board.get_piece(move.from_pos)
        if piece:
            try: notation = engine._compute_san(move, piece)
            except Exception: notation = None
    return {"from": move.from_pos.to_notation(), "to": move.to_pos.to_notation(),
            "promotion": move.promotion_to.value if move.promotion_to else None,
            "notation": notation}


def _annotate(source: GameEngine, line: List[Move]) -> List[dict]:
    position = SearchPosition(source)
    out = []
    for move in line:
        matched = _match_recorded(position.moves(), move)
        if not matched: break
        out.append(_payload(matched, position.engine))
        position.make(matched)
    return out


def _present(score: int) -> float:
    if abs(score) >= MATE - 1000:
        return 99.0 if score > 0 else -99.0
    return round(score / 100, 2)


def _root_window(scored: List[Tuple[int, Move, List[Move], bool]], line_count: int,
                 maximizing: bool) -> Tuple[int, int]:
    """Window that only proves whether a root move beats the current top lines."""
    exact = sorted((item[0] for item in scored if item[3]), reverse=maximizing)
    if len(exact) < line_count:
        return -INF, INF
    kth = exact[line_count - 1]
    return (kth, INF) if maximizing else (-INF, kth)


def analyze_position(engine: GameEngine, max_depth: int = 4, time_limit: float = 3.0,
                     cancel_event: Optional[threading.Event] = None, multipv: int = 5,
                     exact_roots: bool = False) -> dict:
    """Iterative-deepening MultiPV analysis; publishes completed iterations only.

    Root moves that cannot reach the top ``multipv`` lines are refuted with a
    narrow window and left out of ``root_scores``. ``exact_roots`` scores every
    root move exactly, for callers that grade moves outside the top lines.
    """
    started = time.monotonic()
    position = SearchPosition(engine)
    requested = max(1, min(max_depth, 10))
    line_count = max(1, min(multipv, 5))
    cache_key = (position.hash, _history_digest(position.engine), requested, line_count,
                 exact_roots)
    with _CACHE_LOCK:
        cached = _CACHE.get(cache_key)
    if cached:
        return {**cached, "cache_hit": True, "elapsed_ms": 0}
    ctx = Context(started + max(.15, min(time_limit, 15.0)), cancel_event, _TT.new_search())
    roots = position.moves()
    maximizing = engine.current_player == Color.WHITE
    tt = _TT.get(position.hash)
    order = _ordered(position, roots, tt.best if tt else None)
    completed_depth = 0
    completed: List[Tuple[int, Move, List[Move]]] = []
    completed_all: List[Tuple[int, Move, List[Move], bool]] = []
    for depth in range(1, requested + 1):
        iteration: List[Tuple[int, Move, List[Move], bool]] = []
        try:
            for move in order:
                alpha, beta = ((-INF, INF) if exact_roots else
                               _root_window(iteration, line_count, maximizing))
                position.make(move)
                try:
                    score, child = _search(position, depth - 1, alpha, beta, ctx, 1)
                finally:
                    position.unmake()
                iteration.append((score, move, [move] + child, alpha < score < beta))
            # Exact scores first among equals; refuted moves sit below them.
            iteration.sort(key=lambda item: (item[0] if maximizing else -item[0], item[3]),
                           reverse=True)
            completed_all, completed_depth = iteration, depth
            completed = [item[:3] for item in iteration[:line_count]]
            # The next iteration starts from this one's best moves.
            order = [item[1] for item in iteration]
        except SearchExpired:
            break
    if not completed:
        # A legal, immediately useful result is preferable to a blocking blank.
        for move in _ordered(position, roots)[:line_count]:
            position.make(move)
            score = _evaluate(position)
            position.unmake()
            completed.append((score, move, [move]))
    elapsed = max(1, round((time.monotonic() - started) * 1000))
    lines = [{"score_pawns": _present(score), "move": _payload(move),
              "principal_variation": _annotate(engine, line)} for score, move, line in completed]
    score = completed[0][0] if completed else _evaluate(position)
    result = {
        "score": score, "score_pawns": _present(score),
        "forced_result": "white" if score >= MATE_BOUND else "black" if score <= -MATE_BOUND else None,
        "best_move": lines[0]["move"] if lines else None,
        "principal_variation": lines[0]["principal_variation"] if lines else [],
        "top_lines": lines, "depth": completed_depth, "requested_depth": requested,
        "root_scores": {f"{move.from_pos.to_notation()}{move.to_pos.to_notation()}"
                        f"{move.promotion_to.value if move.promotion_to else ''}": score
                        for score, move, _, exact in completed_all if exact}
                       if completed_all else
                       {f"{move.from_pos.to_notation()}{move.to_pos.to_notation()}"
                        f"{move.promotion_to.value if move.promotion_to else ''}": score
                        for score, move, _ in completed},
        "completed_depth": completed_depth, "selective_depth": ctx.selective_depth,
        "nodes": ctx.nodes, "qnodes": ctx.qnodes,
        "nodes_per_second": round(ctx.nodes / (elapsed / 1000)),
        "elapsed_ms": elapsed, "transposition_hits": ctx.tt_hits,
        "transposition_cutoffs": ctx.cutoffs, "hash_bits": 128,
        "cache_hit": False, "engine_clones": 1,
        "all_root_moves_completed": completed_depth > 0,
        "fallback_used": completed_depth == 0,
        "preliminary": completed_depth < requested,
        "side_to_move": engine.current_player.value,
        "engine": "WorldChess Reversible Analysis",
        "search_version": SEARCH_VERSION, "evaluation_version": EVALUATION_VERSION,
    }
    if completed_depth == requested:
        with _CACHE_LOCK:
            if len(_CACHE) >= 512: _CACHE.pop(next(iter(_CACHE)))
            _CACHE[cache_key] = result
    return result


def position_at_ply(engine: GameEngine, ply: int) -> GameEngine:
    if ply < 0 or ply > len(engine.move_history):
        raise ValueError("Move index is outside this game")
    position = SearchPosition(GameEngine(engine.white_country, engine.black_country,
                                         engine.initial_time_seconds, engine.increment_seconds))
    for recorded, _ in engine.move_history[:ply]:
        move = _match_recorded(position.moves(), recorded)
        if move is None: raise ValueError("Stored game cannot be replayed under its variant rules")
        position.make(move)
    return GameEngine.from_persistence_dict(position.engine.to_persistence_dict())


def review_game(engine: GameEngine) -> dict:
    """Fast progressive review using the same search and score semantics as Studio."""
    replay = GameEngine(engine.white_country, engine.black_country,
                        engine.initial_time_seconds, engine.increment_seconds)
    analyses = []
    for recorded, _ in engine.move_history:
        # A shallow result remains useful for navigation, but it is not
        # authoritative enough to call a tactical queen move "Best".
        before = analyze_position(replay, 2, .45, multipv=5, exact_roots=True)
        if not analyses:
            analyses.append(before)
        mover = replay.current_player
        actual = _match_recorded((m for p in replay.board.get_all_pieces(mover)
                                  for m in replay.get_effective_legal_moves(p)), recorded)
        if actual is None: break
        expected_before = .5 + .5 * math.tanh(before["score"] / 600)
        best = before.get("best_move")
        same = bool(best and best["from"] == actual.from_pos.to_notation() and best["to"] == actual.to_pos.to_notation())
        # Searched moves promote to a queen by default, so a queen promotion is
        # scored under the bare squares; an under-promotion has no root score.
        promotion = actual.promotion_to if actual.promotion_to != PieceType.QUEEN else None
        actual_key = (actual.from_pos.to_notation() + actual.to_pos.to_notation() +
                      (promotion.value if promotion else ""))
        actual_score = before.get("root_scores", {}).get(actual_key)
        if actual_score is None:
            # A timed iteration may not have completed. Do not invent a
            # blunder label from evaluations at different horizons.
            actual_score = before["score"]
        _apply_search_move(replay, actual)
        after = analyze_position(replay, 1, .08, multipv=5)
        actual_expected = .5 + .5 * math.tanh(actual_score / 600)
        regret = max(0.0, (expected_before - actual_expected) if mover == Color.WHITE else (actual_expected - expected_before))
        verified = before["completed_depth"] >= 2 and actual_key in before.get("root_scores", {})
        classification = ("pending" if not verified else
                          "best" if same or regret <= .005 else "excellent" if regret <= .015 else
                          "good" if regret <= .04 else "inaccuracy" if regret <= .09 else
                          "mistake" if regret <= .18 else "blunder")
        # Recommendation belongs to the position before the played move; the
        # displayed evaluation belongs to the resulting position.
        after["best_move"] = before.get("best_move")
        after["principal_variation"] = before.get("principal_variation", [])
        after["move_quality"] = {"classification": classification, "regret": round(regret, 4),
                                 "expected_before": round(expected_before, 4),
                                 "expected_after": round(actual_expected, 4),
                                 "confidence": ("medium" if verified else "preliminary"),
                                 "completed_depth": before["completed_depth"]}
        analyses.append(after)
    return {"analyses": analyses, "calibration": "reversible-search-v1",
            "search_version": SEARCH_VERSION, "evaluation_version": EVALUATION_VERSION}
