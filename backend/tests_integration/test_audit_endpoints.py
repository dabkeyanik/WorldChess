"""Endpoint regressions from the 2026-12 functionality audit (real Postgres)."""

import threading
import time
import uuid

import pytest

from tests_integration.conftest import Game


# ── 1. Analysis and review crashed on every request ──────────────────────────

def test_finished_game_can_be_analysed_and_reviewed(client, game):
    game.act("white", "resign")
    analysis = client.get(f"/api/session/{game.sid}/analysis", params={"depth": 1, "ply": 0})
    assert analysis.status_code == 200, analysis.text
    assert "best_move" in analysis.json()
    review = client.get(f"/api/session/{game.sid}/review")
    assert review.status_code == 200, review.text


def test_finished_game_explains_its_moves_positionally(client):
    game = Game(client, white="USA", black="UK")
    assert game.move("e2", "e4").status_code == 200
    game.act("white", "resign")
    notes = client.get(f"/api/session/{game.sid}/move-notes", params={"ply": 1})
    assert notes.status_code == 200, notes.text
    assert any("centre" in reason for reason in notes.json()["reasons"])
    assert client.get(f"/api/session/{game.sid}/move-notes", params={"ply": 5}).status_code == 400


def test_live_game_has_no_move_notes(client):
    game = Game(client, white="USA", black="UK")
    assert game.move("e2", "e4").status_code == 200
    assert client.get(f"/api/session/{game.sid}/move-notes", params={"ply": 1}).status_code == 403


# ── 2. Rate limits ───────────────────────────────────────────────────────────

def test_create_session_rate_limit_is_enforced(client):
    codes = [client.post("/api/session", json={}).status_code for _ in range(21)]
    assert codes[:20] == [200] * 20
    assert codes[20] == 429


def test_rate_limits_are_per_client_not_per_proxy(client):
    for _ in range(20):
        client.post("/api/session", json={})
    other = client.post("/api/session", json={}, headers={"X-Forwarded-For": "192.0.2.77"})
    assert other.status_code == 200


# ── 3. Anyone could move for any player through /bot-move ────────────────────

def test_bot_move_is_refused_in_a_game_without_a_bot(client, game):
    for headers in ({}, {"X-Player-Token": game.white_token}):
        r = client.post(f"/api/session/{game.sid}/bot-move", json={"bot_color": "white"}, headers=headers)
        assert r.status_code == 403
    assert game.state()["game_state"]["move_count"] == 0


def _bot_game(client, difficulty="easy"):
    host = f"player_h{uuid.uuid4().hex[:8]}"
    sid = client.post("/api/session", json={}).json()["session_id"]
    token = client.post(f"/api/session/{sid}/join", json={"player_id": host}).json()["player_token"]
    r = client.post(f"/api/session/{sid}/join-bot", json={"difficulty": difficulty},
                    headers={"X-Player-Token": token})
    assert r.status_code == 200, r.text
    return sid, host, token


def test_bot_move_requires_the_human_seat_and_the_bot_side(client):
    sid, host, token = _bot_game(client)
    client.post(f"/api/session/{sid}/ready", json={"player_color": "white", "country": "USA",
                "player_id": host}, headers={"X-Player-Token": token})
    # White (the human) to move: the bot may not move for the human.
    r = client.post(f"/api/session/{sid}/bot-move", json={"bot_color": "white"},
                    headers={"X-Player-Token": token})
    assert r.status_code == 403
    pieces = client.get(f"/api/session/{sid}").json()["game_state"]["pieces"]
    src = sorted(p["position"] for p in pieces if p["color"] == "white" and p["type"] == "pawn")[0]
    dst = f"{src[0]}{int(src[1]) + 1}"
    assert client.post(f"/api/session/{sid}/move", json={"from": src, "to": dst, "player_id": host},
                       headers={"X-Player-Token": token}).status_code == 200
    # A stranger cannot trigger the bot's turn; the human can.
    assert client.post(f"/api/session/{sid}/bot-move", json={"bot_color": "black"}).status_code == 403
    r = client.post(f"/api/session/{sid}/bot-move", json={"bot_color": "black"},
                    headers={"X-Player-Token": token})
    assert r.status_code == 200, r.text
    assert r.json()["move_count"] == 2


