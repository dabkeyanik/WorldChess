"""Variant-safe search used exclusively by Position Studio and Game Review.

Gameplay bots intentionally remain in :mod:`app.bot`.  This module provides a
separate, measurable search path built around reversible mutations instead of
deep-copying a ``GameEngine`` at every node.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
import threading
import time
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Tuple

from ..models.engine import GameEngine
from ..models.types import Color, Country, Move, Piece, PieceType, Position
from . import engine_core, opening_book


INF = 1_000_000
MATE = 100_000
MATE_BOUND = MATE - 1000
# Depth of the capture-only search below each leaf, counted from that leaf.
MAX_QPLY = 4
# Search pruning (see _search). Module flags so tests and matches can compare.
NULL_MOVE = True
LATE_MOVE_REDUCTION = True
MAX_PLY = 64
SEARCH_VERSION = "pvs-lmr-null-v3"
# The deepest a search may be asked for, as the Rust core's MAX_DEPTH; searches stop
# by their node budget or time well before it.
MAX_DEPTH = 30
EVALUATION_VERSION = "variant-eval-v8"
# Bumped whenever Game Review's grading changes, so cached reviews are redone.
REVIEW_VERSION = 17
# Game Review grades a move once every move in the position has been searched
# REVIEW_DEPTH half-moves deep. On the Rust core, depth 4 took a median of
# ~14,000 positions and at most ~48,000 over 46 positions from 14 games, so this
# budget completes it, and a fixed amount of work grades the same on a slow or
# busy server as on a fast one. The time cap is a safety net only (on the Python
# search it stops depth 4 early, and the grade comes from depth 2 or 3).
REVIEW_DEPTH = 4
REVIEW_NODES = 120_000
# The position after the move: its search scores the played move (when it is not one
# of the REVIEW_LINES best) and gives the evaluation shown with it. One half-move
# shallower than REVIEW_DEPTH, so the played move is judged as deep as the best one.
AFTER_DEPTH, AFTER_NODES = 3, 120_000
# Game Review searches the best REVIEW_LINES moves exactly, not every move: grading
# needs only the best move, the runner-up (for Great and Brilliant) and the move
# played, which the search after it scores. Scoring every move cost 6 to 20 times
# as much at the same depth.
REVIEW_LINES = 2
REVIEW_SECONDS = 6.0
# A move that gives up material is looked at deeper before it is graded: two
# half-moves often stop right after the material goes, before the payoff.
SACRIFICE_MIN = 200          # material given up, in centipawns, to count
DEEP_DEPTH = 6               # at most ~370,000 positions measured on the Rust core
DEEP_NODES = 800_000
# A second, deeper pass that a player's browser runs after the first (the server
# never does): REVIEW_DEPTH, REVIEW_NODES, AFTER_DEPTH, AFTER_NODES, DEEP_DEPTH,
# DEEP_NODES, SACRIFICE_MIN, in that order. Seven half-moves ahead: against a review
# eight deep, over 1,354 moves of 16 games, it gave the same grade 72% of the time
# (63% at five ahead), caught 73% of mistakes and blunders (53%) with fewer false
# alarms (21, 26). About 19 s a game on one server core (five ahead: 4.6 s), about
# 7x the first pass; the browser shares it out between up to 4 workers. Timed in
# Chrome on an 8-core Mac (4 workers, 4 of those games): first pass 1.2 s a game,
# this one 14 s, each worker's memory peaking at 21 to 38 MB.
REFINED_REVIEW = (7, 5_000_000, 6, 5_000_000, 9, 20_000_000, 200)
# A third pass, in the browser after the second, nine half-moves ahead, in the same
# form, over only the moves most likely to be graded wrong (FINAL_REVIEW_GRADES in
# the second pass, or Mistake or Blunder in the first): about 17% of moves. Against a
# review ten deep, over 1,354 moves of 16 games, it raised the mistakes and blunders
# caught from 84 of 140 to 97 and cut false alarms from 28 to 20, for about 21 s more
# a game on one server core (nine ahead on every move: 108 caught, ~120 s a game).
# In Chrome, as above: 17 s more a game (eight ahead: 8.5 s, but 90 caught, 23 false
# alarms). The moves it picks are the hardest to search, so it costs more than its
# share of moves suggests.
FINAL_REVIEW = (9, 40_000_000, 8, 40_000_000, 10, 60_000_000, 200)
FINAL_REVIEW_GRADES = ("inaccuracy", "mistake", "blunder", "great", "brilliant")
# Brilliant needs the sacrifice confirmed at least this deep. The first pass's depth-6
# check passed some sacrifices a deeper search refutes, so only the deeper second pass
# (REFINED_REVIEW) awards it; until then the move keeps its plain grade.
BRILLIANT_DEPTH = 7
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
    # (square, previous code, previous placement code) for every square whose
    # codes changed.
    square_codes: List[Tuple[int, int, int]]
    board_hash: int
    place_hash: int
    null: bool = False


def _rule_snapshot(rules, pieces: Iterable[Piece]) -> dict:
    """Copy rule state for unmake without a deepcopy.

    Rule state is counters, squares and references to live pieces (Colombia's
    El Dorado piece, Australia's poisoned pieces), which unmake restores in place.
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


# Zobrist codes, drawn lazily per (square, piece fields). In-process only, like
# Python's own hash: use :func:`_hash_position` for anything stored elsewhere.
_ZOBRIST: Dict[tuple, int] = {}
_ZOBRIST_RNG = random.Random(0x5EA7C4)
# Rule attributes fixed for the whole game; the countries are keyed separately.
_STATIC_RULE_FIELDS = frozenset(("color", "country"))


def _piece_code(square: int, piece: Optional[Piece]) -> int:
    if piece is None:
        return 0
    fields = (square, piece.type, piece.color, piece.has_moved, piece.id)
    code = _ZOBRIST.get(fields)
    if code is None:
        code = _ZOBRIST[fields] = _ZOBRIST_RNG.getrandbits(64)
    return code


def _place_code(square: int, color: str, kind: str, moved: bool) -> int:
    """Code for one entry of a repetition key's ``pieces`` (no piece ids)."""
    fields = ("placement", square, color, kind, moved)
    code = _ZOBRIST.get(fields)
    if code is None:
        code = _ZOBRIST[fields] = _ZOBRIST_RNG.getrandbits(64)
    return code


def _piece_place_code(square: int, piece: Optional[Piece]) -> int:
    if piece is None:
        return 0
    return _place_code(square, piece.color.value, piece.type.value, bool(piece.has_moved))


def _turn_code(turn: str) -> int:
    return _place_code(-1, turn, "", False)


def _square_codes(engine: GameEngine) -> List[int]:
    grid = engine.board.board
    return [_piece_code(rank * 8 + file, grid[rank][file]) for rank in range(8) for file in range(8)]


def _rule_key(rules) -> tuple:
    state = rules.__dict__
    if len(state) <= len(_STATIC_RULE_FIELDS):
        return ()
    return tuple(sorted((name, _freeze(value)) for name, value in state.items()
                        if name not in _STATIC_RULE_FIELDS))


def _state_hash(engine: GameEngine) -> int:
    """Everything besides piece placement: side to move, en passant, rule state."""
    ep = engine.board.en_passant_target
    return hash((engine.white_country, engine.black_country, engine.current_player,
                 (ep.file, ep.rank) if ep else None,
                 _rule_key(engine.white_rules), _rule_key(engine.black_rules)))


def _search_key(engine: GameEngine) -> int:
    """Fast in-process identity for the transposition table and repetition.

    Computed from scratch here; :class:`SearchPosition` keeps the same value up
    to date incrementally. Not stable across processes: use
    :func:`_hash_position` for anything stored outside this process.
    """
    board_hash = 0
    for code in _square_codes(engine):
        board_hash ^= code
    return board_hash ^ _state_hash(engine)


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
    rules.after_move(engine.board)
    opponent.after_move(engine.board)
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

    def __init__(self, source: GameEngine, profile: Optional["EvalProfile"] = None):
        self.profile = profile or PLAY
        # One boundary copy isolates analysis from gameplay. No recursive node
        # performs an engine deepcopy.
        self.engine = GameEngine.from_persistence_dict(source.to_persistence_dict())
        self.codes = _square_codes(self.engine)
        self.board_hash = 0
        for code in self.codes:
            self.board_hash ^= code
        grid = self.engine.board.board
        self.place_codes = [_piece_place_code(square, grid[square >> 3][square & 7])
                            for square in range(64)]
        self.place_hash = 0
        for code in self.place_codes:
            self.place_hash ^= code
        self.hash = self.board_hash ^ _state_hash(self.engine)
        self.stack: List[UndoState] = []
        # Positions the real game has already reached. Steering back into one
        # lets the opponent claim a threefold repetition, so search scores it
        # as a draw.
        self.history = frozenset(getattr(self.engine, "position_counts", {}) or ())
        # Cheap pre-check so most nodes never build the full repetition key:
        # the placement part of each key, hashed like ``place_hash``.
        self.history_placements = set()
        for key in self.history:
            try:
                data = json.loads(key)
                code = _turn_code(data["turn"])
                for color, kind, square, moved in data["pieces"]:
                    where = Position.from_notation(square)
                    code ^= _place_code(where.rank * 8 + where.file, color, kind, bool(moved))
                self.history_placements.add(code)
            except (ValueError, KeyError, TypeError, IndexError):
                self.history_placements = None  # unknown key format: always check fully
                break
        self.reversible: List[bool] = []

    def moves(self) -> List[Move]:
        moves: List[Move] = []
        for piece in self.engine.board.get_all_pieces(self.engine.current_player):
            moves.extend(self.engine.get_effective_legal_moves(piece))
        return moves

    def make(self, move: Move) -> None:
        board = self.engine.board
        self.reversible.append(_is_reversible(board, move))
        grid = [row[:] for row in board.board]
        # Positions are never mutated in place (moves assign a new one), so
        # keeping the reference is an exact snapshot.
        fields = [(p, p.type, p.color, p.position, p.has_moved, p.id)
                  for row in grid for p in row if p is not None]
        pieces = [f[0] for f in fields]
        undo = UndoState(
            grid=grid,
            piece_fields=fields,
            white_rules=_rule_snapshot(self.engine.white_rules, pieces),
            black_rules=_rule_snapshot(self.engine.black_rules, pieces),
            en_passant=board.en_passant_target,
            current_player=self.engine.current_player,
            game_over=self.engine.game_over,
            winner=self.engine.winner,
            termination_reason=self.engine.termination_reason,
            position_hash=self.hash,
            square_codes=[],
            board_hash=self.board_hash,
            place_hash=self.place_hash,
        )
        self.stack.append(undo)
        _apply_search_move(self.engine, move)
        self._rehash(undo)

    def _rehash(self, undo: UndoState) -> None:
        """Update the Zobrist board hash for the squares the move touched.

        A square is touched when its occupant changed, or when the piece on it
        changed in place (a promotion, Ndongo's queen becoming its king).
        """
        now = self.engine.board.board
        before = undo.grid
        dirty = set()
        for rank in range(8):
            old_row, new_row = before[rank], now[rank]
            for file in range(8):
                if old_row[file] is not new_row[file]:
                    dirty.add(rank * 8 + file)
        for piece, kind, color, position, moved, piece_id in undo.piece_fields:
            if (piece.type is not kind or piece.color is not color or piece.has_moved != moved
                    or piece.id != piece_id or piece.position is not position):
                dirty.add(position.rank * 8 + position.file)
                dirty.add(piece.position.rank * 8 + piece.position.file)
        codes, place_codes = self.codes, self.place_codes
        board_hash, place_hash, changed = self.board_hash, self.place_hash, undo.square_codes
        for square in dirty:
            if 0 <= square < 64:
                piece = now[square >> 3][square & 7]
                code = _piece_code(square, piece)
                place = _piece_place_code(square, piece)
                if code != codes[square] or place != place_codes[square]:
                    changed.append((square, codes[square], place_codes[square]))
                    board_hash ^= codes[square] ^ code
                    place_hash ^= place_codes[square] ^ place
                    codes[square] = code
                    place_codes[square] = place
        self.board_hash = board_hash
        self.place_hash = place_hash
        self.hash = board_hash ^ _state_hash(self.engine)

    def make_null(self) -> None:
        """Pass the turn (null-move pruning). Nothing else changes."""
        engine = self.engine
        self.reversible.append(False)  # a repetition walk must not cross a pass
        self.stack.append(UndoState(
            grid=None, piece_fields=[], white_rules={}, black_rules={},
            en_passant=engine.board.en_passant_target, current_player=engine.current_player,
            game_over=engine.game_over, winner=engine.winner,
            termination_reason=engine.termination_reason, position_hash=self.hash,
            square_codes=[], board_hash=self.board_hash, place_hash=self.place_hash, null=True,
        ))
        engine.board.en_passant_target = None
        engine.current_player = Color.BLACK if engine.current_player == Color.WHITE else Color.WHITE
        self.hash = self.board_hash ^ _state_hash(engine)

    def unmake(self) -> None:
        undo = self.stack.pop()
        self.reversible.pop()
        if undo.null:
            self.engine.board.en_passant_target = undo.en_passant
            self.engine.current_player = undo.current_player
            self.hash = undo.position_hash
            return
        for piece, kind, color, position, moved, piece_id in undo.piece_fields:
            piece.type, piece.color, piece.position = kind, color, position
            piece.has_moved, piece.id = moved, piece_id
        self.engine.board.board = undo.grid  # the snapshot is used only here
        self.engine.board.en_passant_target = undo.en_passant
        self.engine.white_rules.__dict__.clear()
        self.engine.white_rules.__dict__.update(undo.white_rules)
        self.engine.black_rules.__dict__.clear()
        self.engine.black_rules.__dict__.update(undo.black_rules)
        self.engine.current_player = undo.current_player
        self.engine.game_over, self.engine.winner = undo.game_over, undo.winner
        self.engine.termination_reason = undo.termination_reason
        self.hash = undo.position_hash
        self.board_hash = undo.board_hash
        self.place_hash = undo.place_hash
        for square, code, place in undo.square_codes:
            self.codes[square] = code
            self.place_codes[square] = place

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
                    and self.place_hash ^ _turn_code(self.engine.current_player.value)
                    not in self.history_placements):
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


