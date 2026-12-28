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

# SESSION_CACHE=local: this is the only server process, so games are locked
# and read in memory and only written to Postgres (see SessionManager). It is
# ignored with more than one worker, which must share state through Postgres.
_local = os.environ.get('SESSION_CACHE') == 'local'
if _local and int(os.environ.get('WORKERS', '1') or 1) > 1:
    import logging
    logging.getLogger(__name__).warning('SESSION_CACHE=local ignored: WORKERS > 1')
    _local = False

user_db = UserDatabase(dsn=_database_url)
session_manager = SessionManager(dsn=_database_url, local=_local)
coordination = PostgresCoordination(dsn=_database_url, session_dsn=_session_url, local=_local)