def test_nobody_can_join_as_the_bot_or_move_for_it(client):
    sid, host, token = _bot_game(client)
    assert client.post(f"/api/session/{sid}/join", json={"player_id": "worldchess_bot"}).status_code == 403
    client.post(f"/api/session/{sid}/ready", json={"player_color": "white", "country": "USA",
                "player_id": host}, headers={"X-Player-Token": token})
    r = client.post(f"/api/session/{sid}/move", json={"from": "a7", "to": "a6", "player_id": "worldchess_bot"})
    assert r.status_code == 403


# ── 4. Live games could be analysed (and leaked the El Dorado piece) ─────────────

def test_live_game_cannot_be_analysed_or_reviewed(client):
    game = Game(client, white="COLOMBIA", black="UK")
    analysis = client.get(f"/api/session/{game.sid}/analysis", params={"depth": 1})
    assert analysis.status_code == 403
    assert "engine_state" not in analysis.text
    assert client.get(f"/api/session/{game.sid}/review").status_code == 403


# ── 5. Moves were lost when a reload raced the save ──────────────────────────

def test_move_survives_a_concurrent_reload(client, game):
    from app.state import session_manager

    original_save = session_manager.save
    raced = threading.Event()

    def reload_then_save(target=None):
        # A GET /session or stream refresh lands after the move is applied in
        # memory but before it is saved, replacing the cache entry.
        if not raced.is_set():
            raced.set()
            session_manager.reload_from_db(game.sid)
        return original_save(target)

    src, dst = game.first_pawn_push()
    session_manager.save = reload_then_save
    try:
        r = game.move(src, dst)
    finally:
        session_manager.save = original_save
    assert raced.is_set()
    assert r.status_code == 200 and r.json()["move_count"] == 1
    stored = game.state()["game_state"]
    assert stored["move_count"] == 1 and stored["current_player"] == "black"


def test_ready_ups_from_both_players_at_once_both_count(client):
    for _ in range(5):
        g = Game(client, start=False)
        results = {}

        def ready(color, country):
            results[color] = g.act(color, "ready", country=country).status_code

        threads = [threading.Thread(target=ready, args=("white", "USA")),
                   threading.Thread(target=ready, args=("black", "UK"))]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert results == {"white": 200, "black": 200}
        assert g.state()["status"] == "playing"


# ── 6. Actions failed with 409 instead of waiting for the game lock ──────────

def _hold_lock(session_id, seconds):
    from app.state import coordination

    held = threading.Event()

    def hold():
        with coordination.advisory_lock(f"session:{session_id}") as acquired:
            assert acquired
            held.set()
            time.sleep(seconds)

    thread = threading.Thread(target=hold)
    thread.start()
    held.wait(5)
    return thread


def test_move_waits_for_a_brief_concurrent_action(client, game):
    src, dst = game.first_pawn_push()
    holder = _hold_lock(game.sid, 0.6)
    try:
        r = game.move(src, dst)
    finally:
        holder.join()
    assert r.status_code == 200, r.text


def test_legal_moves_do_not_need_the_game_lock(client, game):
    src, _ = game.first_pawn_push()
    holder = _hold_lock(game.sid, 1.0)
    try:
        started = time.monotonic()
        r = client.get(f"/api/session/{game.sid}/legal-moves/{src}")
        elapsed = time.monotonic() - started
    finally:
        holder.join()
    assert r.status_code == 200 and r.json()["legal_moves"]
    assert elapsed < 0.9


# ── 7. Rematch seats could be claimed with a public player id ────────────────

def _agree_to_rematch(game):
    game.act("white", "resign")
    game.act("white", "rematch")
    new_sid = game.act("black", "rematch").json()["rematch_session_id"]
    assert new_sid
    return new_sid


def test_stranger_cannot_claim_a_rematch_seat(client, game):
    new_sid = _agree_to_rematch(game)
    public = client.get(f"/api/session/{game.sid}").json()
    stolen = client.post(f"/api/session/{new_sid}/join", json={"player_id": public["white_player_id"]})
    assert stolen.status_code == 403
    forged = client.post(f"/api/session/{new_sid}/join", json={
        "player_id": public["white_player_id"], "previous_player_token": "guess"})
    assert forged.status_code == 403
    # The other player's credential does not prove this player's identity.
    crossed = client.post(f"/api/session/{new_sid}/join", json={
        "player_id": game.white_id, "previous_player_token": game.black_token})
    assert crossed.status_code == 403


