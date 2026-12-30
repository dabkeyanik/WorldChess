"""Regressions from the 2026-12-29 gameplay audit (real Postgres)."""

import uuid

from tests_integration.conftest import Game


def _archived(session_id):
    from app.state import user_db
    with user_db._db() as cur:
        cur.execute("SELECT result FROM wc_games WHERE session_id=%s", (session_id,))
        return [row["result"] for row in cur.fetchall()]


def test_the_cartel_boss_is_chosen_once_before_colombia_moves(client):
    game = Game(client, white="COLOMBIA", black="UK")
    src, dst = game.first_pawn_push()
    early = game.move(src, dst)
    assert early.status_code == 409 and "El Dorado" in early.json()["detail"]
    assert game.act("white", "cartel-boss", position="b2").status_code == 200
    assert game.move(src, dst).status_code == 200
    # Picking again, on either turn, would let any piece about to reach the
    # target square become the Boss.
    assert game.act("white", "cartel-boss", position="g1").status_code == 409
    from app.state import session_manager
    boss = session_manager.get_session(game.sid).engine.white_rules.cartel_boss
    assert boss.position.to_notation() == "b2"


def test_a_move_sent_after_the_clock_ran_out_loses_on_time(client):
    from app.state import session_manager
    game = Game(client, white="NORMAL", black="RUSSIA")
    for color, (src, dst) in zip(["white", "black", "white", "black"],
                                 [("e2", "e4"), ("f7", "f6"), ("d1", "h5"), ("g7", "g5")]):
        assert game.move(src, dst, color).status_code == 200
    session = session_manager.get_session(game.sid)
    session.engine.turn_start -= session.engine.white_time + 5   # White's flag has fallen
    session_manager.save(session)
    late = game.move("h5", "e8")                                  # would capture the king
    assert late.status_code == 409 and "time" in late.json()["detail"]
    state = game.state()
    assert state["status"] == "finished"
    assert (state["game_state"]["termination_reason"], state["game_state"]["winner"]) == ("timeout", "black")


def test_a_draw_the_bot_accepts_is_kept_in_history(client):
    from app.state import session_manager, user_db
    host = f"u{uuid.uuid4().hex[:10]}"
    user_db.create_user(host, "t" + host[:9], host + "@example.test")
    sid = client.post("/api/session", json={}).json()["session_id"]
    token = client.post(f"/api/session/{sid}/join", json={"player_id": host}).json()["player_token"]
    headers = {"X-Player-Token": token}
    assert client.post(f"/api/session/{sid}/join-bot", json={"difficulty": "easy"}, headers=headers).status_code == 200
    client.post(f"/api/session/{sid}/ready", json={"player_color": "white", "country": "USA", "player_id": host},
                headers=headers)
    session = session_manager.get_session(sid)
    for piece in list(session.engine.board.get_all_pieces(session.engine.black_rules.color)):
        if piece.type.value in ("queen", "rook"):
            session.engine.board.remove_piece(piece.position)   # the bot is far behind: it accepts
    session_manager.save(session)
    r = client.post(f"/api/session/{sid}/draw", json={"player_color": "white", "player_id": host, "action": "offer"},
                    headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["game_state"]["termination_reason"] == "draw_agreement"
    assert _archived(sid) == ["draw"]


def test_open_games_list_shows_each_games_clock(client):
    sid = client.post("/api/session", json={"public": True, "time_seconds": 600,
                                            "increment_seconds": 0}).json()["session_id"]
    assert client.post(f"/api/session/{sid}/join",
                       json={"player_id": f"player_{uuid.uuid4().hex[:8]}"}).status_code == 200
    listed = {g["session_id"]: g for g in client.get("/api/lobby").json()["sessions"]}
    assert listed[sid]["time_seconds"] == 600 and listed[sid]["increment_seconds"] == 0
