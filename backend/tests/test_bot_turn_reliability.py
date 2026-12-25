import asyncio
from unittest.mock import patch

from app.api import _bot_move_impl, BotMoveRequest
from app.models.session import GameSession
from app.models.types import Country, Move, Position


def test_bot_timeout_falls_back_to_a_legal_move_and_persists():
    session = GameSession("bot-timeout-test")
    session.white_player_id = "human"
    session.black_player_id = "worldchess_bot"
    session.bot_color = "black"
    session.bot_depth = 1
    assert session.start_game(Country.NORMAL, Country.USA)
    assert session.engine.make_move(Move(Position.from_notation("e2"), Position.from_notation("e4")))

    async def force_timeout(awaitable, timeout):
        awaitable.close()
        raise asyncio.TimeoutError

    with (
        patch("app.api.session_manager.get_session", return_value=session),
        patch("app.api.session_manager.save") as save,
        patch("app.api.notify_session") as notify,
        patch("app.api.asyncio.wait_for", side_effect=force_timeout),
        patch("app.api._bot._random_move", return_value=("a7", "a6", None)),
    ):
        state = asyncio.run(_bot_move_impl(session.session_id, BotMoveRequest(bot_color="black")))

    assert state["current_player"] == "white"
    assert session.engine.board.get_piece(Position.from_notation("a6")) is not None
    # The mutated object itself is saved; saving by id could write a stale copy.
    save.assert_called_once_with(session)
    notify.assert_called_once_with(session.session_id)