def test_both_players_claim_their_swapped_rematch_seats(client, game):
    new_sid = _agree_to_rematch(game)
    w = client.post(f"/api/session/{new_sid}/join", json={
        "player_id": game.white_id, "previous_player_token": game.white_token})
    b = client.post(f"/api/session/{new_sid}/join", json={
        "player_id": game.black_id, "previous_player_token": game.black_token})
    assert (w.status_code, w.json()["player_color"]) == (200, "black")
    assert (b.status_code, b.json()["player_color"]) == (200, "white")
    # A repeated join (stream event + button) with the new credential is harmless.
    again = client.post(f"/api/session/{new_sid}/join", json={
        "player_id": game.white_id, "player_token": w.json()["player_token"],
        "previous_player_token": game.white_token})
    assert again.status_code == 200 and again.json()["player_color"] == "black"


def test_bot_rematch_seat_is_claimed_by_proof(client):
    sid, host, token = _bot_game(client)
    client.post(f"/api/session/{sid}/ready", json={"player_color": "white", "country": "USA",
                "player_id": host}, headers={"X-Player-Token": token})
    client.post(f"/api/session/{sid}/resign", json={"player_color": "white", "player_id": host},
                headers={"X-Player-Token": token})
    new_sid = client.post(f"/api/session/{sid}/rematch", json={"player_color": "white", "player_id": host},
                          headers={"X-Player-Token": token}).json()["rematch_session_id"]
    assert client.post(f"/api/session/{new_sid}/join", json={"player_id": host}).status_code == 403
    r = client.post(f"/api/session/{new_sid}/join", json={"player_id": host, "previous_player_token": token})
    assert r.status_code == 200 and r.json()["player_color"] == "white"


# ── 8. Strangers could add a bot to someone else's lobby ─────────────────────

def test_only_the_host_can_add_a_bot(client):
    host = f"player_h{uuid.uuid4().hex[:8]}"
    sid = client.post("/api/session", json={"public": True}).json()["session_id"]
    token = client.post(f"/api/session/{sid}/join", json={"player_id": host}).json()["player_token"]
    assert client.post(f"/api/session/{sid}/join-bot", json={"difficulty": "easy"}).status_code == 403
    assert client.post(f"/api/session/{sid}/join-bot", json={"difficulty": "easy"},
                       headers={"X-Player-Token": "wrong"}).status_code == 403
    assert client.get(f"/api/session/{sid}").json()["black_player_id"] is None
    assert client.post(f"/api/session/{sid}/join-bot", json={"difficulty": "easy"},
                       headers={"X-Player-Token": token}).status_code == 200


# ── Reading-only findings ────────────────────────────────────────────────────

def test_offerer_cannot_decline_their_own_draw(client, game):
    assert game.act("white", "draw", action="offer").status_code == 200
    assert game.act("white", "draw", action="decline").status_code == 400
    assert game.state()["draw_offered_by"] == "white"
    assert game.act("black", "draw", action="decline").status_code == 200


def test_forfeit_rechecks_the_authoritative_row(client, game):
    """The auto-forfeit loop acted on a stale snapshot without the game lock."""
    from app.controllers.game import _abandonment_due, _concede_if_due
    from app.state import session_manager

    stale = session_manager.reload_from_db(game.sid)
    stale.white_last_active = time.time() - 10_000   # snapshot says white left...
    assert _abandonment_due(stale, time.time())
    assert _concede_if_due(game.sid) is False          # ...but the stored row says present
    assert game.state()["status"] == "playing"


def test_second_player_joining_a_long_open_lobby_does_not_cancel_it(client):
    from app.state import session_manager

    host = f"player_h{uuid.uuid4().hex[:8]}"
    late = f"player_l{uuid.uuid4().hex[:8]}"
    sid = client.post("/api/session", json={}).json()["session_id"]
    host_token = client.post(f"/api/session/{sid}/join", json={"player_id": host}).json()["player_token"]
    # The lobby has been open for two minutes (both presence stamps date from
    # its creation), and the host is still here.
    s = session_manager.reload_from_db(sid)
    s.white_last_active = time.time()
    s.black_last_active = time.time() - 120
    session_manager.save(s)
    client.post(f"/api/session/{sid}/join", json={"player_id": late})
    r = client.post(f"/api/session/{sid}/heartbeat", json={"player_id": host},
                    headers={"X-Player-Token": host_token})
    assert r.status_code == 200 and not r.json().get("cancelled")