class EvalProfile:
    """One way of evaluating positions, with its own transposition table so
    scores from different evaluations never mix."""

    def __init__(self, name: str, values=None, bonus=None, terms=None):
        self.name = name
        self.values = values or {}
        self.bonus = bonus or {}
        # Weights of the judge-only terms (_judge_terms), or None.
        self.terms = terms
        self.tables = {country: {kind: _square_values(kind, self.values.get(country, {}).get(kind))
                                 for kind in PieceType} for country in Country}
        self.tt = TranspositionTable()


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
    # Stop after this many nodes (search plus quiescence); None means no cap.
    node_limit: Optional[int] = None
    # Quiet moves that caused a cutoff: two per ply, and a score per
    # (side, from, to) across the whole search.
    killers: List[List[Optional[tuple]]] = field(
        default_factory=lambda: [[None, None] for _ in range(MAX_PLY + 1)])
    history: Dict[tuple, int] = field(default_factory=dict)

    def tick(self, ply: int) -> None:
        self.nodes += 1
        self.selective_depth = max(self.selective_depth, ply)
        if self.nodes & 255 == 0 and (time.monotonic() >= self.deadline or (self.cancel and self.cancel.is_set())
                                      or (self.node_limit is not None and self.nodes >= self.node_limit)):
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


