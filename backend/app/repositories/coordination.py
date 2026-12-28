"""Small, durable coordination primitives backed by the existing Postgres DB.

This replaces Redis without adding configuration.  Rows are deliberately
short-lived and indexed by expiry so Supabase's free database is not allowed
to grow without bound.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import select
import threading
import time
from contextlib import contextmanager
from typing import Optional

import psycopg2
import psycopg2.extensions
import psycopg2.extras
import psycopg2.pool

log = logging.getLogger(__name__)

_MAX_ANALYSIS_CACHE_ROWS = 5000
# Connection budget.  With one DATABASE_URL on Supabase's session-mode pooler
# (15 client connections in total, shared by the old and new servers during a
# deploy) one server process must stay at or under 7: this pool, UserDatabase's
# pool, the session store's single connection and the event listener's single
# connection.
#
# To run more processes, point DATABASE_URL at the transaction-mode pooler
# (port 6543), which allows far more clients, and DATABASE_SESSION_URL at the
# session-mode pooler. Only the event listener needs a session (LISTEN), so a
# process then uses one session-mode connection.  Advisory locks are
# transaction-scoped, which works on either pooler.
_POOL_SIZE = int(os.environ.get("DB_POOL_COORDINATION", "3"))
_NOTIFY_CHANNEL = "wc_events"
# Without a working listener, streams fall back to checking the events table
# this often.
_FALLBACK_POLL_SECONDS = 0.25
_POOL_WAIT_SECONDS = 10.0


class PoolExhausted(RuntimeError):
    """No database connection became free within the wait limit."""


class PostgresCoordination:
    def __init__(self, dsn: str, session_dsn: Optional[str] = None, local: Optional[bool] = None):
        # SESSION_CACHE=local: this is the only server process, so a game's
        # lock can live in memory (see session_lock and SessionManager).
        self.local = (os.environ.get("SESSION_CACHE") == "local") if local is None else local
        self._local_locks: dict[str, threading.Lock] = {}
        self._local_locks_guard = threading.Lock()
        # channel -> newest event id this process published
        self._published: dict[str, int] = {}
        self._pool = psycopg2.pool.ThreadedConnectionPool(1, _POOL_SIZE, dsn)
        # psycopg2's pool raises immediately when every connection is checked
        # out.  Bursts of stream polls and lock holders should queue briefly
        # instead of turning into 500s.
        self._slots = threading.BoundedSemaphore(_POOL_SIZE)
        # A lock holder keeps its connection and usually needs one more (to
        # publish an update) before it lets go. If holders could take every
        # connection, they would all wait for that one more: a deadlock that
        # ends in PoolExhausted. Leave one connection that holders never take.
        self._lock_slots = threading.BoundedSemaphore(max(1, _POOL_SIZE - 1))
        self._dsn = dsn
        # LISTEN needs a real session: it cannot go through a transaction pooler.
        self._session_dsn = session_dsn or dsn
        self._listener: Optional[EventListener] = None
        self._listener_lock = threading.Lock()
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

    @contextmanager
    def statement(self):
        """A cursor for one self-contained statement, run in autocommit mode.

        ``transaction()`` costs three round trips (BEGIN, the statement,
        COMMIT); a single statement is its own transaction and needs one.
        """
        conn = self._getconn()
        try:
            conn.autocommit = True
            with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
                yield cur
        finally:
            try:
                conn.autocommit = False
            except Exception:
                pass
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

    # Single statements use statement(): one database round trip instead of
    # three. Every player connecting, or reconnecting after a deploy, issues
    # and consumes a ticket, so this decides how fast a crowd gets back in.
    def issue_ticket(self, ticket: str, kind: str, payload: dict, ttl: int):
        now = time.time()
        with self.statement() as cur:
            cur.execute("""INSERT INTO wc_stream_tickets(ticket,kind,payload,expires_at)
                VALUES(%s,%s,%s::jsonb,%s)
                ON CONFLICT(ticket) DO UPDATE SET kind=EXCLUDED.kind,payload=EXCLUDED.payload,
                expires_at=EXCLUDED.expires_at""",
                (ticket, kind, json.dumps(payload), now + ttl))

    def consume_ticket(self, ticket: str, kind: str) -> Optional[dict]:
        with self.statement() as cur:
            cur.execute("""DELETE FROM wc_stream_tickets
                WHERE ticket=%s AND kind=%s AND expires_at>%s RETURNING payload""",
                (ticket, kind, time.time()))
            row = cur.fetchone()
            return dict(row["payload"]) if row else None

    def publish(self, channel: str) -> int:
        # One statement: the event row and the notification commit together,
        # and the notification reaches every listening server on commit.
        with self.statement() as cur:
            cur.execute("WITH e AS (INSERT INTO wc_events(channel,created_at) VALUES(%s,%s)"
                        " RETURNING id) SELECT e.id, pg_notify(%s, %s) FROM e",
                        (channel, time.time(), _NOTIFY_CHANNEL, channel))
            event_id = int(cur.fetchone()["id"])
        # This process's own streams need not wait for the notification to
        # come back from the database, nor ask the table for the id.
        if len(self._published) > 10_000:
            self._published.clear()
        self._published[channel] = max(self._published.get(channel, 0), event_id)
        if self._listener is not None:
            self._listener._wake(channel)
        return event_id

    def published_here(self, channel: str, event_id: int) -> bool:
        """Whether this process published event_id (or a later event) on channel."""
        return self._published.get(channel, 0) >= event_id

    def published_after(self, channel: str, after_id: int) -> Optional[int]:
        newest = self._published.get(channel, 0)
        return newest if newest > after_id else None

    def latest_event_id(self, channel: str) -> int:
        with self.statement() as cur:
            cur.execute("SELECT COALESCE(MAX(id),0) AS id FROM wc_events WHERE channel=%s", (channel,))
            return int(cur.fetchone()["id"])

    def event_after(self, channel: str, after_id: int) -> Optional[int]:
        with self.statement() as cur:
            cur.execute("SELECT id FROM wc_events WHERE channel=%s AND id>%s ORDER BY id LIMIT 1",
                        (channel, after_id))
            row = cur.fetchone()
            return int(row["id"]) if row else None

    def _try_lock(self, name: str):
        """Return a connection holding the lock, or None if it is taken.

        The lock is transaction-scoped and the transaction stays open while it
        is held, so it lives on one server connection even behind a
        transaction-mode pooler. Ending the transaction releases it.
        """
        conn = self._getconn()
        try:
            # BEGIN and the lock in one request: one network round trip, not
            # two. In autocommit mode psycopg2 sends no BEGIN of its own, so
            # the explicit one opens the transaction, which stays open.
            conn.autocommit = True
            with conn.cursor() as cur:
                cur.execute("BEGIN; SELECT pg_try_advisory_xact_lock(hashtext(%s))", (name,))
                got = bool(cur.fetchone()[0])
        except Exception:
            self._end_lock_transaction(conn)
            self._putconn(conn)
            raise
        if got:
            return conn
        self._end_lock_transaction(conn)
        self._putconn(conn)
        return None

    @staticmethod
    def _end_lock_transaction(conn) -> None:
        """End a lock's transaction (releasing the lock) and restore the connection."""
        try:
            with conn.cursor() as cur:
                cur.execute("ROLLBACK")
            conn.autocommit = False
        except Exception:
            # Never hand a connection that may still hold the lock (or an
            # open transaction) back to the pool; the pool drops closed ones.
            try:
                conn.close()
            except Exception:
                pass

    @contextmanager
    def session_lock(self, name: str, *, timeout: float = 0.0):
        """A game's lock: in memory in local mode, else ``advisory_lock``. Yields
        whether it was acquired."""
        if not self.local:
            with self.advisory_lock(name, timeout=timeout) as acquired:
                yield acquired
            return
        with self._local_locks_guard:
            lock = self._local_locks.get(name)
            if lock is None:
                if len(self._local_locks) > 10_000:
                    # Drop locks nobody holds; a held one stays.
                    self._local_locks = {k: v for k, v in self._local_locks.items() if v.locked()}
                lock = self._local_locks[name] = threading.Lock()
        acquired = lock.acquire(timeout=timeout) if timeout > 0 else lock.acquire(blocking=False)
        try:
            yield acquired
        finally:
            if acquired:
                lock.release()

    @contextmanager
    def advisory_lock(self, name: str, *, timeout: float = 0.0):
        """Hold a transaction-scoped advisory lock on one pooled connection.

        With ``timeout`` > 0 the lock is retried until the deadline.  The
        connection is returned to the pool between attempts so waiters never
        starve the pool.  Yields whether the lock was acquired.
        """
        deadline = time.monotonic() + timeout
        conn = None
        while True:
            if self._lock_slots.acquire(timeout=max(0.0, deadline - time.monotonic())):
                try:
                    conn = self._try_lock(name)
                except Exception:
                    self._lock_slots.release()
                    raise
                if conn is not None:
                    break
                self._lock_slots.release()
            if time.monotonic() >= deadline:
                break
            time.sleep(min(0.05, max(deadline - time.monotonic(), 0)))
        if conn is None:
            yield False
            return
        try:
            yield True
        finally:
            self._end_lock_transaction(conn)  # releases the lock
            self._putconn(conn)
            self._lock_slots.release()

    def cache_get(self, key: str) -> Optional[dict]:
        now = time.time()
        with self.statement() as cur:
            # Cache hits stay read-only: avoiding an UPDATE on every reviewed
            # move keeps navigation fast and prevents Postgres table bloat.
            cur.execute("SELECT payload FROM wc_analysis_cache WHERE cache_key=%s AND expires_at>%s",
                        (key, now))
            row = cur.fetchone()
            return dict(row["payload"]) if row else None

    def cache_put(self, key: str, payload: dict, ttl: int):
        now = time.time()
        with self.statement() as cur:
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


