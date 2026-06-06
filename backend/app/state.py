"""
Shared application state — imported by both api.py and the lifespan task.
"""

import os
import asyncio
import threading
from .models.session import SessionManager
from .models.users import UserDatabase

_sessions_file = os.environ.get('SESSIONS_FILE', 'sessions.pkl')
session_manager = SessionManager(persistence_path=_sessions_file)
session_events: dict[str, asyncio.Event] = {}

_database_url = os.environ.get('DATABASE_URL')
if not _database_url:
    raise RuntimeError(
        'DATABASE_URL is not set. Provide your Supabase connection string, e.g.: '
        'postgresql://postgres.[ref]:[password]@[host]:5432/postgres'
    )
user_db = UserDatabase(dsn=_database_url)
friend_events: dict[str, asyncio.Event] = {}

# Short-lived SSE tickets: ticket_uuid -> {uid, expires}
sse_tickets: dict[str, dict] = {}

# Matchmaking queues — player_id -> entry dict
# entry: { joined_at, matched, session_id, player_color, username }
ranked_queue: dict[str, dict] = {}
casual_random_queue: dict[str, dict] = {}
casual_choice_queue: dict[str, dict] = {}
queue_lock = threading.Lock()