def test_players_who_queued_simultaneously_are_matched_on_their_next_poll(client):
    from app.state import coordination

    a, b = f"player_qa{uuid.uuid4().hex[:6]}", f"player_qb{uuid.uuid4().hex[:6]}"
    now = time.time()
    with coordination.transaction() as cur:
        cur.execute("DELETE FROM wc_matchmaking_queue WHERE queue_type='casual_choice'")
        # Both rows written by joins that each missed the other.
        for pid, joined in ((a, now - 2), (b, now - 1)):
            cur.execute("""INSERT INTO wc_matchmaking_queue
              (queue_type,player_id,username,time_seconds,increment_seconds,joined_at,expires_at)
              VALUES('casual_choice',%s,%s,900,0,%s,%s)""", (pid, pid, joined, now + 120))
    first = client.get("/api/queue/casual_choice/status", params={"player_id": b}).json()
    assert first["matched"] and first["player_color"] == "black"
    second = client.get("/api/queue/casual_choice/status", params={"player_id": a}).json()
    assert second["matched"] and second["session_id"] == first["session_id"]
    assert second["player_color"] == "white"


def test_simultaneous_queue_joins_pair_up(client):
    from app.state import coordination

    with coordination.transaction() as cur:
        cur.execute("DELETE FROM wc_matchmaking_queue WHERE queue_type='casual_random'")
    players = [f"player_s{uuid.uuid4().hex[:6]}" for _ in range(2)]
    results = {}

    def join(pid):
        results[pid] = client.post("/api/queue/casual_random", json={"player_id": pid}).json()

    threads = [threading.Thread(target=join, args=(p,)) for p in players]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    matched = [r for r in results.values() if r["matched"]]
    if not matched:  # the joins serialized without overlap: the next poll pairs them
        results = {p: client.get("/api/queue/casual_random/status", params={"player_id": p}).json()
                   for p in players}
        matched = [r for r in results.values() if r["matched"]]
    assert matched


