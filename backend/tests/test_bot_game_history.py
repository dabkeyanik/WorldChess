"""Finished bot games go into a signed-in player's history, unrated."""
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from app.controllers import game as game_ctl
from app.models.engine import GameEngine
from app.models.types import Country


def _finished_bot_session(bot_color="black", human_id="u1"):
    engine = GameEngine(Country.NORMAL, Country.JAPAN)
    engine.game_over, engine.winner = True, None
    s = SimpleNamespace(
        session_id="s1", engine=engine, bot_color=bot_color, elo_applied=False,
        white_player_id=human_id if bot_color == "black" else game_ctl.BOT_PLAYER_ID,
        black_player_id=game_ctl.BOT_PLAYER_ID if bot_color == "black" else human_id,
        white_username="me", black_username="Bot (Hard)", game_type="casual_choice",
        white_elo_change=None, black_elo_change=None)
    s.to_dict = lambda: {"session_id": "s1", "game_state": engine.get_game_state()}
    return s


def test_signed_in_players_bot_game_is_recorded_unrated():
    db = MagicMock()
    db.get_user_by_id.return_value = SimpleNamespace(glicko_rating=1600.0)
    session = _finished_bot_session()
    with patch("app.state.user_db", db):
        game_ctl._apply_glicko2(session)
    kwargs = db.record_game.call_args.kwargs
    assert kwargs["game_type"] == "bot"
    assert kwargs["white_before"] == kwargs["white_after"] == 1600.0
    assert kwargs["black_before"] is None
    assert "engine_state" in kwargs["game_snapshot"]
    db.update_glicko2.assert_not_called()
    assert session.elo_applied and session.white_elo_change == 0


def test_guest_bot_game_is_not_recorded():
    db = MagicMock()
    db.get_user_by_id.return_value = None
    session = _finished_bot_session(human_id="guest-123")
    with patch("app.state.user_db", db):
        game_ctl._apply_glicko2(session)
    db.record_game.assert_not_called()
