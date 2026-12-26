"""Premoves: queued in the opponent's turn, played on the server at once."""

import pytest
from fastapi import HTTPException

from app.controllers.game import (_clear_premoves, _play_premove, _premove_queue,
                                  _session_view)
from app.models.session import GameSession, _meta_dict, _session_from_row
from app.models.types import Country, Move, Position


def _game():
    """White (standard pieces) has played e4; it is Black's turn."""
    session = GameSession("premove-test")
    session.white_player_id, session.black_player_id = "w", "b"
    assert session.start_game(Country.NORMAL, Country.GERMANY)
    session.status = "playing"
    _move(session, "e2", "e4")
    return session


def _move(session, frm, to):
    assert session.engine.make_move(Move(Position.from_notation(frm), Position.from_notation(to)))


def _queue(session, *moves):
    queue = _premove_queue(session, "white")
    queue += [{"from": m[:2], "to": m[2:], "promotion": None} for m in moves]
    return queue


def test_a_premove_is_played_as_soon_as_the_opponent_moves():
    session = _game()
    queue = _queue(session, "d2d4")
    _move(session, "a7", "a6")
    assert _play_premove("t", session)
    assert session.engine.current_player.value == "black"
    assert session.engine.board.get_piece(Position.from_notation("d4")) is not None
    assert queue == []


def test_queued_premoves_play_one_per_opponent_move():
    session = _game()
    queue = _queue(session, "d2d4", "g1f3")
    _move(session, "a7", "a6")
    assert _play_premove("t", session)
    assert [p["to"] for p in queue] == ["f3"]
    _move(session, "h7", "h6")
    assert _play_premove("t", session)
    assert queue == []
    assert session.engine.board.get_piece(Position.from_notation("f3")) is not None


def test_an_illegal_premove_cancels_the_whole_queue():
    session = _game()
    queue = _queue(session, "e4d5", "g1f3")   # a capture that needs a piece on d5
    _move(session, "a7", "a6")
    assert not _play_premove("t", session)
    assert queue == []
    assert session.engine.current_player.value == "white"


def test_only_the_owner_sees_their_premoves():
    session = _game()
    _queue(session, "d2d4")
    assert _session_view(session, "white")["my_premoves"] == [{"from": "d2", "to": "d4", "promotion": None}]
    assert _session_view(session, "black")["my_premoves"] == []
    assert "my_premoves" not in _session_view(session, None)
    assert "premoves" not in session.to_dict()


def test_premoves_survive_a_save_and_load():
    session = _game()
    _queue(session, "g1f3")
    restored = _session_from_row(_meta_dict(session), None)
    assert restored.premoves["white"] == [{"from": "g1", "to": "f3", "promotion": None}]


def test_premoves_are_dropped_when_the_game_ends():
    session = _game()
    _queue(session, "d2d4")
    session.engine.game_over = True
    assert not _play_premove("t", session)
    assert session.premoves == {"white": [], "black": []}
