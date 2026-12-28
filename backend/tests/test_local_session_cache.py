"""SESSION_CACHE=local: one server process keeps games in memory and only writes.

The database tests need a real Postgres: set WORLDCHESS_TEST_DATABASE_URL (CI does).
"""
import asyncio
import os
import threading
import time

import pytest
from starlette.applications import Starlette
from starlette.routing import Mount
from starlette.testclient import TestClient

from app import _CachedStaticFiles, _stale_session
from app.models.session import GameSession, SessionManager, StaleSession
from app.models.types import Country
from app.repositories import coordination as coord

PG = os.environ.get("WORLDCHESS_TEST_DATABASE_URL")
needs_pg = pytest.mark.skipif(not PG, reason="set WORLDCHESS_TEST_DATABASE_URL to a scratch Postgres")


def _started_game(sid):
    s = GameSession(sid)
    s.white_player_id, s.black_player_id = "w", "b"
    assert s.start_game(Country.NORMAL, Country.UK)
    return s


def _move(session, uci):
    from app.models.types import Position
    engine = session.engine
    piece = engine.board.get_piece(Position.from_notation(uci[:2]))
    move = next(m for m in engine.get_effective_legal_moves(piece)
                if m.to_pos == Position.from_notation(uci[2:4]))
    assert engine.make_move(move)


@needs_pg
def test_local_reload_needs_no_database_and_is_a_fresh_copy():
    manager = SessionManager(dsn=PG, local=True)
    s = _started_game("local-reload")
    manager.save(s)
    _move(s, "e2e4")
    manager.save(s)

    def no_database():
        raise AssertionError("went to the database")
    manager._get_conn = no_database
    first = manager.reload_from_db("local-reload")
    second = manager.reload_from_db("local-reload")
    assert first is not second and first is not s
    assert len(first.engine.move_history) == 1 == len(second.engine.move_history)
    # A change that was never saved is not in the next reload.
    _move(first, "e7e5")
    assert len(manager.reload_from_db("local-reload").engine.move_history) == 1


@needs_pg
def test_a_write_over_another_servers_change_is_refused():
    """While a deploy hands over, two servers may hold the same game."""
    old, new = SessionManager(dsn=PG, local=True), SessionManager(dsn=PG, local=True)
    s = _started_game("handover")
    old.save(s)
    on_new = new.reload_from_db("handover", fresh=True)
    on_old = old.reload_from_db("handover")

    _move(on_old, "e2e4")
    old.save(on_old)                      # the old server writes first
    _move(on_new, "d2d4")
    with pytest.raises(StaleSession):     # the new one's copy is out of date
        new.save(on_new)
    assert "handover" not in new.sessions

    again = new.reload_from_db("handover")  # nothing in memory: read the database
    assert [m.to_pos.to_notation() for m, _ in again.engine.move_history] == ["e4"]
    _move(again, "e7e5")
    new.save(again)                       # now it is current and saves


@needs_pg
def test_an_older_read_does_not_replace_a_newer_copy():
    manager = SessionManager(dsn=PG, local=True)
    s = _started_game("older-read")
    manager.save(s)
    conn = manager._get_conn()
    with conn.cursor() as cur:   # a read that began before the next save
        cur.execute("SELECT meta, engine_state, updated_at FROM game_sessions WHERE session_id = %s",
                    ("older-read",))
        older = cur.fetchone()
    _move(s, "e2e4")
    manager.save(s)
    assert len(manager._remember_row(*older).engine.move_history) == 1
    assert len(manager.reload_from_db("older-read").engine.move_history) == 1


@needs_pg
def test_without_local_mode_writes_are_unconditional():
    a, b = SessionManager(dsn=PG, local=False), SessionManager(dsn=PG, local=False)
    s = _started_game("shared")
    a.save(s)
    stale = b.reload_from_db("shared")
    _move(s, "e2e4")
    a.save(s)
    b.save(stale)                         # as before: the last write wins
    assert not b.reload_from_db("shared").engine.move_history


def _coordination(local):
    c = coord.PostgresCoordination.__new__(coord.PostgresCoordination)
    c.local, c._local_locks, c._local_locks_guard = local, {}, threading.Lock()
    c._published, c._listener = {}, None
    return c


def test_local_game_lock_is_exclusive_and_times_out():
    c = _coordination(local=True)
    with c.session_lock("session:x", timeout=1) as first:
        assert first
        started = time.monotonic()
        with c.session_lock("session:x", timeout=0.2) as second:
            assert not second
        assert time.monotonic() - started >= 0.2
        with c.session_lock("session:y", timeout=0.2) as other:
            assert other                  # another game is not blocked
    with c.session_lock("session:x", timeout=0.2) as again:
        assert again                      # released


def test_a_published_event_wakes_this_process_without_a_query():
    c = _coordination(local=True)

    class Cursor:
        def execute(self, *args): pass
        def fetchone(self): return {"id": 41}

    class Statement:
        def __enter__(self): return Cursor()
        def __exit__(self, *exc): return False
    c.statement = Statement
    c.queries = 0

    def event_after(channel, after_id):
        c.queries += 1
        return None
    c.event_after = event_after

    class Listener(coord.EventListener):
        def __init__(self):
            self._waiters, self._lock, self.healthy = {}, threading.Lock(), True
    c._listener, c._listener_lock = Listener(), threading.Lock()

    async def scenario():
        waiter = asyncio.create_task(coord.wait_for_event(c, "notify:session:z", 7, timeout=5))
        await asyncio.sleep(0.05)
        queries = c.queries
        assert c.publish("notify:session:z") == 41
        assert await asyncio.wait_for(waiter, 1) == 41
        return queries, c.queries
    before, after = asyncio.run(scenario())
    assert before == after == 1           # only the catch-up check before waiting
    assert c.published_here("notify:session:z", 41)
    assert not c.published_here("notify:session:z", 42)


def test_built_scripts_are_cached_for_a_year_and_images_for_a_day(tmp_path):
    (tmp_path / "index-2e4e2a86.js").write_text("x")
    (tmp_path / "arena-passport.png").write_bytes(b"png")
    app = Starlette(routes=[Mount("/assets", _CachedStaticFiles(directory=tmp_path))])
    client = TestClient(app)
    assert client.get("/assets/index-2e4e2a86.js").headers["cache-control"] == \
        "public, max-age=31536000, immutable"
    assert client.get("/assets/arena-passport.png").headers["cache-control"] == "public, max-age=86400"
    assert client.get("/assets/missing.js").status_code == 404


def test_a_refused_write_is_a_conflict_the_client_retries():
    response = asyncio.run(_stale_session(None, StaleSession("g")))
    assert response.status_code == 409
    # The browser retries 409s whose detail starts this way (services/api.ts).
    assert b'"detail":"Another game action' in response.body