def _square_values(kind: PieceType, value: Optional[int] = None) -> List[int]:
    """Material plus centralisation for ``kind`` on each square (rank * 8 + file)."""
    weight = 5 if kind in (PieceType.KNIGHT, PieceType.BISHOP) else 2
    value = MATERIAL[kind] if value is None else value
    return [value + int((7 - (abs(file - 3.5) + abs(rank - 3.5))) * weight)
            for rank in range(8) for file in range(8)]


# Per-country evaluation, fitted to 4,200 Medium-vs-Medium games on the current
# setups (every ordered pairing, 20 each; Texel-style logistic fit; see
# docs/EVALUATION_TUNING.md).
# JUDGE_* drive the "judge" profile, used where the engine says how a position
# stands (Game Review, Position Studio, the evaluation bar); bots choose moves
# with the "play" profile. Values are centipawns per piece where a country's
# rules make a piece worth more or less than the standard one; the army
# constant is chiefly the worth of a royal piece that moves unusually.
JUDGE_VALUES: Dict[Country, Dict[PieceType, int]] = {
    Country.USA: {PieceType.PAWN: 223, PieceType.BISHOP: 348, PieceType.ROOK: 666, PieceType.QUEEN: 911},
    Country.UK: {PieceType.PAWN: 196, PieceType.KNIGHT: 289, PieceType.BISHOP: 367, PieceType.ROOK: 782},
    Country.FRANCE: {PieceType.PAWN: 121, PieceType.KNIGHT: 149, PieceType.BISHOP: 246, PieceType.ROOK: 636, PieceType.QUEEN: 665},
    Country.GERMANY: {PieceType.PAWN: 140, PieceType.BISHOP: 286, PieceType.ROOK: 488, PieceType.QUEEN: 992},
    Country.RUSSIA: {PieceType.PAWN: 116, PieceType.KNIGHT: 343, PieceType.BISHOP: 246, PieceType.ROOK: 378, PieceType.QUEEN: 1302},
    Country.INDIA: {PieceType.PAWN: 118, PieceType.KNIGHT: 451, PieceType.ROOK: 443, PieceType.QUEEN: 942},
    Country.VATICAN_CITY: {PieceType.PAWN: 221, PieceType.BISHOP: 165, PieceType.ROOK: 623, PieceType.QUEEN: 947},
    Country.SAUDI_ARABIA: {PieceType.PAWN: 74, PieceType.KNIGHT: 358, PieceType.BISHOP: 459, PieceType.QUEEN: 995},
    Country.JEFF: {PieceType.KNIGHT: 371, PieceType.BISHOP: 304, PieceType.QUEEN: 969},
    Country.JAPAN: {PieceType.PAWN: 157, PieceType.BISHOP: 414, PieceType.QUEEN: 975},
    Country.NDONGO: {PieceType.PAWN: 130, PieceType.BISHOP: 276, PieceType.ROOK: 370, PieceType.QUEEN: 831, PieceType.KING: -199},
    Country.AUSTRALIA: {PieceType.KNIGHT: 273, PieceType.BISHOP: 360, PieceType.ROOK: 543, PieceType.QUEEN: 1009},
    Country.MEXICO: {PieceType.PAWN: 34, PieceType.KNIGHT: 357, PieceType.BISHOP: 406, PieceType.ROOK: 607, PieceType.QUEEN: 1126},
    Country.COLOMBIA: {PieceType.PAWN: 129, PieceType.KNIGHT: 252, PieceType.BISHOP: 238, PieceType.ROOK: 383, PieceType.QUEEN: 963},
}
JUDGE_BONUS: Dict[Country, int] = {
    Country.USA: -10,
    Country.UK: 912,
    Country.FRANCE: 614,
    Country.GERMANY: -137,
    Country.RUSSIA: -291,
    Country.INDIA: -177,
    Country.VATICAN_CITY: 463,
    Country.SAUDI_ARABIA: -139,
    Country.JEFF: -208,
    Country.JAPAN: -433,
    Country.NDONGO: -246,
    Country.AUSTRALIA: -18,
    Country.MEXICO: -178,
    Country.COLOMBIA: -110,
}
# Judge-only terms (_judge_terms), fitted on 6,300 Medium-vs-Medium games: centipawns
# per square the UK, French or Vatican royal piece can reach, in full only once the
# pieces are traded down (none while the board is full: see _judge_terms); per exploding capture
# whose blast would take the enemy royal piece; and per 100 centipawns of the best
# exploding capture's gain, for either side and again for the side to move.
JUDGE_TERMS = {"royal_mobility": 27, "royal_danger": 122, "threat": 30, "threat_to_move": 40}
PLAY = EvalProfile("play")
JUDGE = EvalProfile("judge", JUDGE_VALUES, JUDGE_BONUS, JUDGE_TERMS)
_TT = PLAY.tt


