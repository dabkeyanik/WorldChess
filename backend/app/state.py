"""
Shared application state — imported by both api.py and the lifespan task.
"""

from .models.session import SessionManager

session_manager = SessionManager()
