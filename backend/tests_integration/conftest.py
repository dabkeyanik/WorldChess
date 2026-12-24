"""Endpoint tests against a real PostgreSQL database.

These exercise locking, persistence and authorization through HTTP, which the
mocked unit suite cannot.  Point WORLDCHESS_TEST_DATABASE_URL at a disposable
database to run them (CI provides one); without it every test is skipped.

    WORLDCHESS_TEST_DATABASE_URL=postgresql://localhost/wc_test \\
        python -m pytest tests_integration -q
"""

import os
import uuid

import pytest

TEST_DSN = os.environ.get("WORLDCHESS_TEST_DATABASE_URL")
if TEST_DSN:
    os.environ["DATABASE_URL"] = TEST_DSN


def pytest_collection_modifyitems(config, items):
    if TEST_DSN:
        return
    skip = pytest.mark.skip(reason="WORLDCHESS_TEST_DATABASE_URL is not set")
    for item in items:
        item.add_marker(skip)


@pytest.fixture
def client():
    from fastapi.testclient import TestClient
    from app import app
    from app.rate_limit import limiter

    limiter.reset()
    # A unique client address per test keeps rate-limit buckets independent.
    return TestClient(app, headers={"X-Forwarded-For": f"198.51.100.{uuid.uuid4().int % 250}"})


class Game:
    """A two-seat game driven through the public API."""

    def __init__(self, client, white="USA", black="UK", start=True):
        self.c = client
        self.white_id = f"player_w{uuid.uuid4().hex[:8]}"
        self.black_id = f"player_b{uuid.uuid4().hex[:8]}"
        self.sid = client.post("/api/session", json={}).json()["session_id"]
        self.white_token = self.join(self.white_id).json()["player_token"]
        self.black_token = self.join(self.black_id).json()["player_token"]
        if start:
            assert self.act("white", "ready", country=white).status_code == 200
            assert self.act("black", "ready", country=black).json()["status"] == "playing"

    def join(self, player_id, **extra):
        return self.c.post(f"/api/session/{self.sid}/join", json={"player_id": player_id, **extra})

    def token(self, color):
        return self.white_token if color == "white" else self.black_token

    def pid(self, color):
        return self.white_id if color == "white" else self.black_id

    def act(self, color, endpoint, **body):
        return self.c.post(f"/api/session/{self.sid}/{endpoint}",
                           json={"player_color": color, "player_id": self.pid(color), **body},
                           headers={"X-Player-Token": self.token(color)})

    def state(self):
        return self.c.get(f"/api/session/{self.sid}", params={"player_id": self.white_id},
                          headers={"X-Player-Token": self.white_token}).json()

    def first_pawn_push(self):
        pieces = self.state()["game_state"]["pieces"]
        src = sorted(p["position"] for p in pieces if p["color"] == "white" and p["type"] == "pawn")[0]
        return src, f"{src[0]}{int(src[1]) + 1}"

    def move(self, src, dst, color="white"):
        return self.c.post(f"/api/session/{self.sid}/move",
                           json={"from": src, "to": dst, "player_id": self.pid(color)},
                           headers={"X-Player-Token": self.token(color)})


@pytest.fixture
def game(client):
    return Game(client)