class EventListener:
    """One LISTEN connection per server process that wakes waiting streams.

    Streams used to ask the events table for news four times a second each.
    Now each server holds a single connection that Postgres pushes a
    notification to whenever publish() commits, and only then do the waiting
    streams query the table.
    """

    def __init__(self, dsn: str):
        self._dsn = dsn
        self._waiters: dict[str, set] = {}
        self._lock = threading.Lock()
        self.healthy = False
        threading.Thread(target=self._run, name="wc-event-listener", daemon=True).start()

    def subscribe(self, channel: str, loop: asyncio.AbstractEventLoop, event: asyncio.Event):
        with self._lock:
            self._waiters.setdefault(channel, set()).add((loop, event))

    def unsubscribe(self, channel: str, loop: asyncio.AbstractEventLoop, event: asyncio.Event):
        with self._lock:
            waiters = self._waiters.get(channel)
            if waiters:
                waiters.discard((loop, event))
                if not waiters:
                    del self._waiters[channel]

    def _wake(self, channel: Optional[str]):
        with self._lock:
            if channel is None:
                targets = [w for ws in self._waiters.values() for w in ws]
            else:
                targets = list(self._waiters.get(channel, ()))
        for loop, event in targets:
            try:
                loop.call_soon_threadsafe(event.set)
            except RuntimeError:
                pass  # the stream's event loop has closed

    def _run(self):
        backoff = 1.0
        while True:
            conn = None
            try:
                conn = psycopg2.connect(self._dsn)
                conn.set_isolation_level(psycopg2.extensions.ISOLATION_LEVEL_AUTOCOMMIT)
                with conn.cursor() as cur:
                    cur.execute(f"LISTEN {_NOTIFY_CHANNEL}")
                self.healthy = True
                backoff = 1.0
                # Anything published while we were not listening is caught by
                # the waiters' own check of the events table.
                self._wake(None)
                while True:
                    if select.select([conn], [], [], 30) == ([], [], []):
                        with conn.cursor() as cur:
                            cur.execute("SELECT 1")  # detect a dead connection
                    conn.poll()
                    while conn.notifies:
                        self._wake(conn.notifies.pop(0).payload)
            except Exception:
                log.exception("Event listener lost its connection; streams fall back to polling")
            finally:
                self.healthy = False
                self._wake(None)
                if conn is not None:
                    try:
                        conn.close()
                    except Exception:
                        pass
            time.sleep(backoff)
            backoff = min(backoff * 2, 30.0)


