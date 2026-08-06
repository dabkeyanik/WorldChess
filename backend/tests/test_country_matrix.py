"""Cross-country invariants that protect every currently playable matchup."""

import pytest

from app.models.engine import GameEngine
from app.models.types import Color, Country


MATCHUPS = [(white, black) for white in Country for black in Country if white != black]


@pytest.mark.parametrize("white,black", MATCHUPS)
def test_every_country_matchup_has_a_playable_persistent_opening(white, black):
    engine = GameEngine(white, black)
    pieces = (engine.board.get_all_pieces(Color.WHITE)
              + engine.board.get_all_pieces(Color.BLACK))
    positions = [piece.position.to_notation() for piece in pieces]

    assert len(positions) == len(set(positions))
    assert engine.white_rules.find_royal_piece(engine.board) is not None
    assert engine.black_rules.find_royal_piece(engine.board) is not None
    assert engine.get_legal_moves_for_player(Color.WHITE)

    restored = GameEngine.from_persistence_dict(engine.to_persistence_dict())
    assert restored.white_country == white
    assert restored.black_country == black
    restored_pieces = (restored.board.get_all_pieces(Color.WHITE)
                       + restored.board.get_all_pieces(Color.BLACK))
    assert sorted(piece.position.to_notation() for piece in restored_pieces) == sorted(positions)
    assert restored.get_legal_moves_for_player(Color.WHITE)


@pytest.mark.parametrize("white,black", MATCHUPS)
def test_every_generated_opening_move_stays_on_board(white, black):
    engine = GameEngine(white, black)
    for _, moves in engine.get_legal_moves_for_player(Color.WHITE):
        for move in moves:
            assert 0 <= move.from_pos.file < 8 and 0 <= move.from_pos.rank < 8
            assert 0 <= move.to_pos.file < 8 and 0 <= move.to_pos.rank < 8
