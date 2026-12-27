"""Bot moves through the analysis service, and the thinking-time budget."""

import asyncio
import hashlib
import hmac
import importlib.util
import json
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.models.engine import GameEngine
from app.models.types import Color, Country, Move, Position
from app.services import analysis_gateway, bot


def test_thinking_time_is_shared_out_while_moves_wait():
    full = bot.BOT_LEVELS["master"]["seconds"]
    assert bot.plan_seconds("master", 0, None) == full
    assert bot.plan_seconds("master", 1, None) == full / 2
    assert bot.plan_seconds("master", 2, None) == full / 3
    # Never past the deadline, and never below a short floor.
    assert bot.plan_seconds("master", 0, 4.0) == 3.0
    assert bot.plan_seconds("master", 0, 0.5) == 0.2
    assert bot.plan_seconds("medium", 9, None) == 0.5


def test_local_bot_respects_its_deadline():
    engine = GameEngine(Country.NORMAL, Country.GERMANY)
    started = time.monotonic()
    move = asyncio.run(bot.pick_move(engine, Color.WHITE, level="master",
                                     deadline=started + 2.0))
    assert move is not None
    assert time.monotonic() - started < 2.0
    assert bot._queue.waiting == 0


def test_gateway_falls_back_to_thinking_here_when_the_service_fails(monkeypatch):
    monkeypatch.setattr(analysis_gateway, "SERVICE_URL", "http://analysis.invalid")

    async def unreachable(*args, **kwargs):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(analysis_gateway, "_remote", unreachable)
    engine = GameEngine(Country.NORMAL, Country.UK)
    move = asyncio.run(analysis_gateway.bot_move(engine, Color.WHITE, "easy",
                                                 time.monotonic() + 5))
    assert move is not None and len(move) == 3


def test_gateway_uses_the_service_answer(monkeypatch):
    monkeypatch.setattr(analysis_gateway, "SERVICE_URL", "http://analysis.invalid")
    sent = {}

    async def service(operation, payload, timeout_seconds=None):
        sent.update(operation=operation, payload=payload, timeout=timeout_seconds)
        return {"move": ["e2", "e4", None], "seconds": 1.0}

    monkeypatch.setattr(analysis_gateway, "_remote", service)
    engine = GameEngine(Country.NORMAL, Country.UK)
    move = asyncio.run(analysis_gateway.bot_move(engine, Color.WHITE, "hard",
                                                 time.monotonic() + 10))
    assert move == ("e2", "e4", None)
    assert sent["operation"] == "bot" and sent["payload"]["level"] == "hard"
    assert 8 < sent["payload"]["seconds_left"] <= 10
    assert sent["timeout"] < sent["payload"]["seconds_left"]


