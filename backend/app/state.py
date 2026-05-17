"""
Shared application state — imported by both api.py and the lifespan task.
"""

import os
from .models.session import SessionManager
import asyncio

_sessions_file = os.environ.get('SESSIONS_FILE', 'sessions.pkl')
session_manager = SessionManager(persistence_path=_sessions_file)
session_events: dict[str, asyncio.Event] = {}
