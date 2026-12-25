"""
Application composition root shared by controllers and services.

All durable state and cross-worker coordination use the existing Postgres DB.
"""

import os
from .models.session import SessionManager
from .models.users import UserDatabase
from .repositories.coordination import PostgresCoordination

_database_url = os.environ.get('DATABASE_URL')
# Optional: a session-mode connection string for the event listener, needed
# when DATABASE_URL is Supabase's transaction-mode pooler (see
# repositories/coordination.py).
_session_url = os.environ.get('DATABASE_SESSION_URL') or None

if not _database_url:
    raise RuntimeError(
        'DATABASE_URL is not set. Provide your Supabase connection string.'
    )

user_db = UserDatabase(dsn=_database_url)
session_manager = SessionManager(dsn=_database_url)
coordination = PostgresCoordination(dsn=_database_url, session_dsn=_session_url)
