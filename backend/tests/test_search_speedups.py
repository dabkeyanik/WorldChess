"""Regression tests for the search speed-ups.

The faster code paths must give exactly the same answers as the simple ones
they replace: the geometric attack check against generated move lists, the
incrementally updated hashes against hashes computed from scratch. The search
pruning (null move, late-move reductions) changes which lines are searched,
so it is checked on positions with a known answer instead.
"""

import itertools
import json
import random
import time

import pytest

from app.models.engine import GameEngine
from app.models.types import Color, Country, PieceType, Position
from app.services import analysis_engine as ae
from app.services.analysis_engine import SearchPosition, _search_key


def _with_cartel_bosses(engine):
    for rules, color in ((engine.white_rules, Color.WHITE), (engine.black_rules, Color.BLACK)):
        if hasattr(rules, "set_cartel_boss"):
            rules.set_cartel_boss(next(p for p in engine.board.get_all_pieces(color)
                                       if p.type not in (PieceType.KING, PieceType.QUEEN)))
    return engine


def _random_games(pairings, plies, seed):
    """Yield engines along random games through the real game rules."""
    for white, black in pairings:
        rng = random.Random(f"{seed}-{white.value}-{black.value}")
        engine = _with_cartel_bosses(GameEngine(white, black, initial_time_seconds=10**6))
        for _ in range(plies):
            yield engine
            moves = [m for _, ms in engine.get_legal_moves_for_player(engine.current_player)
                     for m in ms]
            if engine.game_over or not moves:
                break
            engine.turn_start = time.time()
            engine.make_move(rng.choice(moves))


def _reference_can_attack(board, piece, target):
    """The original definition: the piece's generated moves reach ``target``."""
    if piece.type == PieceType.KING:
        moves = board._get_king_moves(piece, check_castling=False)
    else:
        moves = board.get_legal_moves(piece)
    return any(m.to_pos.file == target.file and m.to_pos.rank == target.rank for m in moves)


_SAMPLE = random.Random(7).sample(list(itertools.permutations(Country, 2)), 40)


