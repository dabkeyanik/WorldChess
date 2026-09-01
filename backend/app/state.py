"""
Shared application state — imported by api.py, api_queue.py, api_friends.py.

All durable state and cross-worker coordination use the existing Postgres DB.
"""

import os
from .models.session import SessionManager
from .models.users import UserDatabase
from .postgres_coordination import PostgresCoordination

_database_url = os.environ.get('DATABASE_URL')

if not _database_url:
    raise RuntimeError(
        'DATABASE_URL is not set. Provide your Supabase connection string.'
    )

user_db = UserDatabase(dsn=_database_url)
session_manager = SessionManager(dsn=_database_url)
coordination = PostgresCoordination(dsn=_database_url)