def piece_value(country: Country, kind: PieceType, judge: bool = False) -> int:
    """A piece's worth to the evaluation for its country, in centipawns."""
    return (JUDGE_VALUES.get(country, {}) if judge else {}).get(kind, MATERIAL[kind])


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
    white = Color.WHITE
    profile = position.profile
    white_table = profile.tables[engine.white_country]
    black_table = profile.tables[engine.black_country]
    total += profile.bonus.get(engine.white_country, 0) - profile.bonus.get(engine.black_country, 0)
    for row in engine.board.board:
        for piece in row:
            if piece is not None:
                position = piece.position
                if piece.color is white:
                    total += white_table[piece.type][position.rank * 8 + position.file]
                else:
                    total -= black_table[piece.type][position.rank * 8 + position.file]
    for color, sign in ((Color.WHITE, 1), (Color.BLACK, -1)):
        rules = engine.white_rules if color == Color.WHITE else engine.black_rules
        # Variant liabilities/progress which ordinary material misses.
        if hasattr(rules, "poisoned"):
            total -= sign * 90 * len(rules.poisoned)
        if hasattr(rules, "cartel_boss") and rules.cartel_boss is not None:
            distance = abs(rules.cartel_boss.position.rank - rules.target_square.rank) if rules.target_square else 7
            total += sign * (180 - distance * 18)
        if hasattr(rules, "queen_removed") and not rules.queen_removed:
            remaining = max(0, rules.queen_killed_at_move - rules.move_count)
            total -= sign * max(0, 180 - remaining * 12)
    if profile.terms:
        total += _judge_terms(engine, profile.terms)
    return total


# ---- judge-only terms ---------------------------------------------------------------
# Threats a static count of material misses: exploding captures (German knights, Saudi
# and Japanese bishops, Jeff's queen) and how freely the UK, French and Vatican royal
# pieces move. They predict results better (docs/EVALUATION_TUNING.md) but are not used
# for play, where such terms lost games. Mirrored by `judge_terms` in engine-rs/src/search.rs.

_TERM_VALUE = {"p": 100, "n": 320, "b": 335, "r": 510, "q": 930, "k": 0}
_KNIGHT_STEPS = ((1, 2), (2, 1), (-1, 2), (-2, 1), (1, -2), (2, -1), (-1, -2), (-2, -1))
_DIAGONALS = ((1, 1), (1, -1), (-1, 1), (-1, -1))
_LINES = ((1, 0), (-1, 0), (0, 1), (0, -1))
# Piece letter, how it moves, blast radius, whether the blast takes its own side too.
_EXPLODERS = {Country.GERMANY: ("n", "knight", 1, False), Country.SAUDI_ARABIA: ("b", "diagonal", 1, False),
              Country.JAPAN: ("b", "diagonal", 1, False), Country.JEFF: ("q", "line", 2, True)}
# Pieces a lone attacker cannot take: not counted as targets.
_PROTECTED = {Country.USA: "r", Country.INDIA: "n"}
_LETTER = {PieceType.PAWN: "p", PieceType.KNIGHT: "n", PieceType.BISHOP: "b", PieceType.ROOK: "r",
           PieceType.QUEEN: "q", PieceType.KING: "k"}


def _king_square(board, white: bool) -> int:
    """The king's square, or -1. Ndongo's two queens are not counted: losing one only
    makes the other its king."""
    for square, cell in enumerate(board):
        if cell and cell[0] == white and cell[1] == "k":
            return square
    return -1


def _explosions(board, white: bool, country: Country, enemy: Country) -> Tuple[int, int]:
    """The best gain of one exploding capture (centipawns, at least 0) and how many
    exploding captures would take the enemy king."""
    letter, kind, radius, own_too = _EXPLODERS[country]
    royal = _king_square(board, not white)
    protected = _PROTECTED.get(enemy)
    best = danger = 0
    for square, cell in enumerate(board):
        if not cell or cell[0] != white or cell[1] != letter:
            continue
        f, r = square % 8, square // 8
        targets = []
        if kind == "knight":
            targets = [(f + a) + (r + b) * 8 for a, b in _KNIGHT_STEPS if 0 <= f + a < 8 and 0 <= r + b < 8]
        else:
            for a, b in (_DIAGONALS if kind == "diagonal" else _LINES):
                x, y = f + a, r + b
                while 0 <= x < 8 and 0 <= y < 8:
                    targets.append(x + y * 8)
                    if board[x + y * 8]:
                        break
                    x += a; y += b
        for target in targets:
            victim = board[target]
            if not victim or victim[0] == white or victim[1] == protected:
                continue
            gain, kills = -_TERM_VALUE[letter], False
            tf, tr = target % 8, target // 8
            for u in range(max(0, tf - radius), min(7, tf + radius) + 1):
                for v in range(max(0, tr - radius), min(7, tr + radius) + 1):
                    near = board[u + v * 8]
                    if not near or u + v * 8 == square:
                        continue
                    if near[0] != white:
                        gain += _TERM_VALUE[near[1]]
                        kills = kills or u + v * 8 == royal
                    elif own_too:
                        gain -= _TERM_VALUE[near[1]]
            best = max(best, gain)
            danger += kills
    return best, danger


