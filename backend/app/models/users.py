"""SQLite-backed user and social database."""

import sqlite3
import os
import time
import random
import string
from dataclasses import dataclass
from typing import Optional


def _gen_friend_code() -> str:
    return ''.join(random.choices(string.ascii_uppercase + string.digits, k=6))


@dataclass
class User:
    id: int
    username: str
    email: str
    password_hash: str
    friend_code: str
    last_seen: float
    created_at: float

    def to_dict(self) -> dict:
        return {
            'id': self.id,
            'username': self.username,
            'email': self.email,
            'friend_code': self.friend_code,
            'last_seen': self.last_seen,
        }


class UserDatabase:
    def __init__(self, db_path: str):
        self.db_path = db_path
        self._init_db()

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA foreign_keys = ON')
        return conn

    def _init_db(self):
        with self._conn() as conn:
            conn.executescript('''
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    password_hash TEXT NOT NULL,
                    friend_code TEXT NOT NULL UNIQUE,
                    last_seen REAL NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS friend_requests (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    from_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    to_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at REAL NOT NULL,
                    UNIQUE(from_id, to_id)
                );
                CREATE TABLE IF NOT EXISTS game_invites (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    from_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    to_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    session_id TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at REAL NOT NULL,
                    expires_at REAL NOT NULL
                );
            ''')

    def _user_from_row(self, row) -> 'User':
        return User(
            id=row['id'], username=row['username'], email=row['email'],
            password_hash=row['password_hash'], friend_code=row['friend_code'],
            last_seen=row['last_seen'], created_at=row['created_at'],
        )

    # ── Users ─────────────────────────────────────────────────────────────────

    def create_user(self, username: str, email: str, password_hash: str) -> 'User':
        now = time.time()
        for _ in range(10):
            code = _gen_friend_code()
            try:
                with self._conn() as conn:
                    cur = conn.execute(
                        'INSERT INTO users (username,email,password_hash,friend_code,last_seen,created_at)'
                        ' VALUES (?,?,?,?,?,?)',
                        (username, email, password_hash, code, now, now)
                    )
                    uid = cur.lastrowid
                    row = conn.execute('SELECT * FROM users WHERE id=?', (uid,)).fetchone()
                return self._user_from_row(row)
            except sqlite3.IntegrityError as exc:
                if 'friend_code' in str(exc).lower():
                    continue
                raise
        raise RuntimeError('Could not generate unique friend code')

    def get_user_by_id(self, uid: int) -> Optional['User']:
        with self._conn() as conn:
            row = conn.execute('SELECT * FROM users WHERE id=?', (uid,)).fetchone()
        return self._user_from_row(row) if row else None

    def get_user_by_email(self, email: str) -> Optional['User']:
        with self._conn() as conn:
            row = conn.execute('SELECT * FROM users WHERE email=? COLLATE NOCASE', (email,)).fetchone()
        return self._user_from_row(row) if row else None

    def get_user_by_friend_code(self, code: str) -> Optional['User']:
        with self._conn() as conn:
            row = conn.execute('SELECT * FROM users WHERE friend_code=?', (code.upper(),)).fetchone()
        return self._user_from_row(row) if row else None

    def search_users(self, query: str, exclude_id: Optional[int] = None) -> list:
        pattern = f'%{query}%'
        with self._conn() as conn:
            if exclude_id is not None:
                rows = conn.execute(
                    'SELECT * FROM users WHERE username LIKE ? COLLATE NOCASE AND id!=? LIMIT 10',
                    (pattern, exclude_id)
                ).fetchall()
            else:
                rows = conn.execute(
                    'SELECT * FROM users WHERE username LIKE ? COLLATE NOCASE LIMIT 10',
                    (pattern,)
                ).fetchall()
        return [self._user_from_row(r) for r in rows]

    def update_last_seen(self, uid: int):
        with self._conn() as conn:
            conn.execute('UPDATE users SET last_seen=? WHERE id=?', (time.time(), uid))

    # ── Friends ───────────────────────────────────────────────────────────────

    def get_friends(self, uid: int) -> list:
        with self._conn() as conn:
            rows = conn.execute('''
                SELECT u.id, u.username, u.friend_code, u.last_seen
                FROM friend_requests fr
                JOIN users u ON (
                    CASE WHEN fr.from_id=? THEN fr.to_id ELSE fr.from_id END = u.id
                )
                WHERE (fr.from_id=? OR fr.to_id=?) AND fr.status='accepted'
            ''', (uid, uid, uid)).fetchall()
        now = time.time()
        return [{
            'id': r['id'], 'username': r['username'], 'friend_code': r['friend_code'],
            'last_seen': r['last_seen'], 'online': (now - r['last_seen']) < 180,
        } for r in rows]

    def get_pending_requests(self, uid: int) -> list:
        with self._conn() as conn:
            rows = conn.execute('''
                SELECT fr.id, fr.from_id, fr.to_id, fr.status, fr.created_at,
                       u.username as from_username, u2.username as to_username
                FROM friend_requests fr
                JOIN users u ON fr.from_id=u.id
                JOIN users u2 ON fr.to_id=u2.id
                WHERE fr.to_id=? AND fr.status='pending'
            ''', (uid,)).fetchall()
        return [dict(r) for r in rows]

    def send_friend_request(self, from_id: int, to_id: int) -> dict:
        if from_id == to_id:
            raise ValueError('Cannot add yourself')
        now = time.time()
        with self._conn() as conn:
            already = conn.execute('''
                SELECT id FROM friend_requests
                WHERE ((from_id=? AND to_id=?) OR (from_id=? AND to_id=?))
                AND status='accepted'
            ''', (from_id, to_id, to_id, from_id)).fetchone()
            if already:
                raise ValueError('Already friends')
            # If there's a reverse pending request, auto-accept it
            reverse = conn.execute(
                'SELECT * FROM friend_requests WHERE from_id=? AND to_id=? AND status=?',
                (to_id, from_id, 'pending')
            ).fetchone()
            if reverse:
                conn.execute('UPDATE friend_requests SET status=? WHERE id=?', ('accepted', reverse['id']))
                row = conn.execute('''
                    SELECT fr.id, fr.from_id, fr.to_id, fr.status, fr.created_at,
                           u.username as from_username, u2.username as to_username
                    FROM friend_requests fr
                    JOIN users u ON fr.from_id=u.id JOIN users u2 ON fr.to_id=u2.id
                    WHERE fr.id=?
                ''', (reverse['id'],)).fetchone()
                return dict(row)
            try:
                cur = conn.execute(
                    'INSERT INTO friend_requests (from_id,to_id,status,created_at) VALUES (?,?,?,?)',
                    (from_id, to_id, 'pending', now)
                )
                rid = cur.lastrowid
            except sqlite3.IntegrityError:
                raise ValueError('Request already sent')
            row = conn.execute('''
                SELECT fr.id, fr.from_id, fr.to_id, fr.status, fr.created_at,
                       u.username as from_username, u2.username as to_username
                FROM friend_requests fr
                JOIN users u ON fr.from_id=u.id JOIN users u2 ON fr.to_id=u2.id
                WHERE fr.id=?
            ''', (rid,)).fetchone()
            return dict(row)

    def accept_friend_request(self, req_id: int, to_id: int) -> dict:
        with self._conn() as conn:
            row = conn.execute(
                'SELECT * FROM friend_requests WHERE id=? AND to_id=? AND status=?',
                (req_id, to_id, 'pending')
            ).fetchone()
            if not row:
                raise ValueError('Request not found')
            conn.execute('UPDATE friend_requests SET status=? WHERE id=?', ('accepted', req_id))
            row = conn.execute('''
                SELECT fr.id, fr.from_id, fr.to_id, fr.status, fr.created_at,
                       u.username as from_username, u2.username as to_username
                FROM friend_requests fr
                JOIN users u ON fr.from_id=u.id JOIN users u2 ON fr.to_id=u2.id
                WHERE fr.id=?
            ''', (req_id,)).fetchone()
            return dict(row)

    def decline_friend_request(self, req_id: int, to_id: int):
        with self._conn() as conn:
            n = conn.execute(
                'DELETE FROM friend_requests WHERE id=? AND to_id=? AND status=?',
                (req_id, to_id, 'pending')
            ).rowcount
            if not n:
                raise ValueError('Request not found')

    def remove_friend(self, uid: int, other_id: int):
        with self._conn() as conn:
            conn.execute('''
                DELETE FROM friend_requests
                WHERE ((from_id=? AND to_id=?) OR (from_id=? AND to_id=?))
                AND status='accepted'
            ''', (uid, other_id, other_id, uid))

    # ── Game Invites ──────────────────────────────────────────────────────────

    def create_invite(self, from_id: int, to_id: int, session_id: str) -> dict:
        now = time.time()
        with self._conn() as conn:
            cur = conn.execute(
                'INSERT INTO game_invites (from_id,to_id,session_id,status,created_at,expires_at)'
                ' VALUES (?,?,?,?,?,?)',
                (from_id, to_id, session_id, 'pending', now, now + 120)
            )
            iid = cur.lastrowid
            row = conn.execute('''
                SELECT gi.*, u.username as from_username
                FROM game_invites gi JOIN users u ON gi.from_id=u.id WHERE gi.id=?
            ''', (iid,)).fetchone()
            return dict(row)

    def get_pending_invites(self, uid: int) -> list:
        now = time.time()
        with self._conn() as conn:
            rows = conn.execute('''
                SELECT gi.*, u.username as from_username
                FROM game_invites gi JOIN users u ON gi.from_id=u.id
                WHERE gi.to_id=? AND gi.status='pending' AND gi.expires_at>?
            ''', (uid, now)).fetchall()
        return [dict(r) for r in rows]

    def respond_invite(self, invite_id: int, to_id: int, status: str) -> dict:
        with self._conn() as conn:
            row = conn.execute(
                'SELECT * FROM game_invites WHERE id=? AND to_id=? AND status=?',
                (invite_id, to_id, 'pending')
            ).fetchone()
            if not row:
                raise ValueError('Invite not found or expired')
            conn.execute('UPDATE game_invites SET status=? WHERE id=?', (status, invite_id))
            row = conn.execute('''
                SELECT gi.*, u.username as from_username
                FROM game_invites gi JOIN users u ON gi.from_id=u.id WHERE gi.id=?
            ''', (invite_id,)).fetchone()
            return dict(row)

    def cleanup_expired_invites(self):
        with self._conn() as conn:
            conn.execute(
                "DELETE FROM game_invites WHERE expires_at<? AND status='pending'",
                (time.time(),)
            )
