import time

from app.models.session import GameSession
from app.models.types import Country, Move, PieceType, Position


def test_game_start_resets_abandonment_window():
    session = GameSession("reliability-test")
    session.white_player_id = "white"
    session.black_player_id = "black"
    session.white_last_active = time.time() - 1000
    session.black_last_active = time.time() - 1000

    before = time.time()
    assert session.start_game(Country.USA, Country.UK)

    assert session.white_last_active >= before
    assert session.black_last_active >= before
    assert session.last_activity >= before


def test_engine_timeout_is_detected_when_state_is_read():
    session = GameSession("timeout-test")
    session.white_player_id = "white"
    session.black_player_id = "black"
    assert session.start_game(Country.USA, Country.UK)
    session.engine.white_time = 0

    state = session.engine.get_game_state()

    assert state["game_over"] is True
    assert state["winner"] == "black"


def test_started_session_cannot_reset_its_engine():
    session = GameSession("no-reset-test")
    session.white_player_id = "white"
    session.black_player_id = "black"
    assert session.start_game(Country.USA, Country.UK)
    original_engine = session.engine

    assert not session.start_game(Country.FRANCE, Country.GERMANY)
    assert session.engine is original_engine


def test_pawn_cannot_promote_to_king():
    session = GameSession("promotion-test")
    session.white_player_id = "white"
    session.black_player_id = "black"
    assert session.start_game(Country.NORMAL, Country.UK)
    engine = session.engine
    engine.board.remove_piece(Position.from_notation("a2"))
    pawn = engine.board.get_piece(Position.from_notation("b2"))
    engine.board.remove_piece(pawn.position)
    pawn.position = Position.from_notation("a7")
    engine.board.remove_piece(Position.from_notation("a8"))
    engine.board.place_piece(pawn)

    illegal = Move(Position.from_notation("a7"), Position.from_notation("a8"),
                   promotion_to=PieceType.KING)
    assert not engine.make_move(illegal)
    assert engine.board.get_piece(Position.from_notation("a7")) is pawn
