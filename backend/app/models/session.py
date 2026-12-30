"""
Game session management for multiplayer.

Sessions are held in memory for fast access and written through to a
Postgres table (game_sessions) for persistence across restarts and
across multiple uvicorn workers.
"""

import json
import logging
import os
import pickle
import random
import secrets
import hashlib
import hmac
import time
import uuid
from typing import Dict, List, Optional

import psycopg2
from psycopg2 import Binary

from .types import Country
from .engine import GameEngine

log = logging.getLogger(__name__)
_ENGINE_JSON_MAGIC = b"WCJSON1\n"


class StaleSession(Exception):
    """Another server wrote the game since this one last read it (SESSION_CACHE=local).

    Nothing was saved. The caller's cached copy is dropped, so the next request
    reads the game from the database again.
    """


# ---------------------------------------------------------------------------
# GameSession
# ---------------------------------------------------------------------------

class GameSession:
    """Manages a single game session."""

    def __init__(self, session_id: Optional[str] = None,
                 initial_time_seconds: int = 900, increment_seconds: int = 0):
        self.session_id = session_id or str(uuid.uuid4())
        self.white_player_id: Optional[str] = None
        self.black_player_id: Optional[str] = None
        self.white_player_token_hash: Optional[str] = None
        self.black_player_token_hash: Optional[str] = None
        self.engine: Optional[GameEngine] = None
        self.status = "waiting"  # waiting | playing | finished
        self.last_activity: float = time.time()
        self.spectators: set = set()
        self.rematch_session_id: Optional[str] = None
        # Set on a PvP rematch: the finished game whose seat credentials prove
        # who may claim the reserved seats here.
        self.rematch_of: Optional[str] = None
        self.rematch_requested_by: Optional[str] = None
        self.rematch_declined: bool = False
        self.white_country_choice: Optional[str] = None
        self.black_country_choice: Optional[str] = None
        self.white_ready: bool = False
        self.black_ready: bool = False
        self.draw_offered_by: Optional[str] = None
        self.bot_color: Optional[str] = None
        self.bot_depth: int = 3
        # Named level (see bot.BOT_LEVELS); bot_depth stays for older readers.
        self.bot_level: Optional[str] = None
        # Moves each player queued during the opponent's turn. Private: never
        # in to_dict(); each player sees only their own (my_premoves).
        self.premoves: Dict[str, List[dict]] = {"white": [], "black": []}
        self.public: bool = False
        self.white_username: Optional[str] = None
        self.black_username: Optional[str] = None
        self.white_last_active: float = time.time()
        self.black_last_active: float = time.time()
        self.game_type: str = 'casual_choice'
        self.white_ban: Optional[str] = None
        self.black_ban: Optional[str] = None
        self.elo_applied: bool = False
        self.white_elo_change: Optional[int] = None
        self.black_elo_change: Optional[int] = None
        self.white_glicko_rating: Optional[float] = None
        self.white_glicko_rd: Optional[float] = None
        self.black_glicko_rating: Optional[float] = None
        self.black_glicko_rd: Optional[float] = None
        self.initial_time_seconds = initial_time_seconds
        self.increment_seconds = increment_seconds

    def touch(self) -> None:
        self.last_activity = time.time()

    def add_spectator(self, player_id: str) -> None:
        self.spectators.add(player_id)

    @staticmethod
    def _hash_player_token(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    def verify_player_token(self, color: str, token: Optional[str]) -> bool:
        expected = (self.white_player_token_hash if color == "white"
                    else self.black_player_token_hash)
        # A seat with no credential (a reserved rematch seat, or the bot's seat)
        # authorizes nobody.  Reserved seats are claimed explicitly through
        # add_player(..., claim_reserved=True) after the caller proves identity.
        if expected is None or not token:
            return False
        return hmac.compare_digest(expected, self._hash_player_token(token))

    def _issue_player_token(self, color: str) -> str:
        token = secrets.token_urlsafe(32)
        digest = self._hash_player_token(token)
        if color == "white":
            self.white_player_token_hash = digest
        else:
            self.black_player_token_hash = digest
        return token

    def seat_reserved_without_credential(self, color: str) -> bool:
        player = self.white_player_id if color == "white" else self.black_player_id
        digest = (self.white_player_token_hash if color == "white"
                  else self.black_player_token_hash)
        return bool(player) and digest is None

    def add_player(self, player_id: str, existing_token: Optional[str] = None,
                   claim_reserved: bool = False):
        """Return (added, color, newly_issued_token).

        ``claim_reserved`` lets the caller claim a seat reserved for this
        player id that has no credential yet; the caller must already have
        verified the claimant's identity.
        """
        for color in ("white", "black"):
            seat_id = self.white_player_id if color == "white" else self.black_player_id
            if seat_id != player_id:
                continue
            if self.seat_reserved_without_credential(color):
                if not claim_reserved:
                    return False, None, None
                return True, color, self._issue_player_token(color)
            if not self.verify_player_token(color, existing_token):
                return False, None, None
            return True, color, None
        if self.white_player_id is None:
            self.white_player_id = player_id
            return True, "white", self._issue_player_token("white")
        elif self.black_player_id is None:
            self.black_player_id = player_id
            return True, "black", self._issue_player_token("black")
        return False, None, None

    def start_game(self, white_country: Country, black_country: Country) -> bool:
        # Starting must be a one-way state transition. A repeated ready/start
        # request during play previously replaced the engine and reset the board.
        if self.status != "waiting" or self.engine is not None:
            return False
        if not self.white_player_id or not self.black_player_id:
            return False
        try:
            self.engine = GameEngine(
                white_country, black_country,
                initial_time_seconds=self.initial_time_seconds,
                increment_seconds=self.increment_seconds,
            )
            # Bot games, and friend games created with a 0-second clock, have no clock.
            self.engine.untimed = bool(self.bot_color) or self.initial_time_seconds == 0
            self.status = "playing"
            # Lobby time is not absence. Both players were present when the game
            # started, so the abandonment window must begin now.
            now = time.time()
            self.white_last_active = now
            self.black_last_active = now
            self.last_activity = now
            return True
        except ValueError:
            return False

    def spin_country(self) -> Country:
        return random.choice(list(Country))

    def to_dict(self) -> Dict:
        return {
            "session_id": self.session_id,
            "white_player_id": self.white_player_id,
            "black_player_id": self.black_player_id,
            "status": self.status,
            "game_state": self.engine.get_game_state() if self.engine else None,
            "rematch_session_id": self.rematch_session_id,
            "rematch_requested_by": self.rematch_requested_by,
            "rematch_declined": self.rematch_declined,
            "white_country_choice": self.white_country_choice,
            "black_country_choice": self.black_country_choice,
            "white_ready": self.white_ready,
            "black_ready": self.black_ready,
            "draw_offered_by": self.draw_offered_by,
            "bot_color": self.bot_color,
            "bot_depth": self.bot_depth,
            "bot_level": getattr(self, "bot_level", None),
            "public": self.public,
            "white_username": self.white_username,
            "black_username": self.black_username,
            "white_last_active": self.white_last_active,
            "black_last_active": self.black_last_active,
            "game_type": self.game_type,
            "white_ban": self.white_ban,
            "black_ban": self.black_ban,
            "white_elo_change": self.white_elo_change,
            "black_elo_change": self.black_elo_change,
            "white_glicko_rating": self.white_glicko_rating,
            "white_glicko_rd": self.white_glicko_rd,
            "black_glicko_rating": self.black_glicko_rating,
            "black_glicko_rd": self.black_glicko_rd,
            "initial_time_seconds": self.initial_time_seconds,
            "increment_seconds": self.increment_seconds,
        }


# ---------------------------------------------------------------------------
# Serialisation helpers
# ---------------------------------------------------------------------------

def _meta_dict(s: GameSession) -> dict:
    """Return all JSON-serialisable session fields (everything except the engine)."""
    return {
        "session_id": s.session_id,
        "white_player_id": s.white_player_id,
        "black_player_id": s.black_player_id,
        "white_player_token_hash": getattr(s, "white_player_token_hash", None),
        "black_player_token_hash": getattr(s, "black_player_token_hash", None),
        "status": s.status,
        "last_activity": s.last_activity,
        "spectators": list(s.spectators),
        "rematch_session_id": s.rematch_session_id,
        "rematch_of": getattr(s, "rematch_of", None),
        "rematch_requested_by": s.rematch_requested_by,
        "rematch_declined": s.rematch_declined,
        "white_country_choice": s.white_country_choice,
        "black_country_choice": s.black_country_choice,
        "white_ready": s.white_ready,
        "black_ready": s.black_ready,
        "draw_offered_by": s.draw_offered_by,
        "bot_color": s.bot_color,
        "bot_depth": s.bot_depth,
        "bot_level": getattr(s, "bot_level", None),
        "premoves": getattr(s, "premoves", None) or {"white": [], "black": []},
        "public": s.public,
        "white_username": s.white_username,
        "black_username": s.black_username,
        "white_last_active": s.white_last_active,
        "black_last_active": s.black_last_active,
        "game_type": s.game_type,
        "white_ban": s.white_ban,
        "black_ban": s.black_ban,
        "elo_applied": s.elo_applied,
        "white_elo_change": s.white_elo_change,
        "black_elo_change": s.black_elo_change,
        "white_glicko_rating": s.white_glicko_rating,
        "white_glicko_rd": s.white_glicko_rd,
        "black_glicko_rating": s.black_glicko_rating,
        "black_glicko_rd": s.black_glicko_rd,
        "initial_time_seconds": getattr(s, "initial_time_seconds", 900),
        "increment_seconds": getattr(s, "increment_seconds", 0),
    }


def _session_from_row(meta: dict, engine_bytes: Optional[bytes]) -> GameSession:
    """Reconstruct a GameSession from a Postgres row."""
    s = GameSession.__new__(GameSession)
    for k, v in meta.items():
        setattr(s, k, v)
    s.spectators = set(meta.get("spectators", []))
    s.rematch_of = meta.get("rematch_of")
    s.white_player_token_hash = meta.get("white_player_token_hash")
    s.black_player_token_hash = meta.get("black_player_token_hash")
    s.initial_time_seconds = int(meta.get("initial_time_seconds", 900))
    s.increment_seconds = int(meta.get("increment_seconds", 0))
    if not engine_bytes:
        s.engine = None
    else:
        raw = bytes(engine_bytes)
        if raw.startswith(_ENGINE_JSON_MAGIC):
            payload = json.loads(raw[len(_ENGINE_JSON_MAGIC):].decode("utf-8"))
            s.engine = GameEngine.from_persistence_dict(payload)
        else:
            # One-way compatibility for sessions saved before the JSON format.
            # The next save automatically migrates them.
            s.engine = pickle.loads(raw)
    if s.engine is not None and getattr(s, "bot_color", None):
        # Bot games started before clocks were removed become untimed too.
        s.engine.untimed = True
    return s


# ---------------------------------------------------------------------------
# SessionManager
# ---------------------------------------------------------------------------

_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS game_sessions (
    session_id   TEXT PRIMARY KEY,
    meta         JSONB        NOT NULL,
    engine_state BYTEA,
    updated_at   TIMESTAMPTZ  DEFAULT NOW()
);
"""


class SessionManager:
    """In-memory session cache with Postgres write-through persistence.

    With ``SESSION_CACHE=local`` (one server process, as on Render's free
    plan) this process's copy of a game is the current one: a reload rebuilds
    the session from the last row this process read or wrote, without a trip
    to the database, and every write is conditional on the row not having
    changed since (``updated_at``). If another server did write it, as can
    happen for a moment while a deploy hands over, the write is refused with
    ``StaleSession`` and the game is read again on the next request.
    """

    def __init__(self, dsn: Optional[str] = None, local: Optional[bool] = None):
        self.sessions: Dict[str, GameSession] = {}
        self.local = (os.environ.get("SESSION_CACHE") == "local") if local is None else local
        # session id -> (meta JSON, engine bytes, updated_at) last read or written
        self._rows: Dict[str, tuple] = {}
        self._dsn = dsn
        self._conn = None
        self._conn_used = 0.0
        if dsn:
            self._ensure_table()
            self._load_all()

    # ── Postgres connection ────────────────────────────────────────────────

    # A connection used this recently is trusted without a liveness check:
    # each check is a network round trip, and a bot move made several.
    _TRUST_SECONDS = 20.0

    def _get_conn(self):
        """Return a live psycopg2 connection, reconnecting if necessary."""
        now = time.monotonic()
        try:
            if self._conn and not self._conn.closed:
                if now - self._conn_used > self._TRUST_SECONDS:
                    self._conn.cursor().execute("SELECT 1")  # idle a while: check it
                self._conn_used = now
                return self._conn
        except Exception:
            pass
        if self._conn and not self._conn.closed:
            # A dead connection still counts against the database's client
            # limit until it is closed.
            try:
                self._conn.close()
            except Exception:
                pass
        self._conn = psycopg2.connect(self._dsn)
        self._conn.autocommit = True
        self._conn_used = now
        return self._conn

    def _ensure_table(self) -> None:
        try:
            conn = self._get_conn()
            with conn.cursor() as cur:
                cur.execute(_CREATE_TABLE_SQL)
        except Exception as e:
            log.error("Failed to create game_sessions table: %s", e)

    # ── Load ───────────────────────────────────────────────────────────────

    def _load_all(self) -> None:
        """Load all persisted sessions into memory on startup."""
        try:
            conn = self._get_conn()
            with conn.cursor() as cur:
                # Historical games live in wc_games. Only recent live-session
                # rows belong in RAM; loading the entire table on every worker
                # made memory usage grow forever with the site's history.
                cur.execute("""SELECT meta, engine_state, updated_at FROM game_sessions
                    WHERE updated_at >= NOW() - INTERVAL '2 hours'""")
                rows = cur.fetchall()
            for meta_raw, engine_bytes, updated_at in rows:
                try:
                    s = self._remember_row(meta_raw, engine_bytes, updated_at)
                    self.sessions[s.session_id] = s
                except Exception as e:
                    log.warning("Skipping unloadable session: %s", e)
            log.info("Loaded %d session(s) from Postgres", len(self.sessions))
        except Exception as e:
            log.error("Could not load sessions from Postgres: %s", e)

    def _load_one(self, session_id: str) -> Optional[GameSession]:
        """Fetch a single session from Postgres and cache it locally."""
        if not self._dsn:
            return None
        try:
            conn = self._get_conn()
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT meta, engine_state, updated_at FROM game_sessions WHERE session_id = %s",
                    (session_id,),
                )
                row = cur.fetchone()
            if not row:
                self._rows.pop(session_id, None)
                return None
            s = self._remember_row(*row)
            self.sessions[session_id] = s
            return s
        except Exception as e:
            log.error("Failed to load session %s from Postgres: %s", session_id, e)
            return None

    def _remember_row(self, meta_raw, engine_bytes, updated_at) -> GameSession:
        """Decode a row and keep it as this process's last known copy.

        A read that started before one of this process's own writes finished
        can return the older row; the newer copy is kept and returned instead.
        """
        meta_json = json.dumps(meta_raw) if isinstance(meta_raw, dict) else meta_raw
        raw = bytes(engine_bytes) if engine_bytes is not None else None
        sid = json.loads(meta_json)["session_id"]
        known = self._rows.get(sid)
        if known and known[2] is not None and updated_at is not None and known[2] > updated_at:
            meta_json, raw, updated_at = known
        s = _session_from_row(json.loads(meta_json), raw)
        self._rows[sid] = (meta_json, raw, updated_at)
        return s

    def _from_memory(self, session_id: str) -> Optional[GameSession]:
        """A fresh session object from the last row known here (local mode)."""
        row = self._rows.get(session_id)
        if row is None:
            return None
        meta_json, raw, _ = row
        try:
            return _session_from_row(json.loads(meta_json), raw)
        except Exception as e:
            log.warning("Could not rebuild session %s from memory: %s", session_id, e)
            return None

    def forget(self, session_id: str) -> None:
        """Drop this process's copies so the next request reads the database."""
        self.sessions.pop(session_id, None)
        self._rows.pop(session_id, None)

    # ── Persistence ────────────────────────────────────────────────────────

    def _upsert(self, s: GameSession) -> None:
        """Write one session to Postgres (called within an active connection)."""
        try:
            meta_json = json.dumps(_meta_dict(s))
            engine_bytes = raw = None
            if s.engine:
                payload = json.dumps(s.engine.to_persistence_dict(), separators=(",", ":"))
                raw = _ENGINE_JSON_MAGIC + payload.encode("utf-8")
                engine_bytes = Binary(raw)
            conn = self._get_conn()
            # Local mode: write only over the row this process last saw.
            expected = self._rows.get(s.session_id, (None, None, None))[2] if self.local else None
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO game_sessions (session_id, meta, engine_state, updated_at)
                    VALUES (%s, %s::jsonb, %s, NOW())
                    ON CONFLICT (session_id) DO UPDATE
                        SET meta         = EXCLUDED.meta,
                            engine_state = EXCLUDED.engine_state,
                            updated_at   = NOW()
                        WHERE %s::timestamptz IS NULL OR game_sessions.updated_at = %s::timestamptz
                    RETURNING updated_at
                    """,
                    (s.session_id, meta_json, engine_bytes, expected, expected),
                )
                row = cur.fetchone()
            if row is None:
                log.warning("Session %s changed on another server; not saved", s.session_id)
                self.forget(s.session_id)
                raise StaleSession(s.session_id)
            self._rows[s.session_id] = (meta_json, raw, row[0])
        except StaleSession:
            raise
        except Exception as e:
            log.error("Failed to persist session %s: %s", s.session_id, e)

    def save(self, session=None) -> None:
        """Persist session(s) to Postgres.

        Pass the GameSession that was changed.  Its exact object is written and
        becomes the cache entry.  Looking it up by id instead would write
        whatever object a concurrent reload put in the cache, silently
        dropping the change.  A bare session id is still accepted for
        read-only refreshes; omit the argument to save every cached session.
        """
        if isinstance(session, GameSession):
            self.sessions[session.session_id] = session
            if self._dsn:
                self._upsert(session)
            return
        session_id = session
        if not self._dsn:
            return
        if session_id:
            s = self.sessions.get(session_id)
            if s:
                self._upsert(s)
        else:
            for s in self.sessions.values():
                self._upsert(s)

    def _delete_from_db(self, session_id: str) -> None:
        try:
            conn = self._get_conn()
            with conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM game_sessions WHERE session_id = %s",
                    (session_id,),
                )
        except Exception as e:
            log.error("Failed to delete session %s from Postgres: %s", session_id, e)

    # ── Session operations ─────────────────────────────────────────────────

    def get_public_waiting_sessions(self) -> List[dict]:
        if self._dsn:
            try:
                conn = self._get_conn()
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT meta->>'session_id', (meta->>'last_activity')::float,
                               COALESCE((meta->>'initial_time_seconds')::int, 900),
                               COALESCE((meta->>'increment_seconds')::int, 0)
                        FROM game_sessions
                        WHERE meta->>'status' = 'waiting'
                          AND meta->>'public' = 'true'
                          AND meta->>'white_player_id' IS NOT NULL
                          AND meta->>'black_player_id' IS NULL
                          AND meta->>'bot_color' IS NULL
                        ORDER BY (meta->>'last_activity')::float DESC
                        LIMIT 50
                        """
                    )
                    rows = cur.fetchall()
                return [{"session_id": sid, "created_at": ts,
                         "time_seconds": t, "increment_seconds": inc}
                        for sid, ts, t, inc in rows]
            except Exception as e:
                log.error("Failed to query public sessions from Postgres: %s", e)
        return [
            {"session_id": sid, "created_at": s.last_activity,
             "time_seconds": getattr(s, "initial_time_seconds", 900),
             "increment_seconds": getattr(s, "increment_seconds", 0)}
            for sid, s in self.sessions.items()
            if (s.status == "waiting"
                and getattr(s, "public", False)
                and s.white_player_id
                and not s.black_player_id
                and not getattr(s, "bot_color", None))
        ]

    def get_active_playing_sessions(self) -> List["GameSession"]:
        """Return authoritative non-bot playing sessions.

        With multiple workers, another worker may have persisted a newer heartbeat.
        Always replace the local cache from the selected DB row instead of returning
        a potentially stale in-memory object.
        """
        if not self._dsn:
            return [s for s in self.sessions.values()
                    if s.status == "playing" and not getattr(s, "bot_color", None)]
        try:
            conn = self._get_conn()
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT meta, engine_state, updated_at FROM game_sessions
                    WHERE meta->>'status' = 'playing'
                      AND meta->>'bot_color' IS NULL
                    """
                )
                rows = cur.fetchall()
            result = []
            for meta_raw, engine_bytes, updated_at in rows:
                try:
                    s = self._remember_row(meta_raw, engine_bytes, updated_at)
                    sid = s.session_id
                    self.sessions[sid] = s
                    result.append(s)
                except Exception as e:
                    log.warning("Skipping session in concede check: %s", e)
            return result
        except Exception as e:
            log.error("Failed to query active sessions: %s", e)
            return list(self.sessions.values())

    def reload_from_db(self, session_id: str, fresh: bool = False) -> Optional["GameSession"]:
        """A fresh copy of the session's last saved state, replacing the cache entry.

        Read from Postgres, or in local mode from this process's last known row
        (no network trip) unless ``fresh`` asks for the database.
        """
        if not self._dsn:
            return self.sessions.get(session_id)
        if self.local and not fresh:
            s = self._from_memory(session_id)
            if s is not None:
                self.sessions[session_id] = s
                return s
        return self._load_one(session_id)

    def create_session(self) -> GameSession:
        s = GameSession()
        self.sessions[s.session_id] = s
        self._upsert(s)
        return s

    def get_session(self, session_id: str) -> Optional[GameSession]:
        s = self.sessions.get(session_id)
        if s is None:
            s = self._load_one(session_id)
        return s

    def delete_session(self, session_id: str) -> bool:
        existed = session_id in self.sessions
        if existed:
            del self.sessions[session_id]
        self._rows.pop(session_id, None)
        self._delete_from_db(session_id)
        return existed

    def cleanup(
        self,
        waiting_ttl: int = 1800,
        active_ttl: int = 7200,
        finished_ttl: int = 3600,
    ) -> List[str]:
        """Remove stale sessions from memory and Postgres."""
        now = time.time()
        ttl_map = {"waiting": waiting_ttl, "playing": active_ttl, "finished": finished_ttl}
        stale = [
            sid for sid, s in self.sessions.items()
            if now - s.last_activity > ttl_map.get(s.status, waiting_ttl)
        ]
        for sid in stale:
            del self.sessions[sid]
            self._rows.pop(sid, None)
        if stale:
            log.info("Cleaned up %d stale session(s)", len(stale))
            try:
                conn = self._get_conn()
                with conn.cursor() as cur:
                    cur.execute(
                        "DELETE FROM game_sessions WHERE session_id = ANY(%s)",
                        (stale,),
                    )
            except Exception as e:
                log.error("Failed to delete stale sessions from Postgres: %s", e)
        return stale
