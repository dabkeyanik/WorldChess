"""PostgreSQL-backed user and social database (Supabase compatible).

User IDs are the Supabase auth UUID strings (TEXT) so they match auth.users.id.
No password hashes are stored here — Supabase Auth owns authentication.
"""

import os
import threading
import time
import json
import secrets
import string
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Optional

import psycopg2
import psycopg2.errors
import psycopg2.extras
import psycopg2.pool


def _gen_friend_code() -> str:
    alphabet = string.ascii_uppercase + string.digits
    return ''.join(secrets.choice(alphabet) for _ in range(6))


@dataclass
class User:
    id: str          # Supabase auth UUID
    username: str
    email: str
    friend_code: str
    last_seen: float
    created_at: float
    elo: int = 1000                  # kept for backwards compat
    glicko_rating: float = 1500.0
    glicko_rd: float = 350.0
    volatility: float = 0.06

    def to_dict(self) -> dict:
        return {
            'id': self.id,
            'username': self.username,
            'email': self.email,
            'friend_code': self.friend_code,
            'last_seen': self.last_seen,
            'elo': self.elo,
            'glicko_rating': round(self.glicko_rating),
            'glicko_rd': round(self.glicko_rd),
        }


class UserDatabase:
    """Thread-safe PostgreSQL database using a connection pool."""

    def __init__(self, dsn: str):
        # Kept small so two servers fit the database's connection limit during
        # a deploy; see _POOL_SIZE in repositories/coordination.py.
        size = int(os.environ.get("DB_POOL_USERS", "2"))
        self._pool = psycopg2.pool.ThreadedConnectionPool(1, size, dsn)
        # psycopg2 raises at once when every connection is checked out; queue
        # briefly instead.
        self._slots = threading.BoundedSemaphore(size)
        self._init_db()

    @contextmanager
    def _db(self):
        if not self._slots.acquire(timeout=10.0):
            raise RuntimeError("Database is busy; please retry")
        try:
            conn = self._pool.getconn()
        except Exception:
            self._slots.release()
            raise
        try:
            with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
                yield cur
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            self._pool.putconn(conn)
            self._slots.release()

    def _init_db(self):
        with self._db() as cur:
            cur.execute('''
                CREATE TABLE IF NOT EXISTS wc_users (
                    id TEXT PRIMARY KEY,
                    username TEXT NOT NULL,
                    email TEXT NOT NULL,
                    friend_code TEXT NOT NULL,
                    last_seen DOUBLE PRECISION NOT NULL DEFAULT 0,
                    created_at DOUBLE PRECISION NOT NULL,
                    CONSTRAINT wc_users_username_key UNIQUE (username),
                    CONSTRAINT wc_users_email_key UNIQUE (email),
                    CONSTRAINT wc_users_friend_code_key UNIQUE (friend_code)
                )
            ''')
            cur.execute('''
                CREATE TABLE IF NOT EXISTS wc_friend_requests (
                    id SERIAL PRIMARY KEY,
                    from_id TEXT NOT NULL REFERENCES wc_users(id) ON DELETE CASCADE,
                    to_id TEXT NOT NULL REFERENCES wc_users(id) ON DELETE CASCADE,
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at DOUBLE PRECISION NOT NULL,
                    CONSTRAINT wc_friend_requests_unique UNIQUE (from_id, to_id)
                )
            ''')
            cur.execute('''
                CREATE TABLE IF NOT EXISTS wc_game_invites (
                    id SERIAL PRIMARY KEY,
                    from_id TEXT NOT NULL REFERENCES wc_users(id) ON DELETE CASCADE,
                    to_id TEXT NOT NULL REFERENCES wc_users(id) ON DELETE CASCADE,
                    session_id TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at DOUBLE PRECISION NOT NULL,
                    expires_at DOUBLE PRECISION NOT NULL
                )
            ''')
            # Glicko-2 columns (idempotent migrations)
            cur.execute('ALTER TABLE wc_users ADD COLUMN IF NOT EXISTS elo INTEGER NOT NULL DEFAULT 1000')
            cur.execute('ALTER TABLE wc_users ADD COLUMN IF NOT EXISTS glicko_rating DOUBLE PRECISION NOT NULL DEFAULT 1500')
            cur.execute('ALTER TABLE wc_users ADD COLUMN IF NOT EXISTS glicko_rd DOUBLE PRECISION NOT NULL DEFAULT 350')
            cur.execute('ALTER TABLE wc_users ADD COLUMN IF NOT EXISTS glicko_volatility DOUBLE PRECISION NOT NULL DEFAULT 0.06')
            cur.execute("ALTER TABLE wc_game_invites ADD COLUMN IF NOT EXISTS invite_type TEXT NOT NULL DEFAULT 'game'")
            # Permanent game history
            cur.execute('''
                CREATE TABLE IF NOT EXISTS wc_games (
                    id SERIAL PRIMARY KEY,
                    white_id TEXT NOT NULL,
                    black_id TEXT NOT NULL,
                    white_username TEXT,
                    black_username TEXT,
                    result TEXT NOT NULL,
                    game_type TEXT NOT NULL DEFAULT 'ranked',
                    white_rating_before DOUBLE PRECISION,
                    black_rating_before DOUBLE PRECISION,
                    white_rating_after DOUBLE PRECISION,
                    black_rating_after DOUBLE PRECISION,
                    white_rating_change DOUBLE PRECISION,
                    black_rating_change DOUBLE PRECISION,
                    played_at DOUBLE PRECISION NOT NULL,
                    session_id TEXT
                )
            ''')
            cur.execute('CREATE INDEX IF NOT EXISTS wc_games_white_idx ON wc_games(white_id)')
            cur.execute('CREATE INDEX IF NOT EXISTS wc_games_black_idx ON wc_games(black_id)')
            cur.execute('ALTER TABLE wc_games ADD COLUMN IF NOT EXISTS game_snapshot JSONB')

    def _user_from_row(self, row) -> 'User':
        return User(
            id=row['id'], username=row['username'], email=row['email'],
            friend_code=row['friend_code'], last_seen=row['last_seen'],
            created_at=row['created_at'],
            elo=row.get('elo', 1000),
            glicko_rating=row.get('glicko_rating', 1500.0),
            glicko_rd=row.get('glicko_rd', 350.0),
            volatility=row.get('glicko_volatility', 0.06),
        )

    # ── Users ─────────────────────────────────────────────────────────────────

    def create_user(self, uid: str, username: str, email: str) -> 'User':
        """Create a profile linked to a Supabase auth UUID."""
        now = time.time()
        with self._db() as cur:
            for _ in range(10):
                code = _gen_friend_code()
                try:
                    cur.execute('SAVEPOINT ins')
                    cur.execute(
                        'INSERT INTO wc_users (id,username,email,friend_code,last_seen,created_at)'
                        ' VALUES (%s,%s,%s,%s,%s,%s) RETURNING *',
                        (uid, username, email, code, now, now),
                    )
                    row = cur.fetchone()
                    cur.execute('RELEASE SAVEPOINT ins')
                    return self._user_from_row(row)
                except psycopg2.errors.UniqueViolation as exc:
                    cur.execute('ROLLBACK TO SAVEPOINT ins')
                    if 'friend_code' in str(exc).lower():
                        continue
                    raise
            raise RuntimeError('Could not generate unique friend code')

    def get_user_by_id(self, uid: str) -> Optional['User']:
        with self._db() as cur:
            cur.execute('SELECT * FROM wc_users WHERE id=%s', (uid,))
            row = cur.fetchone()
        return self._user_from_row(row) if row else None

    def get_user_by_username(self, username: str) -> Optional['User']:
        with self._db() as cur:
            cur.execute('SELECT * FROM wc_users WHERE LOWER(username)=LOWER(%s)', (username,))
            row = cur.fetchone()
        return self._user_from_row(row) if row else None

    def search_users(self, query: str, exclude_id: Optional[str] = None) -> list:
        pattern = f'%{query}%'
        with self._db() as cur:
            if exclude_id is not None:
                cur.execute(
                    'SELECT * FROM wc_users WHERE username ILIKE %s AND id!=%s LIMIT 10',
                    (pattern, exclude_id),
                )
            else:
                cur.execute('SELECT * FROM wc_users WHERE username ILIKE %s LIMIT 10', (pattern,))
            rows = cur.fetchall()
        return [self._user_from_row(r) for r in rows]

    def get_user_by_friend_code(self, code: str) -> Optional['User']:
        with self._db() as cur:
            cur.execute('SELECT * FROM wc_users WHERE friend_code=%s', (code.upper(),))
            row = cur.fetchone()
        return self._user_from_row(row) if row else None

    def update_last_seen(self, uid: str):
        with self._db() as cur:
            cur.execute('UPDATE wc_users SET last_seen=%s WHERE id=%s', (time.time(), uid))

    # ── Friends ───────────────────────────────────────────────────────────────

    def get_friends(self, uid: str) -> list:
        with self._db() as cur:
            cur.execute('''
                SELECT u.id, u.username, u.friend_code, u.last_seen, u.elo,
                       u.glicko_rating, u.glicko_rd
                FROM wc_friend_requests fr
                JOIN wc_users u ON (
                    CASE WHEN fr.from_id=%s THEN fr.to_id ELSE fr.from_id END = u.id
                )
                WHERE (fr.from_id=%s OR fr.to_id=%s) AND fr.status='accepted'
            ''', (uid, uid, uid))
            rows = cur.fetchall()
        now = time.time()
        return [{
            'id': r['id'], 'username': r['username'], 'friend_code': r['friend_code'],
            'last_seen': r['last_seen'], 'online': (now - r['last_seen']) < 180,
            'elo': r.get('elo', 1000),
            'glicko_rating': round(r.get('glicko_rating', 1500)),
        } for r in rows]

    def get_pending_requests(self, uid: str) -> list:
        with self._db() as cur:
            cur.execute(_FR_JOIN + 'WHERE fr.to_id=%s AND fr.status=%s', (uid, 'pending'))
            rows = cur.fetchall()
        return [dict(r) for r in rows]

    def get_outgoing_requests(self, uid: str) -> list:
        with self._db() as cur:
            cur.execute(_FR_JOIN + 'WHERE fr.from_id=%s AND fr.status=%s', (uid, 'pending'))
            rows = cur.fetchall()
        return [dict(r) for r in rows]

    def cancel_friend_request(self, req_id: int, from_id: str) -> dict:
        with self._db() as cur:
            cur.execute(
                'DELETE FROM wc_friend_requests WHERE id=%s AND from_id=%s AND status=%s'
                ' RETURNING from_id, to_id',
                (req_id, from_id, 'pending'),
            )
            row = cur.fetchone()
            if not row:
                raise ValueError('Request not found')
            return dict(row)

    def send_friend_request(self, from_id: str, to_id: str) -> dict:
        if from_id == to_id:
            raise ValueError('Cannot add yourself')
        now = time.time()
        with self._db() as cur:
            cur.execute('''
                SELECT id FROM wc_friend_requests
                WHERE ((from_id=%s AND to_id=%s) OR (from_id=%s AND to_id=%s))
                  AND status='accepted'
            ''', (from_id, to_id, to_id, from_id))
            if cur.fetchone():
                raise ValueError('Already friends')
            cur.execute(
                'SELECT id FROM wc_friend_requests WHERE from_id=%s AND to_id=%s AND status=%s',
                (from_id, to_id, 'pending'),
            )
            if cur.fetchone():
                raise ValueError('Request already sent')
            cur.execute(
                'SELECT * FROM wc_friend_requests WHERE from_id=%s AND to_id=%s AND status=%s',
                (to_id, from_id, 'pending'),
            )
            reverse = cur.fetchone()
            if reverse:
                cur.execute('UPDATE wc_friend_requests SET status=%s WHERE id=%s', ('accepted', reverse['id']))
                cur.execute(_FR_JOIN + 'WHERE fr.id=%s', (reverse['id'],))
                return dict(cur.fetchone())
            cur.execute(
                'INSERT INTO wc_friend_requests (from_id,to_id,status,created_at)'
                ' VALUES (%s,%s,%s,%s) RETURNING id',
                (from_id, to_id, 'pending', now),
            )
            rid = cur.fetchone()['id']
            cur.execute(_FR_JOIN + 'WHERE fr.id=%s', (rid,))
            return dict(cur.fetchone())

    def accept_friend_request(self, req_id: int, to_id: str) -> dict:
        with self._db() as cur:
            cur.execute(
                'SELECT id FROM wc_friend_requests WHERE id=%s AND to_id=%s AND status=%s',
                (req_id, to_id, 'pending'),
            )
            if not cur.fetchone():
                raise ValueError('Request not found')
            cur.execute('UPDATE wc_friend_requests SET status=%s WHERE id=%s', ('accepted', req_id))
            cur.execute(_FR_JOIN + 'WHERE fr.id=%s', (req_id,))
            return dict(cur.fetchone())

    def decline_friend_request(self, req_id: int, to_id: str) -> dict:
        with self._db() as cur:
            cur.execute(
                'DELETE FROM wc_friend_requests WHERE id=%s AND to_id=%s AND status=%s'
                ' RETURNING from_id, to_id',
                (req_id, to_id, 'pending'),
            )
            row = cur.fetchone()
            if not row:
                raise ValueError('Request not found')
            return dict(row)

    def remove_friend(self, uid: str, other_id: str):
        with self._db() as cur:
            cur.execute('''
                DELETE FROM wc_friend_requests
                WHERE ((from_id=%s AND to_id=%s) OR (from_id=%s AND to_id=%s))
                  AND status='accepted'
            ''', (uid, other_id, other_id, uid))

    # ── Game Invites ──────────────────────────────────────────────────────────

    def create_invite(self, from_id: str, to_id: str, session_id: str,
                      invite_type: str = 'game') -> dict:
        now = time.time()
        with self._db() as cur:
            if invite_type == 'rematch':
                cur.execute(
                    "DELETE FROM wc_game_invites WHERE session_id=%s AND invite_type='rematch' AND status='pending'",
                    (session_id,),
                )
            cur.execute(
                'INSERT INTO wc_game_invites (from_id,to_id,session_id,status,created_at,expires_at,invite_type)'
                ' VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING id',
                (from_id, to_id, session_id, 'pending', now, now + 600, invite_type),
            )
            iid = cur.fetchone()['id']
            cur.execute(_GI_JOIN + 'WHERE gi.id=%s', (iid,))
            return dict(cur.fetchone())

    def resolve_rematch_invites(self, session_id: str, status: str):
        with self._db() as cur:
            cur.execute(
                "UPDATE wc_game_invites SET status=%s WHERE session_id=%s AND invite_type='rematch' AND status='pending'",
                (status, session_id),
            )

    def get_pending_invites(self, uid: str) -> list:
        now = time.time()
        with self._db() as cur:
            cur.execute(
                _GI_JOIN + 'WHERE gi.to_id=%s AND gi.status=%s AND gi.expires_at>%s',
                (uid, 'pending', now),
            )
            rows = cur.fetchall()
        return [dict(r) for r in rows]

    def respond_invite(self, invite_id: int, to_id: str, status: str) -> dict:
        with self._db() as cur:
            cur.execute(
                'SELECT id FROM wc_game_invites WHERE id=%s AND to_id=%s AND status=%s',
                (invite_id, to_id, 'pending'),
            )
            if not cur.fetchone():
                raise ValueError('Invite not found or expired')
            cur.execute('UPDATE wc_game_invites SET status=%s WHERE id=%s', (status, invite_id))
            cur.execute(_GI_JOIN + 'WHERE gi.id=%s', (invite_id,))
            return dict(cur.fetchone())

    def cleanup_expired_invites(self):
        with self._db() as cur:
            cur.execute(
                "DELETE FROM wc_game_invites WHERE expires_at<%s AND status='pending'",
                (time.time(),),
            )

    # ── Glicko-2 ratings ──────────────────────────────────────────────────────

    def update_glicko2(self, uid: str, rating: float, rd: float, volatility: float):
        with self._db() as cur:
            cur.execute(
                'UPDATE wc_users SET glicko_rating=%s, glicko_rd=%s, glicko_volatility=%s WHERE id=%s',
                (rating, rd, volatility, uid),
            )

    def record_game(self, white_id: str, black_id: str,
                    white_username: Optional[str], black_username: Optional[str],
                    result: str, game_type: str,
                    white_before: Optional[float], black_before: Optional[float],
                    white_after: Optional[float], black_after: Optional[float],
                    played_at: float, session_id: Optional[str] = None,
                    game_snapshot: Optional[dict] = None):
        with self._db() as cur:
            cur.execute('''
                INSERT INTO wc_games
                  (white_id, black_id, white_username, black_username, result, game_type,
                   white_rating_before, black_rating_before,
                   white_rating_after, black_rating_after,
                   white_rating_change, black_rating_change,
                   played_at, session_id, game_snapshot)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb)
            ''', (
                white_id, black_id, white_username, black_username,
                result, game_type,
                white_before, black_before,
                white_after, black_after,
                (white_after - white_before) if white_after is not None and white_before is not None else None,
                (black_after - black_before) if black_after is not None and black_before is not None else None,
                played_at, session_id, json.dumps(game_snapshot) if game_snapshot else None,
            ))

    def get_archived_game(self, game_id: int) -> Optional[dict]:
        with self._db() as cur:
            cur.execute('SELECT game_snapshot FROM wc_games WHERE id=%s', (game_id,))
            row = cur.fetchone()
        return row['game_snapshot'] if row and row['game_snapshot'] else None

    def get_leaderboard(self, limit: int = 50) -> list:
        with self._db() as cur:
            cur.execute(
                '''SELECT id, username, glicko_rating, glicko_rd
                   FROM wc_users
                   ORDER BY glicko_rating DESC LIMIT %s''',
                (limit,),
            )
            rows = cur.fetchall()
        return [
            {
                'rank': i + 1,
                'id': r['id'],
                'username': r['username'],
                'rating': round(r['glicko_rating']),
                'rd': round(r['glicko_rd']),
            }
            for i, r in enumerate(rows)
        ]

    def get_game_history(self, uid: str, limit: int = 50) -> list:
        """Return a user's recent games (ranked, casual and bot), newest first."""
        with self._db() as cur:
            cur.execute('''
                SELECT
                    g.id,
                    g.result,
                    g.played_at,
                    g.session_id,
                    g.game_type,
                    g.white_rating_before,
                    g.black_rating_before,
                    g.white_rating_after,
                    g.black_rating_after,
                    g.white_rating_change,
                    g.black_rating_change,
                    g.white_id,
                    g.black_id,
                    COALESCE(g.white_username, wu.username, g.white_id) AS white_username,
                    COALESCE(g.black_username, bu.username, g.black_id) AS black_username,
                    g.game_snapshot->'session'->'game_state'->>'white_country' AS white_country,
                    g.game_snapshot->'session'->'game_state'->>'black_country' AS black_country,
                    (g.game_snapshot ? 'engine_state') AS has_moves
                FROM wc_games g
                LEFT JOIN wc_users wu ON wu.id = g.white_id
                LEFT JOIN wc_users bu ON bu.id = g.black_id
                WHERE g.white_id = %s OR g.black_id = %s
                ORDER BY g.played_at DESC
                LIMIT %s
            ''', (uid, uid, limit))
            rows = cur.fetchall()

        results = []
        for r in rows:
            is_white = r['white_id'] == uid
            opp_name   = r['black_username'] if is_white else r['white_username']
            rating_before = r['white_rating_before'] if is_white else r['black_rating_before']
            rating_after  = r['white_rating_after']  if is_white else r['black_rating_after']
            change        = r['white_rating_change'] if is_white else r['black_rating_change']
            raw_result    = r['result']
            if raw_result == 'draw':
                outcome = 'draw'
            elif (raw_result == 'white' and is_white) or (raw_result == 'black' and not is_white):
                outcome = 'win'
            else:
                outcome = 'loss'
            results.append({
                'id':            r['id'],
                'opponent':      opp_name,
                'outcome':       outcome,
                'rating_before': round(rating_before) if rating_before is not None else None,
                'rating_after':  round(rating_after)  if rating_after is not None else None,
                'change':        round(change)         if change is not None else None,
                'played_at':     r['played_at'],
                'session_id':    r['session_id'],
                'game_type':     r['game_type'],
                'color':         'white' if is_white else 'black',
                'country':       r.get('white_country') if is_white else r.get('black_country'),
                'opponent_country': r.get('black_country') if is_white else r.get('white_country'),
                'has_moves':     bool(r.get('has_moves')),
            })
        return results

    # legacy shim — still called by old code paths; safe to keep
    def update_elo(self, uid: str, new_elo: int):
        with self._db() as cur:
            cur.execute('UPDATE wc_users SET elo=%s WHERE id=%s', (new_elo, uid))


_FR_JOIN = '''
    SELECT fr.id, fr.from_id, fr.to_id, fr.status, fr.created_at,
           u.username  AS from_username,
           u2.username AS to_username
    FROM wc_friend_requests fr
    JOIN wc_users u  ON fr.from_id=u.id
    JOIN wc_users u2 ON fr.to_id=u2.id
'''

_GI_JOIN = '''
    SELECT gi.*, u.username AS from_username
    FROM wc_game_invites gi
    JOIN wc_users u ON gi.from_id=u.id
'''
