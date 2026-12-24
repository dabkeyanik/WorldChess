"""Both players' friends streams refresh after every friend or invite action.

Found by playing with two logged-in accounts: accepting a game invite left the
invite (and the red badge) on the accepter's screen, and declining or
cancelling a friend request never reached the other player.
"""

import time
import uuid

import jwt
import pytest

SECRET = "integration-test-secret-0123456789abcdef"


@pytest.fixture
def accounts(client, monkeypatch):
    from app import auth

    monkeypatch.setattr(auth, "SUPABASE_JWT_SECRET", SECRET)
    # No JWKS lookups: the asymmetric path must fail fast and fall through.
    monkeypatch.setattr(auth._jwks_client, "get_signing_key_from_jwt",
                        lambda token: (_ for _ in ()).throw(RuntimeError("offline")))

    def make(name):
        uid = str(uuid.uuid4())
        now = int(time.time())
        token = jwt.encode({"sub": uid, "aud": "authenticated", "email": f"{uid}@example.test",
                            "iat": now, "exp": now + 600},
                           SECRET, algorithm="HS256")
        headers = {"Authorization": f"Bearer {token}"}
        r = client.post("/api/auth/profile", json={"username": f"{name}{uid[:6]}"}, headers=headers)
        assert r.status_code == 201, r.text
        return uid, headers

    return make("alice"), make("bob")


@pytest.fixture
def notified(monkeypatch):
    from app.controllers import friends

    seen = []
    monkeypatch.setattr(friends, "_notify", seen.append)
    return seen


def test_declining_a_friend_request_refreshes_both_players(client, accounts, notified):
    (alice, alice_h), (bob, bob_h) = accounts
    req = client.post("/api/friends/request", json={"target_id": bob}, headers=alice_h).json()
    notified.clear()
    assert client.post(f"/api/friends/request/{req['id']}/decline", headers=bob_h).status_code == 200
    assert set(notified) == {alice, bob}


def test_cancelling_a_friend_request_refreshes_both_players(client, accounts, notified):
    (alice, alice_h), (bob, bob_h) = accounts
    req = client.post("/api/friends/request", json={"target_id": bob}, headers=alice_h).json()
    notified.clear()
    assert client.delete(f"/api/friends/request/{req['id']}", headers=alice_h).status_code == 200
    assert set(notified) == {alice, bob}


def test_accepting_a_game_invite_refreshes_the_accepter(client, accounts, notified):
    (alice, alice_h), (bob, bob_h) = accounts
    req = client.post("/api/friends/request", json={"target_id": alice}, headers=bob_h).json()
    client.post(f"/api/friends/request/{req['id']}/accept", headers=alice_h)
    sid = client.post("/api/session", json={}).json()["session_id"]
    invite = client.post("/api/friends/invite", json={"to_id": alice, "session_id": sid},
                         headers=bob_h).json()
    notified.clear()
    r = client.post(f"/api/friends/invite/{invite['id']}/respond", json={"status": "accepted"},
                    headers=alice_h)
    assert r.status_code == 200
    assert set(notified) == {alice, bob}
    from app.state import user_db
    assert user_db.get_pending_invites(alice) == []


def test_removing_a_friend_refreshes_both_players(client, accounts, notified):
    (alice, alice_h), (bob, bob_h) = accounts
    req = client.post("/api/friends/request", json={"target_id": bob}, headers=alice_h).json()
    client.post(f"/api/friends/request/{req['id']}/accept", headers=bob_h)
    notified.clear()
    assert client.delete(f"/api/friends/friend/{bob}", headers=alice_h).status_code == 200
    assert set(notified) == {alice, bob}