@pytest.fixture
def service(monkeypatch):
    monkeypatch.setenv("ANALYSIS_SERVICE_SECRET", "test-secret")
    path = Path(__file__).resolve().parents[1] / "analysis_service.py"
    spec = importlib.util.spec_from_file_location("analysis_service_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return TestClient(module.app)


def _signed(payload):
    body = json.dumps(payload).encode()
    signature = hmac.new(b"test-secret", body, hashlib.sha256).hexdigest()
    return body, {"content-type": "application/json", "x-analysis-signature": signature}


def test_service_chooses_a_legal_bot_move(service):
    engine = GameEngine(Country.FRANCE, Country.JAPAN)
    body, headers = _signed({"engine_state": engine.to_persistence_dict(), "color": "white",
                             "level": "medium", "seconds_left": 5})
    response = service.post("/bot", content=body, headers=headers)
    assert response.status_code == 200, response.text
    frm, to, promotion = response.json()["move"]
    piece = engine.board.get_piece(Position.from_notation(frm))
    assert piece is not None and piece.color == Color.WHITE


def test_service_rejects_unsigned_and_unknown_levels(service):
    engine = GameEngine(Country.FRANCE, Country.JAPAN)
    payload = {"engine_state": engine.to_persistence_dict(), "color": "white", "level": "medium"}
    assert service.post("/bot", json=payload).status_code == 401
    body, headers = _signed({**payload, "level": "grandmaster"})
    assert service.post("/bot", content=body, headers=headers).status_code == 400


def test_a_bot_move_chosen_for_an_old_position_is_not_played():
    from fastapi import HTTPException
    from app.controllers.game import _BotChoice, _apply_bot_move
    from app.models.session import GameSession

    session = GameSession("stale-bot-choice")
    session.white_player_id, session.black_player_id = "human", "worldchess_bot"
    session.bot_color = "black"
    assert session.start_game(Country.NORMAL, Country.USA)
    assert session.engine.make_move(Move(Position.from_notation("e2"), Position.from_notation("e4")))
    stale = _BotChoice(Color.BLACK, Move(Position.from_notation("a7"), Position.from_notation("a6")),
                       plies=0, boss_square=None)
    with pytest.raises(HTTPException) as refused:
        _apply_bot_move(session.session_id, session, stale)
    assert refused.value.status_code == 409
    assert len(session.engine.move_history) == 1


def test_bot_searches_in_a_low_priority_worker_process(monkeypatch):
    import subprocess
    monkeypatch.setenv("BOT_WORKER", "process")
    engine = GameEngine(Country.NORMAL, Country.GERMANY)
    for uci in ("a2a3", "h7h6"):   # out of the opening book, so the worker has to search
        engine.make_move(Move(Position.from_notation(uci[:2]), Position.from_notation(uci[2:])))

    async def run():
        first = await bot.pick_move(engine, Color.WHITE, level="medium",
                                    deadline=time.monotonic() + 10)
        worker = bot._workers[asyncio.get_running_loop()]
        nice = subprocess.run(["ps", "-o", "nice=", "-p", str(worker.proc.pid)],
                              capture_output=True, text=True).stdout.strip()
        # An abandoned search kills the worker; the next move restarts it.
        task = asyncio.create_task(bot.pick_move(engine, Color.WHITE, level="master",
                                                 deadline=time.monotonic() + 10))
        await asyncio.sleep(0.5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        killed = worker.proc is None
        second = await bot.pick_move(engine, Color.WHITE, level="easy",
                                     deadline=time.monotonic() + 10)
        worker.kill()
        return first, nice, killed, second

    first, nice, killed, second = asyncio.run(run())
    assert first is not None and second is not None
    assert int(nice) > 0
    assert killed and bot._queue.waiting == 0


def test_a_broken_worker_falls_back_to_a_thread(monkeypatch):
    monkeypatch.setenv("BOT_WORKER", "process")
    monkeypatch.setattr(bot, "_WORKER_PATH", "/nonexistent/bot_worker.py")
    engine = GameEngine(Country.NORMAL, Country.GERMANY)
    move = asyncio.run(bot.pick_move(engine, Color.WHITE, level="easy",
                                     deadline=time.monotonic() + 10))
    assert move is not None and bot._queue.waiting == 0


def test_worker_falls_back_to_this_python_when_the_named_one_is_missing(monkeypatch):
    monkeypatch.setenv("BOT_WORKER", "process")
    monkeypatch.setenv("BOT_WORKER_PYTHON", "/nonexistent/pypy3")
    engine = GameEngine(Country.NORMAL, Country.GERMANY)

    async def run():
        move = await bot.pick_move(engine, Color.WHITE, level="easy",
                                   deadline=time.monotonic() + 10)
        worker = bot._workers[asyncio.get_running_loop()]
        python = worker.python
        worker.kill()
        return move, python

    move, python = asyncio.run(run())
    assert move is not None
    import sys
    assert python == sys.executable



def test_game_review_runs_in_the_worker_and_grades_every_move(monkeypatch):
    from app.services import analysis_engine, analysis_gateway
    from app.models.types import Move, Position
    monkeypatch.setenv("BOT_WORKER", "process")
    monkeypatch.setattr(analysis_gateway, "SERVICE_URL", "")

    async def no_cache(key):
        return None

    async def skip_put(key, result):
        return None

    monkeypatch.setattr(analysis_gateway, "_cache_get", no_cache)
    monkeypatch.setattr(analysis_gateway, "_cache_put", skip_put)
    engine = GameEngine(Country.NORMAL, Country.GERMANY)
    for frm, to in [("e2", "e4"), ("e7", "e5"), ("g1", "f3"), ("b8", "c6"), ("f1", "c4")]:
        engine.make_move(Move(Position.from_notation(frm), Position.from_notation(to)))
    calls = []
    real = analysis_engine.review_game
    monkeypatch.setattr(analysis_engine, "review_game", lambda e: calls.append(1) or real(e))

    async def run():
        review = await analysis_gateway.review(engine)
        bot._workers[asyncio.get_running_loop()].kill()
        return review

    review = asyncio.run(run())
    assert not calls  # reviewed in the worker, not in a thread here
    analyses = review["analyses"]
    assert len(analyses) == len(engine.move_history) + 1
    grades = [a["move_quality"]["classification"] for a in analyses[1:]]
    assert "pending" not in grades


def test_review_grades_the_same_whether_whole_or_in_parts():
    from app.services import analysis_engine
    from app.models.types import Move, Position
    engine = GameEngine(Country.NORMAL, Country.USA)
    for frm, to in [("d2", "d4"), ("d7", "d5"), ("c2", "c4"), ("d5", "c4"), ("e2", "e3")]:
        engine.make_move(Move(Position.from_notation(frm), Position.from_notation(to)))
    whole = analysis_engine.review_game(engine)["analyses"]
    parts = (analysis_engine.review_moves(engine, 0, 2) + analysis_engine.review_moves(engine, 2, 4)
             + analysis_engine.review_moves(engine, 4, 5))
    grade = lambda xs: [a.get("move_quality", {}).get("classification") for a in xs]
    assert len(parts) == len(whole) == 6
    assert grade(parts) == grade(whole)
