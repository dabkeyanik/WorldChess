"""
Shared application state — imported by both api.py and the lifespan task.
"""

import os
from .models.session import SessionManager
from .models.users import UserDatabase
import asyncio
import threading

_sessions_file = os.environ.get('SESSIONS_FILE', 'sessions.pkl')
session_manager = SessionManager(persistence_path=_sessions_file)
session_events: dict[str, asyncio.Event] = {}

# player_id -> { joined_at: float, matched: bool, session_id: str|None, player_color: str|None }
matchmaking_queue: dict[str, dict] = {}
matchmaking_lock = threading.Lock()  # protects queue read-modify-write sequences

_users_db_file = os.environ.get('USERS_DB', 'users.db')
user_db = UserDatabase(db_path=_users_db_file)
friend_events: dict[int, asyncio.Event] = {}
