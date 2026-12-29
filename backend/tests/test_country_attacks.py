"""Attacks are counted with each country's real moves: in the two-attacker rule
(USA tanks, India knights), in castling through attacked squares, and in the
review's "under attack" and "recapture" checks. The Rust core agrees."""
import subprocess

import pytest

from app.models.engine import GameEngine
from app.models.types import Color, Country, Move, Piece, PieceType, Position
from app.services import analysis_engine as ae, engine_core

P = Position.from_notation


def _game(white, black, pieces, to_move=Color.WHITE):
    """A game with only ``pieces``: (colour, type, square, moved)."""
    engine = GameEngine(white, black)
    engine.board.board = [[None] * 8 for _ in range(8)]
    for color, kind, square, *moved in pieces:
        engine.board.place_piece(Piece(kind, color, P(square), has_moved=bool(moved and moved[0])))
    engine.current_player = to_move
    engine.untimed = True
    return engine


def _moves(engine):
    return {(m.from_pos.to_notation(), m.to_pos.to_notation(), m.is_castle)
            for piece in engine.board.get_all_pieces(engine.current_player)
            for m in engine.get_effective_legal_moves(piece)}


def _rust_agrees(engine):
    program = engine_core.binary()
    if program is None:
        return
    def tag(m):
        uci = m.from_pos.to_notation() + m.to_pos.to_notation() + (m.promotion_to.value[0] if m.promotion_to else "")
        return uci + ("x" if m.is_capture else "") + ("e" if m.is_en_passant else "") + ("o" if m.is_castle else "")
    python = [tag(m) for piece in engine.board.get_all_pieces(engine.current_player)
              for m in engine.get_effective_legal_moves(piece)]
    out = subprocess.run([program], input="moves " + engine_core.encode(engine_core.search_view(engine)) + "\n",
                         capture_output=True, text=True, timeout=10).stdout.split()
    assert out == python


W, B = Color.WHITE, Color.BLACK
K, Q, R, Bi, N, Pa = PieceType.KING, PieceType.QUEEN, PieceType.ROOK, PieceType.BISHOP, PieceType.KNIGHT, PieceType.PAWN


def test_a_uk_kings_slide_is_a_second_attacker_on_a_tank():
    # Game 37 after 25. Ka4 Rd1: the rook on e1 and the UK king on a4 (a4-b3-c2-d1) both reach d1.
    engine = _game(Country.UK, Country.USA, [(W, K, "a4"), (W, R, "e1"), (W, Bi, "c1"),
                                             (B, K, "e8"), (B, R, "d1"), (B, Q, "d8")])
    moves = _moves(engine)
    assert ("e1", "d1", False) in moves and ("a4", "d1", False) in moves
    _rust_agrees(engine)


def test_a_jeff_queen_does_not_attack_on_the_diagonal():
    # Rook b4 and a Jeff queen on e7 (diagonal to b4): one real attacker, so the tank stays.
    engine = _game(Country.JEFF, Country.USA, [(W, K, "h1"), (W, R, "b1"), (W, Q, "e7"),
                                               (B, K, "h8"), (B, R, "b4")])
    assert not any(to == "b4" for _, to, _ in _moves(engine))
    _rust_agrees(engine)


def test_a_french_kings_knight_jump_attacks_an_indian_knight():
    engine = _game(Country.FRANCE, Country.INDIA, [(W, K, "c3"), (W, R, "d1"),
                                                   (B, K, "h8"), (B, N, "d5")])
    moves = _moves(engine)
    assert ("d1", "d5", False) in moves and ("c3", "d5", False) in moves
    _rust_agrees(engine)


def test_castling_ignores_squares_a_piece_cannot_really_take_on():
    # A black Australian pawn on g2 captures backwards (towards rank 3), so f1 and h1 are safe.
    engine = _game(Country.NORMAL, Country.AUSTRALIA, [(W, K, "e1"), (W, R, "h1"), (B, K, "e8"), (B, Pa, "g2", True)])
    assert ("e1", "g1", True) in _moves(engine)
    _rust_agrees(engine)
    # A pawn's push is not an attack either: a black pawn on f2 pushes to f1 but takes on e1/g1.
    engine = _game(Country.NORMAL, Country.JEFF, [(W, K, "e1"), (W, R, "a1"), (B, K, "e8"), (B, Pa, "d3", True)])
    assert ("e1", "c1", True) in _moves(engine)
    _rust_agrees(engine)


def test_castling_through_a_uk_kings_slide_is_refused():
    engine = _game(Country.NORMAL, Country.UK, [(W, K, "e1"), (W, R, "h1"), (B, K, "f5")])
    assert ("e1", "g1", True) not in _moves(engine)
    _rust_agrees(engine)


def test_castling_through_a_mexican_rook_behind_its_pawn_is_refused():
    engine = _game(Country.NORMAL, Country.MEXICO, [(W, K, "e1"), (W, R, "h1"), (B, K, "a8"),
                                                     (B, R, "f8"), (B, Pa, "f7")])
    assert ("e1", "g1", True) not in _moves(engine)
    _rust_agrees(engine)


def test_under_attack_uses_the_real_rules():
    # A USA tank attacked by one rook cannot be taken, so it is not under attack.
    engine = _game(Country.USA, Country.NORMAL, [(W, K, "h1"), (W, R, "b4"), (B, K, "h8"), (B, R, "b8")])
    assert not ae.under_attack(engine, P("b4"))
    # A UK king's slide does threaten.
    engine = _game(Country.NORMAL, Country.UK, [(W, K, "h1"), (W, Bi, "b2"), (B, K, "f6")])
    assert ae.under_attack(engine, P("b2"))


def test_a_recapture_takes_the_piece_that_captured():
    # A USA pawn on d4 captures on e5 and stays on d4: taking it back means taking on d4.
    engine = _game(Country.USA, Country.NORMAL, [(W, K, "h1"), (W, Pa, "d4", True), (B, K, "h8"),
                                                 (B, Pa, "e5", True), (B, R, "d8"), (B, R, "e8")])
    capture = Move(P("d4"), P("e5"), is_capture=True)
    assert engine.make_move(capture)
    moves = {(m.from_pos.to_notation(), m.to_pos.to_notation()): m
             for piece in engine.board.get_all_pieces(B) for m in engine.get_effective_legal_moves(piece)}
    assert ae.is_recapture(engine, moves[("d8", "d4")], capture)
    assert not ae.is_recapture(engine, moves[("d8", "d5")], capture)
    # Moving onto the emptied square takes nothing.
    assert not ae.is_recapture(engine, moves[("e8", "e5")], capture)