def _listener_for(coordination: "PostgresCoordination") -> EventListener:
    with coordination._listener_lock:
        if coordination._listener is None:
            coordination._listener = EventListener(coordination._session_dsn)
        return coordination._listener


async def wait_for_event(coordination: "PostgresCoordination", channel: str,
                         after_id: int, timeout: float) -> Optional[int]:
    """Return the first event id on channel after after_id, or None on timeout."""
    loop = asyncio.get_running_loop()
    listener = _listener_for(coordination)
    woken = asyncio.Event()
    # Subscribe before checking the table so a publish in between still wakes us.
    listener.subscribe(channel, loop, woken)
    try:
        deadline = loop.time() + timeout
        while True:
            woken.clear()
            event_id = coordination.published_after(channel, after_id)
            if event_id is not None:
                return event_id
            event_id = await asyncio.to_thread(coordination.event_after, channel, after_id)
            if event_id is not None:
                return event_id
            remaining = deadline - loop.time()
            if remaining <= 0:
                return None
            wait = remaining if listener.healthy else min(_FALLBACK_POLL_SECONDS, remaining)
            try:
                await asyncio.wait_for(woken.wait(), wait)
            except asyncio.TimeoutError:
                if loop.time() >= deadline:
                    # The caller pings and waits again, starting with a check.
                    return None
    finally:
        listener.unsubscribe(channel, loop, woken)
