"""Supabase token checks tolerate small clock differences and refuse bad tokens."""
import time

import jwt

from app import auth


def _token(secret, issued_in=0, **extra):
    now = int(time.time()) + issued_in
    return jwt.encode({"sub": "u1", "aud": "authenticated", "iat": now, "exp": now + 3600, **extra}, secret, algorithm="HS256")


def test_token_issued_a_moment_ahead_of_our_clock_is_accepted(monkeypatch):
    monkeypatch.setattr(auth, "SUPABASE_JWT_SECRET", "s" * 32)
    assert auth.decode_token(_token("s" * 32, issued_in=30))["sub"] == "u1"


def test_wrong_secret_and_garbage_are_refused(monkeypatch):
    monkeypatch.setattr(auth, "SUPABASE_JWT_SECRET", "s" * 32)
    assert auth.decode_token(_token("x" * 32)) is None
    assert auth.decode_token("not-a-token") is None
