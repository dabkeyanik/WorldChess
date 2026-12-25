"""Small, durable coordination primitives backed by the existing Postgres DB.

This replaces Redis without adding configuration.  Rows are deliberately
short-lived and indexed by expiry so Supabase's free database is not allowed
to grow without bound.
"""

from __future__ import annotations

import json
import os
import threading
import time
from contextlib import contextmanager
from typing import Optional

import psycopg2.extras
import psycopg2.pool

_MAX_ANALYSIS_CACHE_ROWS = 5000
# Supabase's session-mode pooler allows 15 client connections in total, and
# during a deploy the old and new servers run side by side.  One server must
# therefore stay at or under 7: this pool, UserDatabase's pool and the session
# store's single connection.  Session mode is required: _try_lock relies on
# session-level advisory locks.
_POOL_SIZE = int(os.environ.get("DB_POOL_COORDINATION", "4"))
_POOL_WAIT_SECONDS = 10.0


class PoolExhausted(RuntimeError):
    """No database connection became free within the wait limit."""


class PostgresCoordination:
    def __init__(self, dsn: str):
        self._pool = psycopg2.pool.ThreadedConnectionPool(1, _POOL_SIZE, dsn)
        # psycopg2's pool raises immediately when every connection is checked
        # out.  Bursts of stream polls and lock holders should queue briefly
        # instead of turning into 500s.
        self._slots = threading.BoundedSemaphore(_POOL_SIZE)
        self._init_db()

    def _getconn(self):
        if not self._slots.acquire(timeout=_POOL_WAIT_SECONDS):
            raise PoolExhausted("Database is busy; please retry")
        try:
            return self._pool.getconn()
        except Exception:
            self._slots.release()
            raise

    def _putconn(self, conn):
        try:
            self._pool.putconn(conn)
        finally:
            self._slots.release()

    @contextmanager
    def transaction(self):
        conn = self._getconn()
        try:
            with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
                yield cur
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            self._putconn(conn)

    def _init_db(self):
        with self.transaction() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS wc_matchmaking_queue (
                    queue_type TEXT NOT NULL, player_id TEXT NOT NULL,
                    username TEXT NOT NULL, time_seconds INTEGER NOT NULL,
                    increment_seconds INTEGER NOT NULL, joined_at DOUBLE PRECISION NOT NULL,
                    expires_at DOUBLE PRECISION NOT NULL,
                    PRIMARY KEY (queue_type, player_id)
                );
                CREATE INDEX IF NOT EXISTS wc_queue_match_idx ON wc_matchmaking_queue
                    (queue_type, time_seconds, increment_seconds, joined_at);
                CREATE INDEX IF NOT EXISTS wc_queue_expiry_idx ON wc_matchmaking_queue (expires_at);
                CREATE TABLE IF NOT EXISTS wc_match_results (
                    queue_type TEXT NOT NULL, player_id TEXT NOT NULL, payload JSONB NOT NULL,
                    expires_at DOUBLE PRECISION NOT NULL,
                    PRIMARY KEY (queue_type, player_id)
                );
                CREATE INDEX IF NOT EXISTS wc_match_result_expiry_idx ON wc_match_results (expires_at);
                CREATE TABLE IF NOT EXISTS wc_stream_tickets (
                    ticket TEXT PRIMARY KEY, kind TEXT NOT NULL, payload JSONB NOT NULL,
                    expires_at DOUBLE PRECISION NOT NULL
                );
                CREATE INDEX IF NOT EXISTS wc_ticket_expiry_idx ON wc_stream_tickets (expires_at);
                CREATE TABLE IF NOT EXISTS wc_events (
                    id BIGSERIAL PRIMARY KEY, channel TEXT NOT NULL,
                    created_at DOUBLE PRECISION NOT NULL
                );
                CREATE INDEX IF NOT EXISTS wc_event_channel_idx ON wc_events (channel, id);
                CREATE INDEX IF NOT EXISTS wc_event_created_idx ON wc_events (created_at);
                CREATE TABLE IF NOT EXISTS wc_analysis_cache (
                    cache_key TEXT PRIMARY KEY, payload JSONB NOT NULL,
                    expires_at DOUBLE PRECISION NOT NULL, accessed_at DOUBLE PRECISION NOT NULL
                );
                CREATE INDEX IF NOT EXISTS wc_analysis_expiry_idx ON wc_analysis_cache (expires_at);
            """)

    def ping(self) -> bool:
        with self.transaction() as cur:
            cur.execute("SELECT 1 AS ok")
            return cur.fetchone()["ok"] == 1

    def issue_ticket(self, ticket: str, kind: str, payload: dict, ttl: int):
        now = time.time()
        with self.transaction() as cur:
            cur.execute("""INSERT INTO wc_stream_tickets(ticket,kind,payload,expires_at)
                VALUES(%s,%s,%s::jsonb,%s)
                ON CONFLICT(ticket) DO UPDATE SET kind=EXCLUDED.kind,payload=EXCLUDED.payload,
                expires_at=EXCLUDED.expires_at""",
                (ticket, kind, json.dumps(payload), now + ttl))

    def consume_ticket(self, ticket: str, kind: str) -> Optional[dict]:
        with self.transaction() as cur:
            cur.execute("""DELETE FROM wc_stream_tickets
                WHERE ticket=%s AND kind=%s AND expires_at>%s RETURNING payload""",
                (ticket, kind, time.time()))
            row = cur.fetchone()
            return dict(row["payload"]) if row else None

    def publish(self, channel: str) -> int:
        with self.transaction() as cur:
            cur.execute("INSERT INTO wc_events(channel,created_at) VALUES(%s,%s) RETURNING id",
                        (channel, time.time()))
            return int(cur.fetchone()["id"])

    def latest_event_id(self, channel: str) -> int:
        with self.transaction() as cur:
            cur.execute("SELECT COALESCE(MAX(id),0) AS id FROM wc_events WHERE channel=%s", (channel,))
            return int(cur.fetchone()["id"])

    def event_after(self, channel: str, after_id: int) -> Optional[int]:
        with self.transaction() as cur:
            cur.execute("SELECT id FROM wc_events WHERE channel=%s AND id>%s ORDER BY id LIMIT 1",
                        (channel, after_id))
            row = cur.fetchone()
            return int(row["id"]) if row else None

    def _try_lock(self, name: str):
        """Return a connection holding the lock, or None if it is taken."""
        conn = self._getconn()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT pg_try_advisory_lock(hashtext(%s))", (name,))
                got = bool(cur.fetchone()[0])
            conn.commit()
        except Exception:
            conn.rollback()
            self._putconn(conn)
            raise
        if got:
            return conn
        self._putconn(conn)
        return None

    @contextmanager
    def advisory_lock(self, name: str, *, timeout: float = 0.0):
        """Hold a session-level advisory lock on one pooled connection.

        With ``timeout`` > 0 the lock is retried until the deadline.  The
        connection is returned to the pool between attempts so waiters never
        starve the pool.  Yields whether the lock was acquired.
        """
        deadline = time.monotonic() + timeout
        conn = self._try_lock(name)
        while conn is None and time.monotonic() < deadline:
            time.sleep(min(0.05, max(deadline - time.monotonic(), 0)))
            conn = self._try_lock(name)
        if conn is None:
            yield False
            return
        try:
            yield True
        finally:
            try:
                with conn.cursor() as cur:
                    cur.execute("SELECT pg_advisory_unlock(hashtext(%s))", (name,))
                conn.commit()
            except Exception:
                conn.rollback()
            self._putconn(conn)

    def cache_get(self, key: str) -> Optional[dict]:
        now = time.time()
        with self.transaction() as cur:
            # Cache hits stay read-only: avoiding an UPDATE on every reviewed
            # move keeps navigation fast and prevents Postgres table bloat.
            cur.execute("SELECT payload FROM wc_analysis_cache WHERE cache_key=%s AND expires_at>%s",
                        (key, now))
            row = cur.fetchone()
            return dict(row["payload"]) if row else None

    def cache_put(self, key: str, payload: dict, ttl: int):
        now = time.time()
        with self.transaction() as cur:
            cur.execute("""INSERT INTO wc_analysis_cache(cache_key,payload,expires_at,accessed_at)
                VALUES(%s,%s::jsonb,%s,%s) ON CONFLICT(cache_key) DO UPDATE SET
                payload=EXCLUDED.payload,expires_at=EXCLUDED.expires_at,accessed_at=EXCLUDED.accessed_at""",
                (key, json.dumps(payload, default=str), now + ttl, now))

    def cleanup(self):
        now = time.time()
        with self.transaction() as cur:
            cur.execute("DELETE FROM wc_matchmaking_queue WHERE expires_at<=%s", (now,))
            cur.execute("DELETE FROM wc_match_results WHERE expires_at<=%s", (now,))
            cur.execute("DELETE FROM wc_stream_tickets WHERE expires_at<=%s", (now,))
            cur.execute("DELETE FROM wc_analysis_cache WHERE expires_at<=%s", (now,))
            # A hard oldest-entry ceiling prevents analysis payloads from consuming the
            # entire hosted-database free tier even during sustained reviews.
            cur.execute("""DELETE FROM wc_analysis_cache WHERE cache_key IN (
                SELECT cache_key FROM wc_analysis_cache ORDER BY accessed_at DESC
                OFFSET %s
            )""", (_MAX_ANALYSIS_CACHE_ROWS,))
            cur.execute("DELETE FROM wc_events WHERE created_at<=%s", (now - 300,))