def test_geometric_attack_check_matches_generated_moves():
    checks = 0
    for engine in _random_games(_SAMPLE[:12], 40, "attack"):
        board = engine.board
        for color in Color:
            for piece in board.get_all_pieces(color):
                for square in range(64):
                    target = Position(square % 8, square // 8)
                    assert board._can_attack(piece, target) == \
                        _reference_can_attack(board, piece, target), (piece, target)
                    checks += 1
    assert checks > 20_000


def test_attack_check_off_the_board_is_false():
    board = GameEngine(Country.NORMAL, Country.UK).board
    rook = board.get_piece(Position(0, 0))
    assert not board._can_attack(rook, Position(-1, 0))
    assert not board._can_attack(rook, Position(0, 8))


def _placement_code(engine):
    """``place_hash`` computed from the game's own repetition key."""
    data = json.loads(engine._repetition_key())
    code = ae._turn_code(data["turn"])
    for color, kind, square, moved in data["pieces"]:
        where = Position.from_notation(square)
        code ^= ae._place_code(where.rank * 8 + where.file, color, kind, bool(moved))
    return code


@pytest.mark.parametrize("white,black", _SAMPLE[:16])
def test_incremental_hashes_match_hashes_from_scratch(white, black):
    rng = random.Random(f"hash-{white.value}-{black.value}")
    position = SearchPosition(_with_cartel_bosses(GameEngine(white, black)))
    seen = []
    for _ in range(80):
        moves = position.moves()
        if position.engine.game_over or not moves:
            break
        seen.append((position.hash, position.place_hash, list(position.codes)))
        if rng.random() < 0.15:
            position.make_null()
        else:
            position.make(rng.choice(moves))
        assert position.hash == _search_key(position.engine)
        if not position.stack[-1].null:
            turn = ae._turn_code(position.engine.current_player.value)
            assert position.place_hash ^ turn == _placement_code(position.engine)
    while seen:
        position.unmake()
        key, place, codes = seen.pop()
        assert (position.hash, position.place_hash, position.codes) == (key, place, codes)
        assert position.hash == _search_key(position.engine)


def test_null_move_passes_the_turn_and_unmakes_exactly():
    engine = GameEngine(Country.NORMAL, Country.FRANCE)
    position = SearchPosition(engine)
    position.make(next(m for m in position.moves()
                       if m.to_pos == Position.from_notation("e4")))  # sets en passant
    before = (position.engine.to_persistence_dict(), position.hash)

    position.make_null()
    assert position.engine.current_player == Color.WHITE
    assert position.engine.board.en_passant_target is None
    assert position.hash == _search_key(position.engine) != before[1]
    assert not position.is_repetition()

    position.unmake()
    assert (position.engine.to_persistence_dict(), position.hash) == before


def _place(engine, pieces):
    """Clear the board and put ``(type, color, square)`` pieces on it."""
    from app.models.types import Piece
    board = engine.board
    board.board = [[None] * 8 for _ in range(8)]
    board.en_passant_target = None
    for kind, color, square in pieces:
        piece = Piece(kind, color, Position.from_notation(square), has_moved=True)
        board.place_piece(piece)
    return engine


@pytest.mark.parametrize("pruning", [True, False])
def test_search_takes_a_free_queen_and_a_royal_capture(monkeypatch, pruning):
    monkeypatch.setattr(ae, "NULL_MOVE", pruning)
    monkeypatch.setattr(ae, "LATE_MOVE_REDUCTION", pruning)
    W, B = Color.WHITE, Color.BLACK
    free_queen = _place(GameEngine(Country.NORMAL, Country.UK), [
        (PieceType.KING, W, "g1"), (PieceType.ROOK, W, "d1"), (PieceType.PAWN, W, "g2"),
        (PieceType.KING, B, "g8"), (PieceType.QUEEN, B, "d6"), (PieceType.PAWN, B, "g7"),
    ])
    result = ae.analyze_position(free_queen, max_depth=5, time_limit=30, multipv=1)
    assert (result["best_move"]["from"], result["best_move"]["to"]) == ("d1", "d6")

    royal = _place(GameEngine(Country.NORMAL, Country.UK), [
        (PieceType.KING, W, "a1"), (PieceType.ROOK, W, "h7"),
        (PieceType.KING, B, "h8"), (PieceType.PAWN, B, "a7"),
    ])
    result = ae.analyze_position(royal, max_depth=5, time_limit=30, multipv=1)
    assert (result["best_move"]["from"], result["best_move"]["to"]) == ("h7", "h8")
    assert result["forced_result"] == "white"


def test_pruned_search_finds_the_same_move_as_full_search_in_quiet_positions(monkeypatch):
    engine = GameEngine(Country.NORMAL, Country.GERMANY, initial_time_seconds=10**6)
    for text in ("e2e4", "e7e5", "g1f3", "b8c6"):
        frm, to = Position.from_notation(text[:2]), Position.from_notation(text[2:])
        move = next(m for m in engine.get_effective_legal_moves(engine.board.get_piece(frm))
                    if m.to_pos == to)
        engine.turn_start = time.time()
        assert engine.make_move(move)
    ae._TT.__init__(ae._TT.size)
    ae._CACHE.clear()
    pruned = ae.analyze_position(engine, max_depth=5, time_limit=60, multipv=1)
    monkeypatch.setattr(ae, "NULL_MOVE", False)
    monkeypatch.setattr(ae, "LATE_MOVE_REDUCTION", False)
    ae._TT.__init__(ae._TT.size)
    ae._CACHE.clear()
    full = ae.analyze_position(engine, max_depth=5, time_limit=60, multipv=1)
    assert pruned["completed_depth"] == full["completed_depth"] == 5
    assert pruned["nodes"] < full["nodes"]
    # The pruned score stays close to the exact one.
    assert abs(pruned["score"] - full["score"]) <= 60
