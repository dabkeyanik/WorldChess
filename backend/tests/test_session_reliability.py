import time
from unittest.mock import patch

from app.models.session import GameSession
from app.models.engine import GameEngine
from app.models.types import Country, Move, PieceType, Position
from app.api import _apply_abandonment_if_due, _build_pvp_rematch_session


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


def test_returning_after_abandonment_deadline_cannot_refresh_away_time():
    session = GameSession("abandonment-test")
    session.white_player_id = "white"
    session.black_player_id = "black"
    assert session.start_game(Country.USA, Country.UK)
    now = time.time()
    session.white_last_active = now - 301
    session.black_last_active = now - 5

    with patch("app.api.session_manager.save"), patch("app.api.notify_session"), patch("app.api._apply_elo"):
        assert _apply_abandonment_if_due(session, now)

    assert session.status == "finished"
    assert session.engine.game_over is True
    assert session.engine.winner.value == "black"
    assert session.engine.termination_reason == "abandonment"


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


def test_new_player_seat_requires_private_token_to_rejoin():
    session = GameSession("seat-test")
    added, color, token = session.add_player("player_alpha")
    assert added and color == "white" and token
    assert session.verify_player_token("white", token)
    assert not session.verify_player_token("white", "wrong-token")
    assert session.add_player("player_alpha", "wrong-token")[0] is False
    assert session.add_player("player_alpha", token)[0] is True


def test_matchmaking_can_reserve_and_credential_both_seats():
    """Queue-created sessions must be claimable by both matched browsers."""
    session = GameSession("queue-seat-test")
    white_added, white_color, white_token = session.add_player("queued_white")
    black_added, black_color, black_token = session.add_player("queued_black")

    assert white_added and white_color == "white" and white_token
    assert black_added and black_color == "black" and black_token
    assert session.add_player("queued_white", white_token)[:2] == (True, "white")
    assert session.add_player("queued_black", black_token)[:2] == (True, "black")
    assert session.add_player("queued_white", black_token)[0] is False
    assert session.add_player("queued_black", white_token)[0] is False


def test_rematch_preserves_mode_clock_names_and_swaps_reserved_seats():
    original = GameSession("original", initial_time_seconds=300, increment_seconds=2)
    original.game_type = "casual_random"
    original.white_player_id = "white-user-id"
    original.black_player_id = "black-user-id"
    original.white_username = "WhiteName"
    original.black_username = "BlackName"
    original.white_glicko_rating = 1610
    original.black_glicko_rating = 1490

    rematch = _build_pvp_rematch_session(original)

    assert rematch.game_type == "casual_random"
    assert rematch.initial_time_seconds == 300
    assert rematch.increment_seconds == 2
    assert rematch.white_player_id == "black-user-id"
    assert rematch.black_player_id == "white-user-id"
    assert rematch.white_username == "BlackName"
    assert rematch.black_username == "WhiteName"
    assert rematch.white_glicko_rating == 1490
    assert rematch.black_glicko_rating == 1610
    assert rematch.white_player_token_hash is None
    assert rematch.black_player_token_hash is None


def test_engine_json_round_trip_preserves_playable_state():
    engine = GameEngine(Country.FRANCE, Country.INDIA)
    assert engine.make_move(Move(Position.from_notation("e2"), Position.from_notation("e4")))
    assert engine.make_move(Move(Position.from_notation("g8"), Position.from_notation("f6")))

    restored = GameEngine.from_persistence_dict(engine.to_persistence_dict())

    assert restored.current_player == engine.current_player
    assert restored.white_country == Country.FRANCE
    assert restored.black_country == Country.INDIA
    assert len(restored.move_history) == 2
    assert restored.board.get_piece(Position.from_notation("e4")).type == PieceType.PAWN
    assert restored.make_move(Move(Position.from_notation("b1"), Position.from_notation("c3")))


def test_engine_json_round_trip_does_not_restart_active_clock():
    engine = GameEngine(Country.NORMAL, Country.UK)
    engine.white_time = 900
    engine.turn_start = 1_000

    with patch("app.models.engine.time.time", return_value=1_030):
        persisted = engine.to_persistence_dict()
    with patch("app.models.engine.time.time", return_value=1_050):
        restored = GameEngine.from_persistence_dict(persisted)
        state = restored.get_game_state()

    assert restored.turn_start == 1_000
    assert state["white_time"] == 850


def _bot_session(session_id="bot-clock-test"):
    session = GameSession(session_id, initial_time_seconds=60)
    session.white_player_id = "human"
    session.black_player_id = "bot"
    session.bot_color = "black"
    assert session.start_game(Country.NORMAL, Country.UK)
    return session


def test_bot_games_never_end_on_time():
    session = _bot_session()
    engine = session.engine
    assert engine.untimed
    engine.turn_start = time.time() - 3600  # the human thought for an hour

    state = engine.get_game_state()
    assert state["game_over"] is False
    assert state["untimed"] is True

    piece = engine.board.get_piece(Position.from_notation("e2"))
    move = next(m for m in engine.get_effective_legal_moves(piece) if m.to_pos == Position.from_notation("e4"))
    assert engine.make_move(move)
    assert engine.game_over is False
    assert engine.white_time == 60


def test_human_games_keep_their_clock():
    session = GameSession("pvp-clock-test", initial_time_seconds=60)
    session.white_player_id = "white"
    session.black_player_id = "black"
    assert session.start_game(Country.NORMAL, Country.UK)
    assert not session.engine.untimed
    session.engine.turn_start = time.time() - 61

    assert session.engine.get_game_state()["termination_reason"] == "timeout"


def test_untimed_survives_persistence_and_old_bot_games_become_untimed():
    import json
    from app.models.session import _ENGINE_JSON_MAGIC, _meta_dict, _session_from_row

    session = _bot_session()
    payload = _ENGINE_JSON_MAGIC + json.dumps(session.engine.to_persistence_dict()).encode()
    assert _session_from_row(_meta_dict(session), payload).engine.untimed

    # A bot game saved before this change has no flag in its engine.
    old = session.engine.to_persistence_dict()
    old.pop("untimed")
    restored = _session_from_row(_meta_dict(session), _ENGINE_JSON_MAGIC + json.dumps(old).encode())
    assert restored.engine.untimed


def test_friend_games_with_a_zero_clock_never_end_on_time():
    session = GameSession("friend-untimed", initial_time_seconds=0)
    session.white_player_id = "white"
    session.black_player_id = "black"
    assert session.start_game(Country.NORMAL, Country.UK)
    assert session.engine.untimed
    session.engine.turn_start = time.time() - 3600

    state = session.engine.get_game_state()
    assert state["game_over"] is False
    assert state["untimed"] is True


def test_only_private_games_may_be_untimed():
    from app.controllers.game import clock_is_allowed

    assert clock_is_allowed(0, 0, public=False)
    assert not clock_is_allowed(0, 0, public=True)
    assert not clock_is_allowed(0, 10, public=False)
    assert clock_is_allowed(900, 10, public=True)
    assert not clock_is_allowed(45, 0, public=False)