def _royal_mobility(board, white: bool, country: Country) -> int:
    """Squares the UK, French or Vatican royal piece can move to (empty or enemy)."""
    square = _king_square(board, white)
    if square < 0:
        return 0
    f, r = square % 8, square // 8
    free = lambda x, y: 0 <= x < 8 and 0 <= y < 8 and not (board[x + y * 8] and board[x + y * 8][0] == white)
    reach = set()
    for a, b in _DIAGONALS + _LINES:
        if country == Country.UK:
            x, y = f + a, r + b
            while free(x, y):
                reach.add(x + y * 8)
                if board[x + y * 8]:
                    break
                x += a; y += b
        else:
            if free(f + a, r + b):
                reach.add(f + a + (r + b) * 8)
            if country == Country.VATICAN_CITY and free(f + 2 * a, r + 2 * b) and not board[f + a + (r + b) * 8]:
                reach.add(f + 2 * a + (r + 2 * b) * 8)
    if country == Country.FRANCE:
        reach.update(f + a + (r + b) * 8 for a, b in _KNIGHT_STEPS if free(f + a, r + b))
    return len(reach)


def _judge_terms(engine: GameEngine, weights: Dict[str, int]) -> int:
    board: List[Optional[Tuple[bool, str]]] = [None] * 64
    for row in engine.board.board:
        for piece in row:
            if piece is not None:
                board[piece.position.rank * 8 + piece.position.file] = (piece.color == Color.WHITE, _LETTER[piece.type])
    countries = {True: engine.white_country, False: engine.black_country}
    total, threat, royal = 0, 0, 0
    for white, sign in ((True, 1), (False, -1)):
        country, enemy = countries[white], countries[not white]
        if country in _EXPLODERS:
            gain, danger = _explosions(board, white, country, enemy)
            total += sign * weights["royal_danger"] * danger
            threat += sign * weights["threat"] * gain
            if white == (engine.current_player == Color.WHITE):
                threat += sign * weights["threat_to_move"] * gain
        if country in (Country.UK, Country.FRANCE, Country.VATICAN_CITY):
            royal += sign * weights["royal_mobility"] * _royal_mobility(board, white, country)
    # A free king is worth something once the pieces come off, nothing while the board is
    # full: scaled from none at the opening's material to all of it at the endgame's.
    non_pawn = sum(MATERIAL[piece.type] for color in (Color.WHITE, Color.BLACK)
                   for piece in engine.board.get_all_pieces(color) if piece.type != PieceType.PAWN)
    span = OPENING_MATERIAL - ENDGAME_MATERIAL
    royal *= max(0, min(span, OPENING_MATERIAL - non_pawn))
    # Each divided once, rounding toward zero as Rust does.
    trunc = lambda value, by: value // by if value >= 0 else -(-value // by)
    return total + trunc(royal, span) + trunc(threat, 100)


def _ordered(position: SearchPosition, moves: List[Move], tt_move=None,
             killers=(), history: Optional[Dict[tuple, int]] = None) -> List[Move]:
    board = position.engine.board
    white = position.engine.current_player == Color.WHITE
    def priority(move: Move) -> int:
        key = _move_key(move)
        if tt_move and key == tt_move:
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
        if score < 17_000:
            if key in killers:
                score += 16_000 if key == killers[0] else 15_000
            elif history:
                score += min(14_000, history.get((white, key[0], key[1]), 0))
        return score
    return sorted(moves, key=priority, reverse=True)


def _is_quiet(board, move: Move) -> bool:
    return not (move.is_capture or move.is_en_passant or move.promotion_to or move.is_explosion
                or move.is_castle or board.get_piece(move.to_pos) is not None)


