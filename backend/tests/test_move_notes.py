"""Game Review's positional reasons (move_notes.game_reasons / notes_at_ply)."""
import pytest

from app.models.engine import GameEngine
from app.models.types import Color, Country, Move, Piece, PieceType, Position
from app.services import move_notes


def _play(engine, *moves):
    for uci in moves:
        assert engine.make_move(Move(Position.from_notation(uci[:2]), Position.from_notation(uci[2:4]))), uci
    return engine


def _notes(engine, ply=None):
    return " ".join(move_notes.notes_at_ply(engine, ply or len(engine.move_history)))


def _custom(white, black, pieces):
    engine = GameEngine(white, black, initial_time_seconds=10**6)
    engine.board.board = [[None] * 8 for _ in range(8)]
    engine.board.en_passant_target = None
    for kind, color, square in pieces:
        engine.board.place_piece(Piece(kind, color, Position.from_notation(square), has_moved=True))
    engine.current_player = Color.WHITE
    return engine


def test_a_knight_leaving_home_is_development():
    engine = _play(GameEngine(Country.NORMAL, Country.GERMANY), "g1f3")
    text = _notes(engine)
    assert "It develops the knight" in text
    assert "controls the central squares d4 and e5" in text


def test_the_last_minor_piece_at_home_is_named():
    engine = _play(GameEngine(Country.NORMAL, Country.UK),
                   "e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "g8f6", "b1c3", "f8c5")
    assert "Only the bishop on c1 is still at home." in _notes(engine, 7)


def test_castling_is_explained():
    engine = _play(GameEngine(Country.NORMAL, Country.UK),
                   "e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "f8c5", "e1g1")
    assert _notes(engine).startswith("Castling tucks your king away")


def test_a_tank_on_an_open_file_is_named_by_its_country():
    engine = _custom(Country.USA, Country.GERMANY,
                     [(PieceType.KING, Color.WHITE, "g1"), (PieceType.PAWN, Color.WHITE, "g2"),
                      (PieceType.ROOK, Color.WHITE, "a1"), (PieceType.KING, Color.BLACK, "g8"),
                      (PieceType.PAWN, Color.BLACK, "g7"), (PieceType.PAWN, Color.BLACK, "e6")])
    before = GameEngine.from_persistence_dict(engine.to_persistence_dict())
    move = Move(Position.from_notation("a1"), Position.from_notation("d1"))
    assert engine.make_move(move)
    text = " ".join(move_notes.game_reasons(before, engine, move))
    assert "The tank moves to the open d-file" in text


def test_a_new_passed_pawn_is_pointed_out():
    engine = _custom(Country.NORMAL, Country.GERMANY,
                     [(PieceType.KING, Color.WHITE, "g1"), (PieceType.PAWN, Color.WHITE, "c4"),
                      (PieceType.KING, Color.BLACK, "g8"), (PieceType.PAWN, Color.BLACK, "b5")])
    before = GameEngine.from_persistence_dict(engine.to_persistence_dict())
    move = Move(Position.from_notation("c4"), Position.from_notation("b5"))
    assert engine.make_move(move)
    assert "passed pawn" in " ".join(move_notes.game_reasons(before, engine, move))


def test_a_mexican_pawn_is_never_called_passed():
    """Mexico's pawns cannot promote, so a free run to the last rank means nothing."""
    engine = _custom(Country.MEXICO, Country.GERMANY,
                     [(PieceType.KING, Color.WHITE, "g1"), (PieceType.PAWN, Color.WHITE, "c4"),
                      (PieceType.KING, Color.BLACK, "g8"), (PieceType.PAWN, Color.BLACK, "b5")])
    before = GameEngine.from_persistence_dict(engine.to_persistence_dict())
    move = Move(Position.from_notation("c4"), Position.from_notation("b5"))
    assert engine.make_move(move)
    assert "passed pawn" not in " ".join(move_notes.game_reasons(before, engine, move))


def test_at_most_three_reasons():
    engine = _play(GameEngine(Country.NORMAL, Country.GERMANY), "e2e4", "e7e5", "g1f3", "b8c6", "f1b5")
    for ply in range(1, 6):
        assert len(move_notes.notes_at_ply(engine, ply)) <= 3


@pytest.mark.parametrize("ply", [0, 3])
def test_a_ply_outside_the_game_is_refused(ply):
    engine = _play(GameEngine(Country.NORMAL, Country.GERMANY), "e2e4", "e7e5")
    with pytest.raises(ValueError):
        move_notes.notes_at_ply(engine, ply)