def test_connection_pool_waits_instead_of_failing_under_load():
    from app.state import coordination

    errors = []

    def busy():
        try:
            with coordination.transaction() as cur:
                cur.execute("SELECT pg_sleep(0.2)")
        except Exception as exc:  # psycopg2 PoolError before the fix
            errors.append(exc)

    threads = [threading.Thread(target=busy) for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []


# ── Browser walkthrough findings ─────────────────────────────────────────────

def test_same_country_clash_only_turns_back_the_second_player(client):
    g = Game(client, start=False)
    assert g.act("white", "ready", country="USA").status_code == 200
    clash = g.act("black", "ready", country="USA")
    assert clash.status_code == 400
    assert "different" in clash.json()["detail"]
    state = g.state()
    assert state["white_ready"] is True and state["black_ready"] is False
    assert g.act("black", "ready", country="RUSSIA").json()["status"] == "playing"


def test_bot_rematch_keeps_the_difficulty_label(client):
    sid, host, token = _bot_game(client, difficulty="hard")
    client.post(f"/api/session/{sid}/ready", json={"player_color": "white", "country": "USA",
                "player_id": host}, headers={"X-Player-Token": token})
    client.post(f"/api/session/{sid}/resign", json={"player_color": "white", "player_id": host},
                headers={"X-Player-Token": token})
    new_sid = client.post(f"/api/session/{sid}/rematch", json={"player_color": "white", "player_id": host},
                          headers={"X-Player-Token": token}).json()["rematch_session_id"]
    assert client.get(f"/api/session/{new_sid}").json()["black_username"] == "Bot (Hard)"


@pytest.mark.parametrize("difficulty,label", [
    ("beginner", "Beginner"), ("casual", "Casual"), ("tough", "Tough"), ("master", "Master"),
])
def test_new_bot_levels_join_with_their_label(client, difficulty, label):
    sid, host, token = _bot_game(client, difficulty=difficulty)
    assert client.get(f"/api/session/{sid}").json()["black_username"] == f"Bot ({label})"


def test_unknown_bot_difficulty_is_rejected(client):
    host = f"player_h{uuid.uuid4().hex[:8]}"
    sid = client.post("/api/session", json={}).json()["session_id"]
    token = client.post(f"/api/session/{sid}/join", json={"player_id": host}).json()["player_token"]
    r = client.post(f"/api/session/{sid}/join-bot", json={"difficulty": "impossible"},
                    headers={"X-Player-Token": token})
    assert r.status_code == 400


# ── Locks are transaction-scoped (they must work behind a transaction pooler) ──

def test_advisory_lock_excludes_others_and_releases_its_transaction():
    from app.state import coordination

    with coordination.advisory_lock("test:xact-lock") as first:
        assert first
        with coordination.advisory_lock("test:xact-lock") as second:
            assert not second
    with coordination.advisory_lock("test:xact-lock") as again:
        assert again
    # A connection handed back to the pool is not left inside a transaction.
    conn = coordination._getconn()
    try:
        import psycopg2.extensions as ext
        assert conn.get_transaction_status() == ext.TRANSACTION_STATUS_IDLE
    finally:
        coordination._putconn(conn)


def test_many_lock_holders_publishing_at_once_do_not_exhaust_the_pool():
    # Every lock holder keeps its connection and then publishes, which needs
    # one more. With more holders than connections they used to wait on each
    # other until PoolExhausted (seen with six bot games starting together).
    from concurrent.futures import ThreadPoolExecutor
    from app.state import coordination

    def act(i):
        with coordination.advisory_lock(f"test:burst:{i}", timeout=8) as acquired:
            assert acquired
            time.sleep(0.05)
            coordination.publish(f"test:burst:{i}")
        return True

    started = time.monotonic()
    with ThreadPoolExecutor(8) as pool:
        assert all(pool.map(act, range(8)))
    assert time.monotonic() - started < 5


# ── Premoves ──

def _premove(game, color, frm, to):
    return game.c.post(f"/api/session/{game.sid}/premove",
                       json={"player_id": game.pid(color), "from": frm, "to": to},
                       headers={"X-Player-Token": game.token(color)})


def _view(game, color):
    return game.c.get(f"/api/session/{game.sid}", params={"player_id": game.pid(color)},
                      headers={"X-Player-Token": game.token(color)}).json()


def test_premove_is_played_the_moment_the_opponent_moves(client):
    game = Game(client, white="USA", black="GERMANY")
    assert _premove(game, "black", "a7", "a6").json()["premoves"][0]["to"] == "a6"
    assert _view(game, "black")["my_premoves"][0]["to"] == "a6"
    assert _view(game, "white")["my_premoves"] == []          # private to its owner
    src, dst = game.first_pawn_push()
    state = game.move(src, dst).json()
    assert state["move_count"] == 2 and state["current_player"] == "white"
    assert any(p["position"] == "a6" and p["color"] == "black" for p in state["pieces"])
    assert _view(game, "black")["my_premoves"] == []


def test_premove_is_refused_on_your_own_turn_and_can_be_cancelled(client):
    game = Game(client, white="USA", black="GERMANY")
    assert _premove(game, "white", "a2", "a3").status_code == 409
    assert _premove(game, "black", "a7", "a6").status_code == 200
    cleared = client.delete(f"/api/session/{game.sid}/premove", params={"player_id": game.black_id},
                            headers={"X-Player-Token": game.black_token})
    assert cleared.json()["premoves"] == []
    src, dst = game.first_pawn_push()
    assert game.move(src, dst).json()["current_player"] == "black"


def test_premove_needs_the_seat_token(client):
    game = Game(client, white="USA", black="GERMANY")
    forged = client.post(f"/api/session/{game.sid}/premove",
                         json={"player_id": game.black_id, "from": "a7", "to": "a6"},
                         headers={"X-Player-Token": "nope"})
    assert forged.status_code == 403


def test_responses_never_reveal_the_opponents_cartel_boss(client):
    game = Game(client, white="USA", black="COLOMBIA")
    boss = game.act("black", "cartel-boss", position="b7")
    assert boss.status_code == 200, boss.text
    assert boss.json()["black_cartel_boss"] == "b7"            # the owner sees their own
    src, dst = game.first_pawn_push()
    moved = game.move(src, dst).json()
    assert moved["black_cartel_boss"] is None                  # the mover (white) does not
    offered = game.act("white", "draw", action="offer").json()
    assert offered["game_state"]["black_cartel_boss"] is None
    assert _view(game, "white")["game_state"]["black_cartel_boss"] is None
    assert _view(game, "black")["game_state"]["black_cartel_boss"] == "b7"


def test_a_new_premove_replaces_the_queued_one(client):
    game = Game(client, white="USA", black="GERMANY")
    assert _premove(game, "black", "a7", "a6").status_code == 200
    replaced = _premove(game, "black", "h7", "h6").json()["premoves"]
    assert [(p["from"], p["to"]) for p in replaced] == [("h7", "h6")]
    src, dst = game.first_pawn_push()
    state = game.move(src, dst).json()
    black = {p["position"] for p in state["pieces"] if p["color"] == "black"}
    assert "h6" in black and "a6" not in black