def _can_pass(position: SearchPosition) -> bool:
    """Null-move pruning is unsafe when only pawns and the royal piece are
    left (zugzwang is common there)."""
    color = position.engine.current_player
    return any(piece is not None and piece.color is color
               and piece.type is not PieceType.PAWN and piece.type is not PieceType.KING
               for row in position.engine.board.board for piece in row)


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
            ctx: Context, ply: int = 0, allow_null: bool = True) -> Tuple[int, List[Move]]:
    """Minimax alpha-beta (White maximises) with principal-variation search,
    late-move reductions and null-move pruning.

    Scores are exact inside (alpha, beta) and bounds outside it, so callers may
    pass a zero-width window: (alpha, alpha + 1) to ask "can White beat alpha?"
    or (beta - 1, beta) to ask "can Black get below beta?".
    """
    ctx.tick(ply)
    if position.engine.game_over:
        return _terminal_score(position, ply), []
    if ply > 0 and position.is_repetition():
        return 0, []
    if depth <= 0 or ply >= MAX_PLY:
        return _quiescence(position, alpha, beta, ctx, ply)
    original_alpha, original_beta = alpha, beta
    entry = position.profile.tt.get(position.hash)
    if entry and entry.depth >= depth:
        ctx.tt_hits += 1
        stored = _from_tt(entry.score, ply)
        if entry.bound == "exact": return stored, []
        if entry.bound == "lower": alpha = max(alpha, stored)
        elif entry.bound == "upper": beta = min(beta, stored)
        if alpha >= beta: return stored, []
    maximizing = position.engine.current_player == Color.WHITE

    # Null move: if passing still leaves the side to move beyond the window,
    # a real move would too. There is no check rule (royal pieces are simply
    # captured), so passing while attacked just fails and costs a small search.
    if (NULL_MOVE and allow_null and ply > 0 and depth >= 3
            and -MATE_BOUND < alpha and beta < MATE_BOUND and _can_pass(position)):
        static = _evaluate(position)
        if (static >= beta) if maximizing else (static <= alpha):
            reduction = 3 if depth >= 6 else 2
            position.make_null()
            try:
                if maximizing:
                    score, _ = _search(position, depth - 1 - reduction, beta - 1, beta, ctx, ply + 1, False)
                else:
                    score, _ = _search(position, depth - 1 - reduction, alpha, alpha + 1, ctx, ply + 1, False)
            finally:
                position.unmake()
            if maximizing and score >= beta:
                return beta, []
            if not maximizing and score <= alpha:
                return alpha, []

    killers = ctx.killers[ply]
    moves = _ordered(position, position.moves(), entry.best if entry else None,
                     killers, ctx.history)
    if not moves:
        # The game rules end a position without legal moves as a draw.
        return 0, []
    board = position.engine.board
    best = -INF if maximizing else INF
    best_move, best_line = None, []
    for index, move in enumerate(moves):
        quiet = _is_quiet(board, move)
        position.make(move)
        try:
            if index == 0:
                score, child = _search(position, depth - 1, alpha, beta, ctx, ply + 1)
            else:
                reduction = 0
                if (LATE_MOVE_REDUCTION and depth >= 3 and index >= 3 and quiet
                        and _move_key(move) not in killers):
                    reduction = 1 if index < 8 or depth < 5 else 2
                window = (alpha, alpha + 1) if maximizing else (beta - 1, beta)
                score, child = _search(position, depth - 1 - reduction, *window, ctx, ply + 1)
                improves = score > alpha if maximizing else score < beta
                beyond = score >= beta if maximizing else score <= alpha
                if improves and (reduction or not beyond):
                    # Better than the first move so far: get its exact score.
                    score, child = _search(position, depth - 1, alpha, beta, ctx, ply + 1)
        finally:
            position.unmake()
        if (maximizing and score > best) or (not maximizing and score < best):
            best, best_move, best_line = score, move, [move] + child
        if maximizing: alpha = max(alpha, best)
        else: beta = min(beta, best)
        if alpha >= beta:
            ctx.cutoffs += 1
            if quiet:
                key = _move_key(move)
                if key != killers[0]:
                    killers[1], killers[0] = killers[0], key
                side = (maximizing, key[0], key[1])
                ctx.history[side] = ctx.history.get(side, 0) + depth * depth
            break
    bound = "upper" if best <= original_alpha else "lower" if best >= original_beta else "exact"
    position.profile.tt.put(TTEntry(position.hash, depth, _to_tt(best, ply), bound,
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
                     exact_roots: bool = False, max_nodes: Optional[int] = None,
                     judge: bool = False) -> dict:
    """Iterative-deepening MultiPV analysis; publishes completed iterations only.

    Root moves that cannot reach the top ``multipv`` lines are refuted with a
    narrow window and left out of ``root_scores``. ``exact_roots`` scores every
    root move exactly, for callers that grade moves outside the top lines.
    ``max_nodes`` caps the work as well as the time, so a bot plays the same
    on a fast or a busy machine. ``judge`` evaluates with the fitted
    per-country profile used to say how a position stands (Review, Studio);
    bots leave it off.
    """
    started = time.monotonic()
    profile = JUDGE if judge else PLAY
    position = SearchPosition(engine, profile)
    requested = max(1, min(max_depth, MAX_DEPTH))
    line_count = max(1, min(multipv, 5))
    cache_key = (position.hash, _history_digest(position.engine), requested, line_count,
                 exact_roots, max_nodes, profile.name)
    with _CACHE_LOCK:
        cached = _CACHE.get(cache_key)
    if cached:
        return {**cached, "cache_hit": True, "elapsed_ms": 0}
    if engine_core.wanted(judge):
        # The Rust core runs this same search much faster; None means it is
        # unavailable and the Python search below runs instead.
        result = engine_core.analyze(engine, requested, time_limit, line_count, exact_roots, max_nodes, judge)
        if result is not None:
            if result["completed_depth"] == requested:
                with _CACHE_LOCK:
                    if len(_CACHE) >= 512: _CACHE.pop(next(iter(_CACHE)))
                    _CACHE[cache_key] = result
            return result
    ctx = Context(started + max(.15, min(time_limit, 15.0)), cancel_event, profile.tt.new_search(),
                  node_limit=max_nodes)
    roots = position.moves()
    maximizing = engine.current_player == Color.WHITE
    tt = profile.tt.get(position.hash)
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
    position = SearchPosition(engine.fresh_replay())
    for done, (recorded, _) in enumerate(engine.move_history[:ply], 1):
        move = _match_recorded(position.moves(), recorded)
        if move is None: raise ValueError("Stored game cannot be replayed under its variant rules")
        position.make(move)
        if position.engine.apply_cartel_choices(done):
            position = SearchPosition(position.engine)
    return GameEngine.from_persistence_dict(position.engine.to_persistence_dict())


def review_game(engine: GameEngine) -> dict:
    """Grade every move, using the same search and score semantics as Studio."""
    return {"analyses": review_moves(engine, 0, len(engine.move_history)),
            "calibration": "reversible-search-v1",
            "search_version": SEARCH_VERSION, "evaluation_version": EVALUATION_VERSION}


def review_moves(engine: GameEngine, start: int, stop: int) -> list:
    """Analyses for moves ``start`` to ``stop - 1`` of a game, one per move.

    Starting at 0 also gives the start position's analysis first, so a whole
    game yields one more analysis than it has moves. Callers can review a game
    a few moves at a time and join the lists.
    """
    replay = engine.fresh_replay()
    for done, (recorded, _) in enumerate(engine.move_history[:start], 1):
        move = _match_recorded((m for p in replay.board.get_all_pieces(replay.current_player)
                                for m in replay.get_effective_legal_moves(p)), recorded)
        if move is None:
            return []
        _apply_search_move(replay, move)
        replay.apply_cartel_choices(done)
    analyses = []
    previous: Optional[Move] = None
    for done, (recorded, _) in enumerate(engine.move_history[start:stop], start + 1):
        actual = _match_recorded((m for p in replay.board.get_all_pieces(replay.current_player)
                                  for m in replay.get_effective_legal_moves(p)), recorded)
        if actual is None:
            if start == 0 and not analyses:
                analyses.append(analyze_position(replay, REVIEW_DEPTH, REVIEW_SECONDS, multipv=REVIEW_LINES,
                                                 max_nodes=REVIEW_NODES, judge=True))
            break
        if previous is None and start > 0:
            previous = engine.move_history[start - 1][0]
        before, after = grade_move(replay, actual, previous)
        replay.apply_cartel_choices(done)
        if start == 0 and not analyses:
            analyses.append(before)
        analyses.append(after)
        previous = actual
    return analyses


def _material(engine: GameEngine, color: Color) -> int:
    total = 0
    for row in engine.board.board:
        for piece in row:
            if piece is not None:
                value = MATERIAL.get(piece.type, 0)
                total += value if piece.color == color else -value
    return total


def _material_after_captures(position: SearchPosition, color: Color, alpha: int, beta: int,
                             budget: List[int], qply: int = 0) -> int:
    """Material in ``color``'s view once the side to move has made the captures
    that pay it best. Either side may stop capturing; only material counts.
    Alpha-beta over captures, best captures first, so a busy position is
    settled long before ``budget`` (a safety cap) runs out."""
    engine = position.engine
    if engine.game_over:
        return (20_000 if engine.winner == color else -20_000 if engine.winner else
                _material(engine, color))
    stand = _material(engine, color)
    if qply >= 8 or budget[0] <= 0:
        return stand
    mine = engine.current_player == color
    if mine:
        if stand >= beta: return stand
        alpha = max(alpha, stand)
    else:
        if stand <= alpha: return stand
        beta = min(beta, stand)
    best = stand
    captures = [m for m in position.moves()
                if m.is_capture or m.is_en_passant or m.is_explosion or m.promotion_to]
    for move in _ordered(position, captures):
        budget[0] -= 1
        position.make(move)
        try:
            value = _material_after_captures(position, color, alpha, beta, budget, qply + 1)
        finally:
            position.unmake()
        if mine:
            best = max(best, value); alpha = max(alpha, best)
        else:
            best = min(best, value); beta = min(beta, best)
        if alpha >= beta:
            break
    return best


def least_given_up(engine: GameEngine) -> int:
    """The least material any legal move hands the opponent: what is lost anyway."""
    return min((material_given_up(engine, m) for p in engine.board.get_all_pieces(engine.current_player)
                for m in engine.get_effective_legal_moves(p)), default=0)


def material_given_up(engine: GameEngine, move: Move) -> int:
    """How much material ``move`` hands the opponent if they simply take it, in centipawns."""
    mover = engine.current_player
    start = _material(engine, mover)
    position = SearchPosition(engine)
    position.make(move)
    return max(0, start - _material_after_captures(position, mover, -INF, INF, [5_000]))


# The winning chance players see: refitted on 6,300 Medium-vs-Medium games under the
# current rules with the v7 judge evaluation (log-loss is lowest at 1,350).
WIN_SCALE_CP = 1350
# Move grades measure the winning chance a move gives up, on the curve players see
# (win_chance), so a move's "outcome lost" is its "best outcome" minus its "after
# move". The bands were set so 520 graded moves from 21 live games keep the same
# overall mix of grades as on the steeper curve they were tuned on (600); slips in
# lopsided positions now count more, slips near equality a little less. Great's and
# Brilliant's tests (only good move, already won) still read that steeper curve.
GRADE_SCALE_CP = 600
GRADE_BANDS = ((.0131, "best"), (.0254, "excellent"), (.0489, "good"), (.0771, "inaccuracy"), (.1288, "mistake"))


def win_chance(score: int) -> float:
    """White's chance to win from an evaluation (White's view), as shown to players."""
    return .5 + .5 * math.tanh(score / WIN_SCALE_CP)


def _expected(score: int, color: Color) -> float:
    """The chance ``color`` scores from an evaluation (White's view), 0..1."""
    white = .5 + .5 * math.tanh(score / GRADE_SCALE_CP)
    return white if color == Color.WHITE else 1 - white


def _grade(regret: float) -> str:
    return next((name for limit, name in GRADE_BANDS if regret <= limit), "blunder")


def _regret(score_before: int, score_after: int, mover: Color) -> float:
    """The winning chance (win_chance) the mover gave up, 0..1."""
    lost = win_chance(score_before) - win_chance(score_after)
    return max(0.0, lost if mover == Color.WHITE else -lost)


def grade_move(replay: GameEngine, actual: Move, previous: Optional[Move] = None):
    """Analyse the position, grade ``actual`` in it and play it on ``replay``.

    Returns (analysis before the move, analysis after it with ``move_quality``).
    ``previous`` is the opponent's last move, used to tell a plain recapture
    from a hard-to-find move.
    """
    # A shallow result remains useful for navigation, but it is not
    # authoritative enough to call a tactical queen move "Best".
    before = analyze_position(replay, REVIEW_DEPTH, REVIEW_SECONDS, multipv=REVIEW_LINES,
                              max_nodes=REVIEW_NODES, judge=True)
    legal_count = sum(len(replay.get_effective_legal_moves(p)) for p in replay.board.get_all_pieces(replay.current_player))
    mover = replay.current_player
    before_engine = GameEngine.from_persistence_dict(replay.to_persistence_dict())
    in_book = opening_book.is_book_move(replay, actual)
    score_before = before["score"]
    expected_before = .5 + .5 * math.tanh(score_before / GRADE_SCALE_CP)
    best = before.get("best_move")
    same = bool(best and best["from"] == actual.from_pos.to_notation() and best["to"] == actual.to_pos.to_notation())
    # Searched moves promote to a queen by default, so a queen promotion is
    # scored under the bare squares; an under-promotion has no root score.
    promotion = actual.promotion_to if actual.promotion_to != PieceType.QUEEN else None
    actual_key = (actual.from_pos.to_notation() + actual.to_pos.to_notation() +
                  (promotion.value if promotion else ""))
    root_score = before.get("root_scores", {}).get(actual_key)
    _apply_search_move(replay, actual)
    after = dict(analyze_position(replay, AFTER_DEPTH, REVIEW_SECONDS, multipv=REVIEW_LINES, max_nodes=AFTER_NODES, judge=True))
    # A move outside the best lines is scored by the search after it, which looks
    # as far past the move as the search before it did past the best one.
    if root_score is None and after["completed_depth"] == REVIEW_DEPTH - 1 == AFTER_DEPTH:
        root_score = after["score"]
    # A search that did not finish gives no score: do not invent a blunder label
    # from evaluations at different horizons.
    actual_score = before["score"] if root_score is None else root_score
    score_after = actual_score
    actual_expected = .5 + .5 * math.tanh(actual_score / GRADE_SCALE_CP)
    regret = _regret(score_before, actual_score, mover)
    verified = before["completed_depth"] >= 2 and root_score is not None
    classification = ("pending" if not verified else "best" if same else _grade(regret))
    given_up = material_given_up(before_engine, actual) if verified else 0
    deep = False
    if given_up >= SACRIFICE_MIN:
        # A search can end just after the material goes, before what it
        # bought. Look deeper before calling the move bad.
        best_deep = analyze_position(before_engine, DEEP_DEPTH, REVIEW_SECONDS, multipv=1,
                                     max_nodes=DEEP_NODES, judge=True)
        actual_deep = analyze_position(replay, DEEP_DEPTH - 1, REVIEW_SECONDS, multipv=REVIEW_LINES,
                                       max_nodes=DEEP_NODES, judge=True)
        if (best_deep["completed_depth"] == DEEP_DEPTH and
                actual_deep["completed_depth"] == DEEP_DEPTH - 1):
            deep = True
            score_before, score_after = best_deep["score"], actual_deep["score"]
            expected_before = .5 + .5 * math.tanh(score_before / GRADE_SCALE_CP)
            actual_expected = .5 + .5 * math.tanh(score_after / GRADE_SCALE_CP)
            regret = _regret(score_before, score_after, mover)
            classification = _grade(regret)
            after = dict(actual_deep)  # its evaluation sees what the material bought
    mine_before = expected_before if mover == Color.WHITE else 1 - expected_before
    mine_after = actual_expected if mover == Color.WHITE else 1 - actual_expected
    # The best chance any other move kept: "already won" means another move
    # would have kept a decisive edge too, not that this one wins.
    others = max((_expected(score, mover) for key, score in before.get("root_scores", {}).items()
                  if key != actual_key), default=0.0)
    # A sacrifice is material this move gives up that another move would have
    # kept: when every move loses a piece, losing it is no sacrifice.
    sacrificed = given_up - least_given_up(before_engine) if given_up >= SACRIFICE_MIN else 0
    if (deep and DEEP_DEPTH >= BRILLIANT_DEPTH and classification in ("best", "excellent") and sacrificed >= SACRIFICE_MIN
            and others <= .85 and mine_after >= .4):
        # Gave up material, was still the best or nearly best move, and
        # neither was the game already won nor is it lost afterwards.
        classification = "brilliant"
    elif classification == "best" and _only_good_move(before, mover, mine_before, actual,
                                                     previous, before_engine, legal_count):
        classification = "great"
    if in_book:
        # A move from the opening book was searched far deeper than Review
        # can afford; its label says so instead of a shallower verdict.
        classification = "book"
    # Recommendation belongs to the position before the played move; the
    # displayed evaluation belongs to the resulting position.
    after["best_move"] = before.get("best_move")
    after["principal_variation"] = before.get("principal_variation", [])
    after["move_quality"] = {"classification": classification, "regret": round(regret, 4),
                             # Shown to players: the calibrated winning chance.
                             "expected_before": round(win_chance(score_before), 4),
                             "expected_after": round(win_chance(score_after), 4),
                             # The played move's score from the search that graded it
                             # (White's view): steadier than the shallower search after it.
                             "score_after_pawns": _present(score_after),
                             "material_given_up": given_up,
                             "confidence": ("high" if deep else "medium" if verified
                                            else "preliminary"),
                             "completed_depth": DEEP_DEPTH if deep else before["completed_depth"]}
    return before, after


def _capture_victim(move: Move) -> Position:
    """The square of the piece a capture takes (en passant takes the pawn beside)."""
    return Position(move.to_pos.file, move.from_pos.rank) if move.is_en_passant else move.to_pos


def is_recapture(engine: GameEngine, actual: Move, previous: Optional[Move]) -> bool:
    """Whether ``actual`` takes the piece that made the last capture.

    ``engine`` is the position before ``actual``. The capturer usually stands where
    it captured, but a USA pawn captures in place and an exploding capture can
    destroy it, so where it stands is looked up rather than assumed.
    """
    if previous is None or not previous.is_capture:
        return False
    enemy = Color.BLACK if engine.current_player == Color.WHITE else Color.WHITE
    capturer = None
    for square in (previous.to_pos, previous.from_pos):
        piece = engine.board.get_piece(square)
        if piece is not None and piece.color == enemy:
            capturer = square
            break
    if capturer is None:
        return False
    victim = engine.board.get_piece(_capture_victim(actual))
    return victim is not None and victim.color == enemy and _capture_victim(actual) == capturer


def under_attack(engine: GameEngine, square: Position) -> bool:
    """Whether the opponent of the side to move could take the piece on ``square`` now.

    With the real rules: a USA tank attacked once cannot be taken, a UK king's
    long slide can take, and so on.
    """
    enemy = Color.BLACK if engine.current_player == Color.WHITE else Color.WHITE
    return any(_capture_victim(m) == square
               for piece in engine.board.get_all_pieces(enemy)
               for m in engine.get_effective_legal_moves(piece))


def _only_good_move(before: dict, mover: Color, mine_before: float, actual: Move,
                    previous: Optional[Move], engine: GameEngine, legal_count: int) -> bool:
    """Whether every other move would have thrown away much of the game.

    Obvious only-moves do not count: recapturing what was just taken, and
    moving a piece that was under attack out of the way.
    """
    if not .15 <= mine_before <= .85:
        return False  # already decided either way
    chances = sorted((_expected(score, mover) for score in before.get("root_scores", {}).values()),
                     reverse=True)
    if legal_count < 3 or len(chances) < 2 or chances[0] - chances[1] < .12:
        return False
    if is_recapture(engine, actual, previous):
        return False
    try:
        if under_attack(engine, actual.from_pos):
            return False
    except Exception:
        return False
    return True
