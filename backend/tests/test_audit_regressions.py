"""Regression tests for the 2026-12 functionality audit (pure / mocked-DB parts).

Endpoint behaviour against a real database lives in tests_integration/.
"""

from unittest.mock import patch

from starlette.requests import Request

from app.models.session import GameSession, SessionManager
from app.api import BOT_PLAYER_ID, _build_pvp_rematch_session


def _request(headers=None, client=("10.0.0.1", 1234)):
    raw = [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
    return Request({"type": "http", "headers": raw, "client": client,
                    "method": "GET", "path": "/"})


# ── Analysis was unreachable ─────────────────────────────────────────────────

def test_analysis_cache_key_is_computable():
    """blake2b `person` is capped at 16 bytes; the old 18-byte value made every
    analysis and review request raise ValueError."""
    from app.services.analysis_gateway import _cache_key, _CACHE_PERSON

    assert len(_CACHE_PERSON) <= 16
    key = _cache_key("position", {"position_hash": "abc", "depth": 3})
    assert key.startswith("analysis:v3:position:")
    assert key == _cache_key("position", {"depth": 3, "position_hash": "abc"})


# ── Rate limits were never applied ───────────────────────────────────────────

def test_every_rate_limited_route_registers_the_limited_wrapper():
    """`@limiter.limit` placed above `@router.post` let the router register the
    raw function, so the limit never ran."""
    from app import app
    from app.rate_limit import limiter

    limited = set(limiter._route_limits)
    assert limited, "expected rate-limited routes"
    registered = set()
    for route in app.routes:
        endpoint = getattr(route, "endpoint", None)
        if endpoint is None:
            continue
        name = f"{endpoint.__module__}.{endpoint.__name__}"
        if name in limited:
            # slowapi's wrapper keeps the original under __wrapped__.
            assert hasattr(endpoint, "__wrapped__"), f"{route.path} bypasses its rate limit"
            registered.add(name)
    assert registered == limited


def test_all_routers_share_one_limiter():
    from app import app
    from app.rate_limit import limiter
    from app.controllers import game, friends, matchmaking

    assert app.state.limiter is limiter
    assert game.limiter is friends.limiter is matchmaking.limiter is limiter


def test_rate_limit_key_is_the_client_behind_the_proxy():
    """Behind Render's proxy every request comes from the proxy address; keying
    on it would make one bucket for the whole site."""
    from app.rate_limit import client_ip

    assert client_ip(_request({"X-Forwarded-For": "203.0.113.9, 10.1.1.1"})) == "203.0.113.9"
    assert client_ip(_request()) == "10.0.0.1"


# ── Seat credentials ─────────────────────────────────────────────────────────

def test_seat_without_credential_authorizes_nobody():
    session = GameSession("no-credential")
    session.black_player_id = BOT_PLAYER_ID          # how join-bot seats the bot
    assert not session.verify_player_token("black", None)
    assert not session.verify_player_token("black", "anything")


def test_reserved_seat_is_only_claimed_with_explicit_permission():
    session = GameSession("reserved")
    session.white_player_id = "public-user-id"

    assert session.add_player("public-user-id") == (False, None, None)
    added, color, token = session.add_player("public-user-id", claim_reserved=True)
    assert added and color == "white" and token
    # Once claimed, the credential is required and claiming again is refused.
    assert session.add_player("public-user-id", claim_reserved=True) == (False, None, None)
    assert session.add_player("public-user-id", token)[:2] == (True, "white")


def test_pvp_rematch_records_the_game_that_proves_identity():
    original = GameSession("finished-game")
    original.white_player_id, original.black_player_id = "a", "b"
    rematch = _build_pvp_rematch_session(original)
    assert rematch.rematch_of == "finished-game"


# ── Lost writes ──────────────────────────────────────────────────────────────

def test_save_writes_the_mutated_object_not_the_current_cache_entry():
    """A concurrent reload replaced the cache entry between a move and its
    save; saving by id then persisted the pre-move position."""
    manager = SessionManager()
    manager._dsn = "postgresql://test"
    mutated = GameSession("race")
    mutated.status = "playing"
    stale = GameSession("race")
    manager.sessions["race"] = stale  # what a concurrent reload leaves behind

    with patch.object(manager, "_upsert") as upsert:
        manager.save(mutated)

    upsert.assert_called_once_with(mutated)
    assert manager.sessions["race"] is mutated
