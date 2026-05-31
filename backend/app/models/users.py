"""PostgreSQL-backed user and social database (Supabase compatible).

User IDs are the Supabase auth UUID strings (TEXT) so they match auth.users.id.
No password hashes are stored here — Supabase Auth owns authentication.
"""

import time
import random
import string
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Optional

import psycopg2
import psycopg2.errors
import psycopg2.extras
import psycopg2.pool


def _gen_friend_code() -> str:
    return ''.join(random.choices(string.ascii_uppercase + string.digits, k=6))


@dataclass
class User:
    id: str          # Supabase auth UUID
    username: str
    email: str
    friend_code: str
    last_seen: float
    created_at: float
    elo: int = 1000

    def to_dict(self) -> dict:
        return {
            'id': self.id,
            'username': self.username,
            'email': self.email,
            'friend_code': self.friend_code,
            'last_seen': self.last_seen,
            'elo': self.elo,
        }


class UserDatabase:
    """Thread-safe PostgreSQL database using a connection pool."""

    def __init__(self, dsn: str):
        self._pool = psycopg2.pool.ThreadedConnectionPool(1, 10, dsn)
        self._init_db()

    @contextmanager
    def _db(self):
        conn = self._pool.getconn()
        try:
            with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
                yield cur
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            self._pool.putconn(conn)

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
            cur.execute('ALTER TABLE wc_users ADD COLUMN IF NOT EXISTS elo INTEGER NOT NULL DEFAULT 1000')

    def _user_from_row(self, row) -> 'User':
        return User(
            id=row['id'], username=row['username'], email=row['email'],
            friend_code=row['friend_code'], last_seen=row['last_seen'],
            created_at=row['created_at'], elo=row.get('elo', 1000),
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
                SELECT u.id, u.username, u.friend_code, u.last_seen, u.elo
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

    def cancel_friend_request(self, req_id: int, from_id: str):
        with self._db() as cur:
            cur.execute(
                'DELETE FROM wc_friend_requests WHERE id=%s AND from_id=%s AND status=%s',
                (req_id, from_id, 'pending'),
            )
            if cur.rowcount == 0:
                raise ValueError('Request not found')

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
            # Reverse pending → auto-accept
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

    def decline_friend_request(self, req_id: int, to_id: str):
        with self._db() as cur:
            cur.execute(
                'DELETE FROM wc_friend_requests WHERE id=%s AND to_id=%s AND status=%s',
                (req_id, to_id, 'pending'),
            )
            if cur.rowcount == 0:
                raise ValueError('Request not found')

    def remove_friend(self, uid: str, other_id: str):
        with self._db() as cur:
            cur.execute('''
                DELETE FROM wc_friend_requests
                WHERE ((from_id=%s AND to_id=%s) OR (from_id=%s AND to_id=%s))
                  AND status='accepted'
            ''', (uid, other_id, other_id, uid))

    # ── Game Invites ──────────────────────────────────────────────────────────

    def create_invite(self, from_id: str, to_id: str, session_id: str) -> dict:
        now = time.time()
        with self._db() as cur:
            cur.execute(
                'INSERT INTO wc_game_invites (from_id,to_id,session_id,status,created_at,expires_at)'
                ' VALUES (%s,%s,%s,%s,%s,%s) RETURNING id',
                (from_id, to_id, session_id, 'pending', now, now + 600),
            )
            iid = cur.fetchone()['id']
            cur.execute(_GI_JOIN + 'WHERE gi.id=%s', (iid,))
            return dict(cur.fetchone())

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

    # ── ELO ───────────────────────────────────────────────────────────────────

    def update_elo(self, uid: str, new_elo: int):
        with self._db() as cur:
            cur.execute('UPDATE wc_users SET elo=%s WHERE id=%s', (new_elo, uid))

    def get_leaderboard(self, limit: int = 50) -> list:
        with self._db() as cur:
            cur.execute(
                'SELECT id, username, elo FROM wc_users ORDER BY elo DESC LIMIT %s',
                (limit,),
            )
            rows = cur.fetchall()
        return [{'rank': i + 1, 'id': r['id'], 'username': r['username'], 'elo': r['elo']}
                for i, r in enumerate(rows)]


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
